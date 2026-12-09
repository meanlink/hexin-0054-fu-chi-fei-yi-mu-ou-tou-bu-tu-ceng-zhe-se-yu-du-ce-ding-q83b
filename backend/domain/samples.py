from core.errors import DomainError
from core.jobs import enqueue

from domain import heads, sample_store, zone_policy

TASK = "separate_coating_bleed"


def queue(conn, head_id, body, actor):
    head = heads.get(conn, head_id, lock=True)
    if heads.selection(conn, head_id) is not None:
        raise DomainError(409, "An archived head pattern no longer needs experimental samples")
    recipe = heads.recipe(conn, body.recipe_id)
    if recipe["substrate"] != head["substrate"]:
        raise DomainError(409, "The coupon substrate must match the puppet head")
    thickness = round(recipe["coat_mm"] * body.coats, 8)
    if thickness > head["thickness_limit_mm"]:
        raise DomainError(409, "Projected coating would exceed the interchangeable head seam allowance")

    job = enqueue(conn, TASK, {})
    record = sample_store.create(conn, head_id, actor, body, thickness, job["id"])
    conn.execute("UPDATE jobs SET payload=jsonb_build_object('sample_id',%s::bigint) WHERE id=%s",
                 (record["id"], job["id"]))
    return record


def execute(conn, sample_id):
    sample = sample_store.get(conn, sample_id, lock=True)
    head = heads.get(conn, sample["head_id"])
    measured_zones = heads.zones(conn, head["id"])
    state, metrics, regions = zone_policy.classify(sample["scan_values"], [z["aim_reflectance"] for z in measured_zones], head)
    sample_store.apply(conn, sample_id, state, metrics, regions)
    if state != "ready":
        full = state == "rework_full"
        zones = list(range(8)) if full else [i for i, _, _, hit in regions if hit]
        conn.execute("INSERT INTO coat_rework(source_sample_id,head_id,scope,zones) VALUES (%s,%s,%s,%s)",
                     (sample_id, head["id"], "full" if full else "local", zones))
    conn.execute("UPDATE coat_rework SET state=%s WHERE replacement_id=%s AND state='measured'",
                 ("succeeded" if state == "ready" else "superseded", sample_id))
    return sample_store.detail(conn, sample_id)
