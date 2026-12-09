def seed(conn):
    first = conn.execute("INSERT INTO head_patterns(code,substrate,thickness_limit_mm,background_limit,bleed_limit) "
                         "VALUES ('PUPPET-H5','wood',0.32,0.035,0.09) "
                         "ON CONFLICT DO NOTHING RETURNING id").fetchone()
    if first is None:
        return
    with conn.cursor() as cursor:
        cursor.executemany("INSERT INTO head_zones(head_id,ordinal,label,aim_reflectance) VALUES (%s,%s,%s,%s)",
                           [(first["id"], i, name, .60) for i, name in enumerate(
                               ("左眉", "额心", "右眉", "左颊", "右颊", "鼻梁", "唇下", "下颌边"))])
        cursor.executemany("INSERT INTO coating_recipes(code,substrate,coat_mm) VALUES (%s,%s,%s)",
                           [("WOOD-SOFT", "wood", .10), ("WOOD-DENSE", "wood", .17), ("PAPER-BASE", "paper", .11)])
