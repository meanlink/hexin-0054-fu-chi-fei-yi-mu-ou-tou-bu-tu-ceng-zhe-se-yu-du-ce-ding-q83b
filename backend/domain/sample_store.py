import json

from core.errors import DomainError


def get(conn, key, *, lock=False):
    sql = "SELECT * FROM coating_samples WHERE id=%s" + (" FOR UPDATE" if lock else "")
    row = conn.execute(sql, (key,)).fetchone()
    if not row:
        raise DomainError(404, "Puppet coating sample not found")
    return row


def _decode(value):
    """jsonb arrives already decoded from psycopg; tolerate a text row too."""
    return json.loads(value) if isinstance(value, str) else value


def history(conn, key):
    return conn.execute(
        "SELECT * FROM sample_analysis_history WHERE sample_id=%s ORDER BY revision", (key,)
    ).fetchall()


def detail(conn, key):
    row = get(conn, key)
    regions = conn.execute(
        "SELECT s.*,z.label FROM sample_zone_analysis s JOIN coating_samples c ON c.id=s.sample_id "
        "JOIN head_zones z ON z.head_id=c.head_id AND z.ordinal=s.zone WHERE s.sample_id=%s ORDER BY s.zone",
        (key,),
    ).fetchall()
    ticket = conn.execute("SELECT * FROM coat_rework WHERE source_sample_id=%s", (key,)).fetchone()
    orders = conn.execute(
        "SELECT * FROM coat_rework_history WHERE rework_id=%s ORDER BY revision,id",
        (ticket["id"],),
    ).fetchall() if ticket else []
    return {
        **row,
        "shift": row["shift_code"],
        "zone_analysis": regions,
        "rework": ticket,
        "rework_history": orders,
        "analysis_history": history(conn, key),
    }


def summary(conn, key):
    """A JSON-safe read-back for the worker's job result."""
    row = get(conn, key)
    regions = conn.execute(
        "SELECT zone,background_mean,bleed_peak,needs_touchup FROM sample_zone_analysis "
        "WHERE sample_id=%s ORDER BY zone", (key,)
    ).fetchall()
    ticket = conn.execute(
        "SELECT id,scope,zones,state,revision,note FROM coat_rework WHERE source_sample_id=%s",
        (key,),
    ).fetchone()
    return {
        "sample_id": row["id"],
        "sample_code": row["sample_code"],
        "state": row["state"],
        "revision": row["revision"],
        "background_error": row["background_error"],
        "sparse_peak": row["sparse_peak"],
        "decomposition_error": row["decomposition_error"],
        "low_rank": row["low_rank"],
        "calibration": _decode(row["calibration"]),
        "zone_analysis": regions,
        "rework": ticket,
    }


def create(conn, head_id, actor, body, thickness, job_id, calibrated, calibration):
    # ON CONFLICT lets two simultaneous retries of one scan collapse onto a
    # single coupon even when they both pass the pre-insert lookup.
    return conn.execute(
        "INSERT INTO coating_samples(head_id,recipe_id,job_id,sample_code,operator_id,coats,"
        "thickness_mm,scan_values,shift_code,calibrated_scan_values,calibration,revision,state) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,1,'queued') "
        "ON CONFLICT (sample_code) DO NOTHING RETURNING *",
        (head_id, body.recipe_id, job_id, body.sample_code, actor, body.coats, thickness,
         [x for angle in body.scan for x in angle], body.shift_code, calibrated,
         json.dumps(calibration, sort_keys=True)),
    ).fetchone()


def apply(conn, key, state, metrics, regions, calibrated, calibration, signature, trigger):
    """Persist one screening result and keep every earlier result readable.

    The revision only advances when the inputs to the analysis changed; a
    retried job with the same raw scan, blanks and thresholds is a no-op.
    """
    # the caller already locked the row via sample_store.get(..., lock=True)
    current = get(conn, key)
    first = current["analysis_signature"] is None
    changed = not first and current["analysis_signature"] != signature
    revision = current["revision"] if first else current["revision"] + (1 if changed else 0)
    conn.execute(
        "UPDATE coating_samples SET state=%s,background_error=%s,sparse_peak=%s,decomposition_error=%s,"
        "low_rank=%s,calibrated_scan_values=%s,calibration=%s,analysis_signature=%s,revision=%s "
        "WHERE id=%s",
        (state, metrics["background_error"], metrics["sparse_peak"], metrics["decomposition_error"],
         metrics["low_rank"], calibrated, json.dumps(calibration, sort_keys=True), signature,
         revision, key),
    )
    conn.execute("DELETE FROM sample_zone_analysis WHERE sample_id=%s", (key,))
    with conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO sample_zone_analysis(sample_id,zone,background_mean,bleed_peak,needs_touchup) "
            "VALUES (%s,%s,%s,%s,%s)",
            [(key, *row) for row in regions],
        )
    write_history(conn, key, revision, state, metrics, regions, calibration,
                  "initial" if first else trigger)
    return revision, changed


def write_history(conn, key, revision, state, metrics, regions, calibration, trigger):
    # A re-read that changed nothing keeps the same revision and history row.
    conn.execute(
        "INSERT INTO sample_analysis_history(sample_id,revision,state,background_error,sparse_peak,"
        "decomposition_error,low_rank,calibration,regions,trigger) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (sample_id,revision) DO UPDATE SET "
        "state=EXCLUDED.state, background_error=EXCLUDED.background_error, "
        "sparse_peak=EXCLUDED.sparse_peak, decomposition_error=EXCLUDED.decomposition_error, "
        "low_rank=EXCLUDED.low_rank, calibration=EXCLUDED.calibration, "
        "regions=EXCLUDED.regions, trigger=EXCLUDED.trigger, recorded_at=EXCLUDED.recorded_at",
        (key, revision, state, metrics["background_error"], metrics["sparse_peak"],
         metrics["decomposition_error"], metrics["low_rank"],
         json.dumps(calibration, sort_keys=True), json.dumps(
             [{"zone": row[0], "background_mean": row[1], "bleed_peak": row[2],
              "needs_touchup": row[3]} for row in regions], sort_keys=True), trigger),
    )
