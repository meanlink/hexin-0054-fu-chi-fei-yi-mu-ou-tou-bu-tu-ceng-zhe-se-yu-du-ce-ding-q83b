from core.errors import DomainError
from domain import heads, sample_store, samples


def get(conn, key, *, lock=False):
    sql = "SELECT * FROM coat_rework WHERE id=%s" + (" FOR UPDATE" if lock else "")
    row = conn.execute(sql, (key,)).fetchone()
    if not row:
        raise DomainError(404, "Coating rework order not found")
    history = conn.execute(
        "SELECT * FROM coat_rework_history WHERE rework_id=%s ORDER BY revision,id", (key,)
    ).fetchall()
    return {**row, "history": history}


def submit(conn, key, body, actor):
    old = get(conn, key)
    heads.get(conn, old["head_id"], lock=True)
    order = get(conn, key, lock=True)
    if order["state"] != "awaiting":
        previous = _same_rescan(conn, order, body)
        if previous is not None:
            return previous
        if order["state"] == "superseded":
            raise DomainError(409, "This correction was closed by a later calibrated read")
        raise DomainError(409, "This correction already has a replacement coupon")
    if sorted(body.touched_zones) != sorted(order["zones"]):
        raise DomainError(409, "Rescan must declare exactly the ordered touch-up zones")
    source = sample_store.get(conn, order["source_sample_id"])
    if order["scope"] == "local" and (body.recipe_id != source["recipe_id"] or body.coats != source["coats"]):
        raise DomainError(409, "Local repairs must keep the same recipe and coat count")
    if order["scope"] == "full" and body.recipe_id == source["recipe_id"] and body.coats == source["coats"]:
        raise DomainError(409, "A full recoat must revise the recipe or the number of coats")
    replacement = samples.queue(conn, order["head_id"], body, actor)
    conn.execute(
        "UPDATE coat_rework SET replacement_id=%s,state='measured' WHERE id=%s",
        (replacement["id"], key),
    )
    return replacement


def _same_rescan(conn, order, body):
    """A retried rescan returns the coupon it already created.

    The replacement is linked to the order, so its identity plus the exact
    submitted read is enough; a different read is a genuine conflict.
    """
    if order["replacement_id"] is None:
        return None
    previous = sample_store.get(conn, order["replacement_id"])
    if not samples.same_read(previous, body, order["head_id"]):
        return None
    return previous
