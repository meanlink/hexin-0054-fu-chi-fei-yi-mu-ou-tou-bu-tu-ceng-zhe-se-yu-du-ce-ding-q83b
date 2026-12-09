"""Pure-logic checks for lighting calibration; no database needed.

Run with: python3 -m pytest tests -q   (from backend/)
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from domain import calibration, zone_policy  # noqa: E402

HEAD = {"code": "PUPPET-H5", "background_limit": 0.035, "bleed_limit": 0.09}
TARGETS = [0.60] * 8


def blank_cells(rng, level, dust=None, dust_value=0.05):
    cells = level + rng.normal(0, 0.003, (5, 8))
    if dust is not None:
        cells[:, dust] -= dust_value
    return cells


def row(code, phase, cells, state=None, dust_zone=None, blank_id=1):
    return {
        "id": blank_id,
        "blank_code": code,
        "shift_code": "S1",
        "phase": phase,
        "scan_values": cells.ravel().tolist(),
        "state": state or calibration.inspect(cells)[0],
        "dust_zone": dust_zone if dust_zone is not None else calibration.inspect(cells)[1],
    }


def test_clean_blank_is_valid():
    rng = np.random.default_rng(1)
    state, dust_zone, dirty, peak = calibration.inspect(blank_cells(rng, 0.60).ravel())
    assert (state, dust_zone, dirty) == ("valid", None, [])


def test_dust_on_one_zone_is_contaminated():
    rng = np.random.default_rng(2)
    state, dust_zone, dirty, _ = calibration.inspect(blank_cells(rng, 0.60, dust=3, dust_value=0.04).ravel())
    assert state == "contaminated"
    assert dust_zone == 3 and dirty == [3]


def test_two_dirty_zones_are_unusable():
    rng = np.random.default_rng(3)
    cells = blank_cells(rng, 0.60)
    cells[:, 1] -= 0.03
    cells[:, 5] -= 0.04
    state, _, dirty, _ = calibration.inspect(cells.ravel())
    assert state == "unusable" and dirty == [1, 5]


def profile_rows():
    rng = np.random.default_rng(10)
    pre = [blank_cells(rng, 0.60) for _ in range(2)]
    mid = [blank_cells(rng, 0.47) for _ in range(2)]
    return [
        row("B1", "pre", pre[0], blank_id=1),
        row("B2", "pre", pre[1], blank_id=2),
        row("B3", "mid", mid[0], blank_id=3),
        row("B4", "mid", mid[1], blank_id=4),
    ]


def test_offset_recovers_the_lighting_drop():
    profile = calibration.build_profile("S1", profile_rows())
    assert profile["available"]
    offset = np.asarray(profile["offset"])
    assert np.allclose(offset, 0.13, atol=0.01)


def test_dusty_mid_blank_is_masked_not_used():
    rows = profile_rows()
    rows[2] = row("B3", "mid", blank_cells(np.random.default_rng(11), 0.47, dust=3, dust_value=0.08), blank_id=3)
    profile = calibration.build_profile("S1", rows)
    assert 3 in profile["masked_blank_ids"]
    assert 3 not in profile["mid_blank_ids"]
    assert profile["available"]


def test_only_dusty_zone_is_filled_from_other_angles():
    rng = np.random.default_rng(12)
    rows = [
        row("B1", "pre", blank_cells(rng, 0.60), blank_id=1),
        row("B2", "mid", blank_cells(rng, 0.47, dust=3, dust_value=0.08), blank_id=2),
    ]
    profile = calibration.build_profile("S1", rows)
    assert profile["available"]
    assert profile["filled_zones"] == [3]
    offset = np.asarray(profile["offset"])
    assert np.allclose(offset, 0.13, atol=0.01)


def test_good_sample_stays_ready_after_bad_light():
    rng = np.random.default_rng(20)
    rows = profile_rows()
    profile = calibration.build_profile("S1", rows)
    raw = 0.47 + rng.normal(0, 0.004, (5, 8))  # whole face reads 0.13 low
    calibrated, meta, signature = calibration.prepare(raw.ravel(), profile, HEAD)
    assert meta["applied"]
    state, _, regions = zone_policy.classify(calibrated, TARGETS, HEAD)
    assert state == "ready", regions


def test_uncalibrated_good_sample_reads_as_full_rework():
    rng = np.random.default_rng(20)
    raw = 0.47 + rng.normal(0, 0.004, (5, 8))
    state, _, _ = zone_policy.classify(raw.ravel(), TARGETS, HEAD)
    assert state == "rework_full"


def test_real_left_cheek_touchup_is_local_after_calibration():
    rng = np.random.default_rng(21)
    profile = calibration.build_profile("S1", profile_rows())
    raw = 0.468 + rng.normal(0, 0.003, (5, 8))  # good coupon under the new light
    raw[2, 3] = 0.18  # third angle, left cheek (ordinal 3) still under-covered
    calibrated, meta, _ = calibration.prepare(raw.ravel(), profile, HEAD)
    state, _, regions = zone_policy.classify(calibrated, TARGETS, HEAD)
    assert state == "rework_local"
    assert [r[0] for r in regions if r[3]] == [3]


def test_missing_light_phase_cannot_calibrate():
    rows = [r for r in profile_rows() if r["phase"] == "pre"]
    profile = calibration.build_profile("S1", rows)
    assert not profile["available"]
    assert "mid" in profile["reason"]


def test_prepare_without_profile_leaves_raw_untouched():
    raw = (0.47 + np.random.default_rng(4).normal(0, 0.002, (5, 8)).ravel()).tolist()
    calibrated, meta, _ = calibration.prepare(raw, None, HEAD)
    assert not meta["applied"] and np.allclose(calibrated, raw)


def test_signature_is_stable_and_order_independent():
    profile = calibration.build_profile("S1", profile_rows())
    raw = np.full(40, 0.47).tolist()
    _, _, first = calibration.prepare(raw, profile, HEAD)
    _, _, second = calibration.prepare(raw, profile, HEAD)
    assert first == second
    # Reordering the same blank set must not change the offset or signature.
    reordered = calibration.build_profile("S1", list(reversed(profile_rows())))
    _, _, third = calibration.prepare(raw, reordered, HEAD)
    assert first == third
    # A different blank population is a different provenance.
    fewer = calibration.build_profile("S1", profile_rows()[:3])
    _, _, fourth = calibration.prepare(raw, fewer, HEAD)
    assert first != fourth


def test_oversized_offset_is_refused():
    rng = np.random.default_rng(30)
    rows = [
        row("B1", "pre", blank_cells(rng, 0.90), blank_id=1),
        row("B2", "mid", blank_cells(rng, 0.20), blank_id=2),
    ]
    profile = calibration.build_profile("S1", rows)
    assert not profile["available"]


def test_batch_decomposition_time_budget():
    """300 coupons must screen well inside the 70 s read-back budget."""
    import time

    rng = np.random.default_rng(40)
    profile = calibration.build_profile("S1", profile_rows())
    scans = []
    for i in range(300):
        raw = 0.47 + rng.normal(0, 0.005, 40)
        if i % 7 == 0:
            raw[2 * 8 + 3] = 0.31
        scans.append(raw)
    started = time.perf_counter()
    for raw in scans:
        calibrated, _, _ = calibration.prepare(raw, profile, HEAD)
        zone_policy.classify(calibrated, TARGETS, HEAD)
    elapsed = time.perf_counter() - started
    assert elapsed < 70
