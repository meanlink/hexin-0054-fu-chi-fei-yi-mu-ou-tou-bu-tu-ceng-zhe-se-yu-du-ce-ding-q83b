from core.errors import DomainError

from domain import heads, sample_store


def choose(conn, sample_id, actor, note):
    original = sample_store.get(conn, sample_id)
    head = heads.get(conn, original["head_id"], lock=True)
    sample = sample_store.get(conn, sample_id, lock=True)
    current = heads.selection(conn, head["id"])
    if current:
        if current["sample_id"] == sample_id:
            return current
        raise DomainError(409, "The head profile already has an archived recipe")
    if sample["state"] != "ready" or sample["operator_id"] == actor:
        raise DomainError(409, "Selection needs an independently reviewed, conforming coupon")
    selection = conn.execute(
        "INSERT INTO coating_selections(head_id,sample_id,curator_id,note) VALUES (%s,%s,%s,%s) RETURNING *",
        (head["id"], sample_id, actor, note),
    ).fetchone()
    conn.execute("UPDATE coating_samples SET state='archived' WHERE id=%s", (sample_id,))
    return selection
