from core.errors import DomainError


def get(conn, key, *, lock=False):
    sql = "SELECT * FROM coating_samples WHERE id=%s" + (" FOR UPDATE" if lock else "")
    row = conn.execute(sql, (key,)).fetchone()
    if not row:
        raise DomainError(404, "Puppet coating sample not found")
    return row


def detail(conn, key):
    row = get(conn, key)
    regions = conn.execute(
        "SELECT s.*,z.label FROM sample_zone_analysis s JOIN coating_samples c ON c.id=s.sample_id "
        "JOIN head_zones z ON z.head_id=c.head_id AND z.ordinal=s.zone WHERE s.sample_id=%s ORDER BY s.zone",
        (key,),
    ).fetchall()
    ticket = conn.execute("SELECT * FROM coat_rework WHERE source_sample_id=%s", (key,)).fetchone()
    return {**row, "zone_analysis": regions, "rework": ticket}


def create(conn, head_id, actor, body, thickness, job_id):
    return conn.execute(
        "INSERT INTO coating_samples(head_id,recipe_id,job_id,sample_code,operator_id,coats,thickness_mm,scan_values) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
        (head_id, body.recipe_id, job_id, body.sample_code, actor, body.coats, thickness,
         [x for angle in body.scan for x in angle]),
    ).fetchone()


def apply(conn, key, state, metrics, regions):
    conn.execute(
        "UPDATE coating_samples SET state=%s,background_error=%s,sparse_peak=%s,decomposition_error=%s,"
        "low_rank=%s WHERE id=%s",
        (state, metrics["background_error"], metrics["sparse_peak"], metrics["decomposition_error"],
         metrics["low_rank"], key),
    )
    with conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO sample_zone_analysis(sample_id,zone,background_mean,bleed_peak,needs_touchup) "
            "VALUES (%s,%s,%s,%s,%s)", [(key, *row) for row in regions],
        )
