from core.errors import DomainError


def get(conn, key, *, lock=False):
    sql = "SELECT * FROM head_patterns WHERE id=%s" + (" FOR UPDATE" if lock else "")
    row = conn.execute(sql, (key,)).fetchone()
    if not row:
        raise DomainError(404, "Puppet head pattern not found")
    return row


def zones(conn, key):
    return conn.execute("SELECT * FROM head_zones WHERE head_id=%s ORDER BY ordinal", (key,)).fetchall()


def recipe(conn, key):
    row = conn.execute("SELECT * FROM coating_recipes WHERE id=%s", (key,)).fetchone()
    if not row:
        raise DomainError(404, "Coating recipe not found")
    return row


def selection(conn, key):
    return conn.execute("SELECT * FROM coating_selections WHERE head_id=%s", (key,)).fetchone()
