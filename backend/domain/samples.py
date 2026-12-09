import json

from core.errors import DomainError
from core.jobs import enqueue
from domain import calibration, heads, sample_store, zone_policy

TASK = "separate_coating_bleed"


def same_read(existing, body, head_id):
    """True when a repeated submission is byte-for-byte the same coupon read."""
    return (
        existing["head_id"] == head_id
        and existing["recipe_id"] == body.recipe_id
        and existing["coats"] == body.coats
        and existing["shift_code"] == body.shift_code
        and [round(float(x), 9) for angle in body.scan for x in angle]
        == [round(float(x), 9) for x in existing["scan_values"]]
    )


def _check(head, recipe, body):
    if recipe["substrate"] != head["substrate"]:
        raise DomainError(409, "The coupon substrate must match the puppet head")
    thickness = round(recipe["coat_mm"] * body.coats, 8)
    if thickness > head["thickness_limit_mm"]:
        raise DomainError(409, "Projected coating would exceed the interchangeable head seam allowance")
    return thickness


def _register(conn, head_id, head, body, actor, recipes, batch_job):
    existing = conn.execute(
        "SELECT * FROM coating_samples WHERE sample_code=%s", (body.sample_code,)
    ).fetchone()
    if existing is not None:
        if same_read(existing, body, head_id):
            return existing
        raise DomainError(409, "The sample code is already registered with a different read")
    recipe = recipes.get(body.recipe_id)
    if recipe is None:
        recipe = recipes[body.recipe_id] = heads.recipe(conn, body.recipe_id)
    thickness = _check(head, recipe, body)
    # A batch shares one job so 300 coupons cost one worker transaction,
    # not 300; a single submission still gets its own job.
    job = batch_job or enqueue(conn, TASK, {})
    record = sample_store.create(conn, head_id, actor, body, thickness, job["id"])
    if record is None:
        # A concurrent retry won the insert. Hand back its coupon; the job we
        # just opened would have nothing to do, so close it and leave no trace
        # in the queue.
        record = conn.execute(
            "SELECT * FROM coating_samples WHERE sample_code=%s", (body.sample_code,)
        ).fetchone()
        if batch_job is None:
            conn.execute(
                "UPDATE jobs SET status='succeeded', result=jsonb_build_object("
                "'duplicate',true), completed_at=now() WHERE id=%s", (job["id"],),
            )
        return record
    if batch_job is None:
        conn.execute(
            "UPDATE jobs SET payload=jsonb_build_object('sample_id',%s::bigint) WHERE id=%s",
            (record["id"], job["id"]),
        )
    return record


def queue(conn, head_id, body, actor):
    """Register a coupon once; a repeated scan returns the existing record.

    The raw scan is stored untouched. The shift offset is applied when the
    result is read back, so a blank registered later still re-reads the same
    coupon without rewriting history.
    """
    head = heads.get(conn, head_id, lock=True)
    if heads.selection(conn, head_id) is not None:
        raise DomainError(409, "An archived head pattern no longer needs experimental samples")
    return _register(conn, head_id, head, body, actor, {}, {})


def queue_batch(conn, head_id, batch, actor):
    """Submit a whole shift of coupons; the head is validated once."""
    for item in batch.samples:
        if item.shift_code is None:
            item.shift_code = batch.shift_code
    head = heads.get(conn, head_id, lock=True)
    if heads.selection(conn, head_id) is not None:
        raise DomainError(409, "An archived head pattern no longer needs experimental samples")
    recipes = {}
    records = []
    seen = set()
    for item in batch.samples:
        if item.sample_code in seen:
            raise DomainError(409, f"Sample code {item.sample_code} is repeated in the batch")
        seen.add(item.sample_code)
    pending = [item for item in batch.samples
               if conn.execute(
                   "SELECT 1 FROM coating_samples WHERE sample_code=%s", (item.sample_code,)
               ).fetchone() is None]
    batch_job = enqueue(conn, TASK, {}) if pending else None
    for item in batch.samples:
        records.append(_register(conn, head_id, head, item, actor, recipes, batch_job))
    if batch_job is not None:
        conn.execute(
            "UPDATE jobs SET payload=jsonb_build_object('sample_codes',%s::text::jsonb) WHERE id=%s",
            (json.dumps([item.sample_code for item in pending], ensure_ascii=False),
             batch_job["id"]),
        )
    return {"count": len(records), "samples": records}


def pending_ids(conn, sample_codes):
    """Resolve codes to coupons still awaiting screening.

    A retry of the same batch skips coupons that already have a result, so
    the job is safe to run twice and the order does not depend on the worker.
    """
    rows = conn.execute(
        "SELECT id FROM coating_samples WHERE sample_code = ANY(%s) "
        "AND analysis_signature IS NULL ORDER BY id", (list(sample_codes),)
    ).fetchall()
    return [row["id"] for row in rows]


def attach_shift(conn, sample_id, shift_code):
    """Give an existing coupon its shift, then schedule an in-place re-read."""
    sample = sample_store.get(conn, sample_id, lock=True)
    if _signed(conn, sample):
        raise DomainError(409, "An archived or signed coupon is final")
    if sample["shift_code"] and sample["shift_code"] != shift_code:
        raise DomainError(409, "The coupon is already registered to another shift")
    conn.execute("UPDATE coating_samples SET shift_code=%s WHERE id=%s", (shift_code, sample_id))
    return enqueue_recalibrate(conn, sample_id)


def _queued_sample_ids(conn):
    """Coupons that already have an unprocessed job, submit or re-read."""
    rows = conn.execute(
        "SELECT (payload->>'sample_id')::bigint AS sample_id FROM jobs "
        "WHERE status='queued' AND kind=%s AND payload ? 'sample_id'", (TASK,)
    ).fetchall()
    return {row["sample_id"] for row in rows if row["sample_id"] is not None}


def enqueue_recalibrate(conn, sample_id, queued=None):
    sample_store.get(conn, sample_id)
    queued = _queued_sample_ids(conn) if queued is None else queued
    if sample_id in queued:
        return {"sample_id": sample_id, "job_id": None, "status": "already queued"}
    job = enqueue(conn, TASK, {})
    conn.execute(
        "UPDATE jobs SET payload=jsonb_build_object('sample_id',%s::bigint,'recalibrate',true) "
        "WHERE id=%s",
        (sample_id, job["id"]),
    )
    return {"job_id": job["id"], "sample_id": sample_id}


def enqueue_shift_recalibrate(conn, head_id, shift_code):
    """Queue a re-read of every same-shift coupon of this head."""
    heads.get(conn, head_id)
    rows = conn.execute(
        "SELECT id FROM coating_samples WHERE head_id=%s AND shift_code=%s AND state<>'archived' "
        "ORDER BY id",
        (head_id, shift_code),
    ).fetchall()
    queued = _queued_sample_ids(conn)
    jobs = []
    for row in rows:
        job = enqueue_recalibrate(conn, row["id"], queued)
        jobs.append(job)
        if job["job_id"] is not None:
            queued.add(row["id"])  # a batch must not queue the same coupon twice
    return {"count": len(jobs), "jobs": jobs}


def _signed(conn, sample):
    """A coupon is frozen once archived or once it belongs to a signed order."""
    if sample["state"] == "archived":
        return True
    signed = conn.execute(
        "SELECT 1 FROM coat_rework WHERE source_sample_id=%s AND state IN ('measured','succeeded')",
        (sample["id"],),
    ).fetchone()
    if signed:
        return True
    passed = conn.execute(
        "SELECT 1 FROM coat_rework WHERE replacement_id=%s AND state='succeeded'",
        (sample["id"],),
    ).fetchone()
    return passed is not None


def _record_order(conn, order_id, scope, zones, note, *, state=None):
    """Append an order revision; identical rewrites collapse onto one row."""
    current = conn.execute("SELECT * FROM coat_rework WHERE id=%s", (order_id,)).fetchone()
    conn.execute(
        "INSERT INTO coat_rework_history(rework_id,revision,scope,zones,state,note) "
        "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (rework_id,revision) DO NOTHING",
        (order_id, current["revision"], scope, zones, state or current["state"], note),
    )


def _reconcile_order(conn, sample, head, state, local):
    """Keep unsigned orders in step with a calibrated re-read.

    Signed orders (measured or succeeded) and archived coupons never change.
    A re-read may only revise an order nobody has signed yet; history rows
    preserve every earlier scope, zone list and state.
    """
    ticket = conn.execute(
        "SELECT * FROM coat_rework WHERE source_sample_id=%s", (sample["id"],)
    ).fetchone()
    if ticket is not None and ticket["state"] in {"measured", "succeeded"}:
        return
    scope = "full" if state == "rework_full" else "local"
    zones = list(range(8)) if scope == "full" else sorted(local)
    if state == "ready":
        if ticket is not None and ticket["state"] != "superseded":
            conn.execute(
                "UPDATE coat_rework SET state='superseded' WHERE id=%s", (ticket["id"],)
            )
            _record_order(conn, ticket["id"], ticket["scope"], ticket["zones"],
                          "superseded after a calibrated re-read", state="superseded")
        return
    if ticket is None:
        order = conn.execute(
            "INSERT INTO coat_rework(source_sample_id,head_id,scope,zones,note) "
            "VALUES (%s,%s,%s,%s,%s) RETURNING id",
            (sample["id"], sample["head_id"], scope, zones, "opened by the calibrated read"),
        ).fetchone()
        _record_order(conn, order["id"], scope, zones, "opened by the calibrated read")
        return
    if ticket["state"] == "superseded":
        # An order closed before any replacement existed (a full recoat
        # cancelled by a calibrated read) can be reopened in place, because
        # one coupon may only ever own one order. An order superseded
        # *because* its replacement failed stays closed: that replacement
        # coupon already carries its own order for the physical repair.
        if ticket["replacement_id"] is not None:
            return
        conn.execute(
            "UPDATE coat_rework SET scope=%s,zones=%s,revision=revision+1,state='awaiting',"
            "note='reopened by the calibrated read' WHERE id=%s",
            (scope, zones, ticket["id"]),
        )
        _record_order(conn, ticket["id"], scope, zones,
                      "reopened by the calibrated read", state="awaiting")
        return
    same = ticket["scope"] == scope and sorted(ticket["zones"]) == zones
    if same and ticket["state"] == "awaiting":
        return
    revised = ticket["revision"] + 1
    note = ("reopened after a calibrated re-read" if same
            else "revised after a calibrated re-read")
    conn.execute(
        "UPDATE coat_rework SET scope=%s,zones=%s,revision=%s,state='awaiting',"
        "replacement_id=NULL,note=%s WHERE id=%s",
        (scope, zones, revised, note, ticket["id"]),
    )
    _record_order(conn, ticket["id"], scope, zones, note, state="awaiting")


def execute(conn, sample_id, *, trigger="initial", cache=None):
    sample = sample_store.get(conn, sample_id, lock=True)
    cache = {} if cache is None else cache
    head = cache.get("head")
    if head is None:
        head = cache["head"] = heads.get(conn, sample["head_id"])
    if "zones" not in cache:
        cache["zones"] = heads.zones(conn, head["id"])
    zones = cache["zones"]
    if _signed(conn, sample):
        return sample_store.summary(conn, sample_id)
    key = ("profile", sample["head_id"], sample["shift_code"])
    if key not in cache:
        cache[key] = (
            calibration.profile(conn, sample["head_id"], sample["shift_code"])
            if sample["shift_code"] else None
        )
    profile = cache[key]
    calibrated, meta, signature = calibration.prepare(sample["scan_values"], profile, head)
    state, metrics, regions = zone_policy.classify(
        calibrated, [zone["aim_reflectance"] for zone in zones], head
    )
    local = [row[0] for row in regions if row[3]]
    sample_store.apply(
        conn, sample_id, state, metrics, regions, calibrated, meta, signature, trigger
    )
    _reconcile_order(conn, sample, head, state, local)
    _close_parent(conn, sample_id, state)
    return sample_store.summary(conn, sample_id)


def _close_parent(conn, sample_id, state):
    """A replacement coupon signs off the order it answers."""
    order = conn.execute(
        "SELECT * FROM coat_rework WHERE replacement_id=%s", (sample_id,)
    ).fetchone()
    if order is None or order["state"] != "measured":
        return
    target = "succeeded" if state == "ready" else "superseded"
    if order["state"] == target:
        return
    conn.execute("UPDATE coat_rework SET state=%s WHERE id=%s", (target, order["id"]))
    _record_order(conn, order["id"], order["scope"], order["zones"],
                  "replacement coupon passed screening" if target == "succeeded"
                  else "replacement coupon needs its own correction", state=target)
