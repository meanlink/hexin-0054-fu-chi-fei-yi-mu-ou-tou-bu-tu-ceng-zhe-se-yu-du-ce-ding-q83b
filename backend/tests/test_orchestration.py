"""Orchestration checks with an in-memory stand-in for the database.

The SQL is matched by statement shape, so this verifies the state machine
(screening, revisioning, order reconciliation and retry idempotency) without
needing a live PostgreSQL.
"""
import numpy as np

from domain import calibration, samples, tasks


class Result:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row

    def fetchall(self):
        return self.row or []


class FakeConn:
    def __init__(self, raw, blank_rows):
        self.head = {"id": 1, "code": "PUPPET-H5", "substrate": "wood",
                     "thickness_limit_mm": 0.32, "background_limit": 0.035, "bleed_limit": 0.09}
        self.sample = {
            "id": 1, "head_id": 1, "recipe_id": 1, "coats": 2, "shift_code": "S1",
            "scan_values": list(raw), "state": "queued", "analysis_signature": None,
            "revision": 1, "sample_code": "X-1", "calibrated_scan_values": None,
            "calibration": None, "background_error": None, "sparse_peak": None,
            "decomposition_error": None, "low_rank": None,
        }
        self.blanks = blank_rows
        self.rework = None
        self.rework_history = []
        self.submitted = []
        self.sample_history = []
        self.zones = [{"ordinal": i, "aim_reflectance": 0.6} for i in range(8)]
        self.zone_analysis = []

    def execute(self, sql, params=None):
        text = " ".join(sql.split())
        if "INSERT INTO coating_samples" in text:
            raise AssertionError("this fake only re-reads an existing coupon")
        if "FROM coating_samples WHERE id" in text:
            return Result(dict(self.sample))
        if "FROM head_patterns" in text:
            return Result(dict(self.head))
        if "FROM head_zones" in text:
            return Result(list(self.zones))
        if "FROM calibration_blanks" in text:
            return Result(list(self.blanks))
        if "INSERT INTO coat_rework_history" in text:
            self.rework_history.append({"revision": params[1], "scope": params[2],
                                        "zones": list(params[3]), "state": params[4],
                                        "note": params[5]})
            return Result(None)
        if "INSERT INTO coat_rework(" in text:
            self.rework = {"id": 7, "source_sample_id": 1, "head_id": 1,
                           "scope": params[2], "zones": list(params[3]),
                           "replacement_id": None, "state": "awaiting", "revision": 1,
                           "note": params[4]}
            return Result(dict(self.rework))
        if 'UPDATE coat_rework SET state=' in text and "superseded" in text:
            self.rework["state"] = "superseded"
            return Result(None)
        if "UPDATE coat_rework SET scope" in text:
            self.rework.update(scope=params[0], zones=list(params[1]), revision=params[2],
                               state="awaiting", replacement_id=None, note=params[3])
            return Result(None)
        if "UPDATE coat_rework SET state=" in text:
            self.rework["state"] = params[0]
            return Result(None)
        if "SELECT 1 FROM coat_rework WHERE source_sample_id" in text:
            signed = self.rework and self.rework["state"] in {"measured", "succeeded"}
            return Result({"?column?": 1} if signed else None)
        if "SELECT 1 FROM coat_rework WHERE replacement_id" in text:
            return Result(None)
        if "FROM coat_rework WHERE source_sample_id" in text:
            return Result(dict(self.rework) if self.rework else None)
        if "SELECT * FROM coat_rework WHERE replacement_id" in text:
            return Result(None)
        if "FROM coat_rework WHERE id" in text:
            return Result(dict(self.rework))
        if "UPDATE coating_samples SET state" in text:
            (self.sample["state"], self.sample["background_error"], self.sample["sparse_peak"],
             self.sample["decomposition_error"], self.sample["low_rank"],
             self.sample["calibrated_scan_values"], self.sample["calibration"],
             self.sample["analysis_signature"], self.sample["revision"]) = (
                 params[0], params[1], params[2], params[3], params[4], params[5],
                 params[6], params[7], params[8])
            self.submitted.append(params[7])
            return Result(None)
        if "DELETE FROM sample_zone_analysis" in text:
            self.zone_analysis = []
            return Result(None)
        if "INSERT INTO sample_analysis_history" in text:
            self.sample_history.append({"revision": params[1], "state": params[2],
                                        "calibration": params[7], "trigger": params[9],
                                        "differs": "DO UPDATE" not in text})
            return Result(None)
        if "FROM sample_analysis_history" in text:
            return Result(list(self.sample_history))
        if "FROM sample_zone_analysis" in text:
            return Result(list(self.zone_analysis))
        if "FROM coat_rework_history" in text:
            return Result(list(self.rework_history))
        return Result(None)

    def cursor(self):
        conn = self

        class Cursor:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def executemany(self, _sql, rows):
                conn.zone_analysis = [
                    {"sample_id": r[0], "zone": r[1], "background_mean": r[2],
                     "bleed_peak": r[3], "needs_touchup": r[4]} for r in rows
                ]

        return Cursor()


def blank_rows():
    rng = np.random.default_rng(3)
    rows = []
    for index, (phase, level) in enumerate([("pre", 0.60), ("pre", 0.60),
                                            ("mid", 0.47), ("mid", 0.47)], start=1):
        cells = level + rng.normal(0, 0.003, (5, 8))
        state, dust_zone, dirty, peak = calibration.inspect(cells.ravel())
        rows.append({"id": index, "phase": phase, "shift_code": "S1",
                     "scan_values": cells.ravel().tolist(), "state": state,
                     "dust_zone": dust_zone})
    return rows


def good_raw(seed=4, dimmed=True):
    rng = np.random.default_rng(seed)
    level = 0.47 if dimmed else 0.598
    return (level + rng.normal(0, 0.004, (5, 8))).ravel()


def test_one_signed_read_gets_calibrated_and_ready():
    conn = FakeConn(good_raw(), blank_rows())
    out = samples.execute(conn, 1, trigger="submit")
    assert out["state"] == "ready"
    assert out["calibration"]["applied"]
    assert out["rework"] is None


def test_retried_read_same_signature_keeps_one_history_row():
    conn = FakeConn(good_raw(), blank_rows())
    samples.execute(conn, 1, trigger="submit")
    revision_after_first = conn.sample["revision"]
    samples.execute(conn, 1, trigger="recalibrate")
    assert conn.sample["revision"] == revision_after_first
    assert len(conn.submitted) == 2 and conn.submitted[0] == conn.submitted[1]
    assert len(conn.sample_history) == 2
    assert not conn.sample_history[1]["differs"]


def test_corrected_blank_rewrites_an_unsigned_full_order_to_ready():
    dimmed = good_raw()
    conn = FakeConn(dimmed, blank_rows())
    # First the blanks are missing for this shift: the coupon looks like a full recoat.
    conn.blanks = []
    samples.execute(conn, 1, trigger="submit")
    assert conn.sample["state"] == "rework_full"
    assert conn.rework["scope"] == "full" and conn.rework["state"] == "awaiting"
    # The valid blank pair arrives; a re-read must not need a new sample.
    conn.blanks = blank_rows()
    out = samples.execute(conn, 1, trigger="recalibrate")
    assert out["state"] == "ready"
    assert conn.rework["state"] == "superseded"
    assert conn.sample["revision"] == 2
    assert len(conn.sample_history) == 2
    assert {r["state"] for r in conn.rework_history} == {"awaiting", "superseded"}


def test_real_local_touchup_opens_local_order_after_calibration():
    raw = good_raw(seed=9).reshape(5, 8)
    raw[2, 3] = 0.18
    conn = FakeConn(raw.ravel(), blank_rows())
    out = samples.execute(conn, 1, trigger="submit")
    assert out["state"] == "rework_local"
    assert conn.rework["scope"] == "local" and conn.rework["zones"] == [3]


def test_signed_coupon_is_never_rewritten():
    conn = FakeConn(good_raw(), [])
    conn.sample["state"] = "archived"
    out = samples.execute(conn, 1, trigger="recalibrate")
    assert out["state"] == "archived"
    assert conn.sample_history == []


def test_batch_job_screens_all_pending_and_is_retry_safe(monkeypatch):
    conn = FakeConn(good_raw(), blank_rows())
    codes = [f"B-{i}" for i in range(300)]
    resolved = iter([list(range(1, len(codes) + 1)), []])

    def pending(*_args, **_kwargs):
        return next(resolved)

    monkeypatch.setattr(samples, "pending_ids", pending)
    payload = {"sample_codes": codes}
    result = tasks.run(conn, samples.TASK, payload)
    retry = tasks.run(conn, samples.TASK, payload)
    assert retry == {"samples": []}
    assert result["samples"] and all(item["calibration"]["applied"] for item in result["samples"])


def test_analysis_signature_changes_only_with_inputs():
    conn = FakeConn(good_raw(), blank_rows())
    _, _, first = calibration.prepare(conn.sample["scan_values"],
                                      calibration.build_profile("S1", conn.blanks),
                                      conn.head)
    _, _, same = calibration.prepare(conn.sample["scan_values"],
                                     calibration.build_profile("S1", conn.blanks),
                                     conn.head)
    assert first == same
