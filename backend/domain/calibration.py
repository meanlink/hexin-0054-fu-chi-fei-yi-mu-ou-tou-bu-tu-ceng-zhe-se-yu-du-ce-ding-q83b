import json
import warnings
from hashlib import sha256

import numpy as np

from core.errors import DomainError

# A blank coupon is uniform: after removing the per-angle lighting level, any
# face-zone deviation above this counts as contamination. Dust on one zone
# shows up well above this on every angle that can see it.
DUST_LIMIT = 0.02
# A lighting change bigger than this is not something a blank can certify.
MAX_OFFSET = 0.5
SIGNATURE_DIGITS = 9
POLICY_VERSION = "v1"


def inspect(scan_values):
    """Classify a blank coupon read and locate dusty face zones.

    Rows are scan angles, columns are face zones. A clean blank differs across
    angles only by the lighting level, so removing each angle's own mean leaves
    a uniform surface. Dust cannot hide behind that subtraction: a darkened
    zone keeps lowering its column average at every angle.
    """
    cells = np.asarray(scan_values, dtype=float).reshape(5, 8)
    residual = cells - cells.mean(axis=1, keepdims=True)
    zone_scores = residual.mean(axis=0)
    zone_hits = [z for z in range(8) if abs(float(zone_scores[z])) > DUST_LIMIT]
    cell_hits = [int(z) for z in np.flatnonzero(np.max(np.abs(residual), axis=0) > DUST_LIMIT)]
    dirty = sorted(set(zone_hits) | set(cell_hits))
    peak = float(np.max(np.abs(residual)))
    worst = int(np.argmax(np.abs(zone_scores)))
    if not dirty:
        return "valid", None, [], peak
    if len(dirty) == 1:
        return "contaminated", dirty[0], dirty, peak
    return "unusable", worst, dirty, peak


def register(conn, head_id, body, actor):
    cells = np.asarray(body.scan, dtype=float).reshape(5, 8).ravel().tolist()
    existing = conn.execute(
        "SELECT * FROM calibration_blanks WHERE blank_code=%s", (body.blank_code,)
    ).fetchone()
    if existing is not None:
        if (
            existing["head_id"] == head_id
            and existing["shift_code"] == body.shift_code
            and existing["phase"] == body.phase
            and np.allclose(np.asarray(existing["scan_values"]), np.asarray(cells), atol=1e-9)
        ):
            return existing
        raise DomainError(409, "The blank code is already registered with a different read")
    state, dust_zone, dirty, peak = inspect(cells)
    return conn.execute(
        "INSERT INTO calibration_blanks(head_id,blank_code,shift_code,phase,operator_id,"
        "scan_values,state,dust_zone,dirty_zones,peak_deviation) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
        (head_id, body.blank_code, body.shift_code, body.phase, actor, cells,
         state, dust_zone, dirty, peak),
    ).fetchone()


def blanks(conn, head_id, shift_code):
    return conn.execute(
        "SELECT * FROM calibration_blanks WHERE head_id=%s AND shift_code=%s ORDER BY id",
        (head_id, shift_code),
    ).fetchall()


def _median_cells(rows):
    """Per-cell median over usable blanks, ignoring each blank's dusty zone."""
    stack = np.asarray([row["scan_values"] for row in rows], dtype=float).reshape(-1, 5, 8)
    for index, row in enumerate(rows):
        if row["dust_zone"] is not None:
            stack[index, :, row["dust_zone"]] = np.nan
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        return np.nanmedian(stack, axis=0)


def profile(conn, head_id, shift_code):
    if not shift_code:
        return build_profile(shift_code, [])
    return build_profile(shift_code, blanks(conn, head_id, shift_code))


def build_profile(shift_code, rows):
    """Build the effective blank offset for one shift.

    Clean blanks are used whole. A blank dusty on exactly one zone still
    certifies the other zones, so only that zone is masked; a blank dirty in
    more than one zone is dropped. Missing cells (the dusty zone of a lone
    blank) borrow the median of the same angle's other zones, because the
    lighting change measured by a blank pair is uniform across the face.
    """
    result = {
        "shift_code": shift_code,
        "policy": POLICY_VERSION,
        "usable_blank_ids": [],
        "used_blank_ids": [],
        "masked_blank_ids": [],
        "excluded_blank_ids": [],
        "pre_blank_ids": [],
        "mid_blank_ids": [],
    }
    if not shift_code:
        result.update(available=False, reason="No shift was recorded for this sample")
        return result
    for row in rows:
        if row["state"] == "valid":
            result["usable_blank_ids"].append(row["id"])
        elif row["state"] == "contaminated":
            result["masked_blank_ids"].append(row["id"])
        else:
            result["excluded_blank_ids"].append(row["id"])
    usable = [row for row in rows if row["state"] in {"valid", "contaminated"}]
    valid = [row for row in usable if row["state"] == "valid"]
    for phase, key in (("pre", "pre_blank_ids"), ("mid", "mid_blank_ids")):
        result[key] = sorted(row["id"] for row in valid if row["phase"] == phase)
    pre = [row for row in usable if row["phase"] == "pre"]
    mid = [row for row in usable if row["phase"] == "mid"]
    if not pre or not mid:
        result.update(available=False,
                      reason="A usable pre-change and mid-change blank are both required")
        return result
    offset = _median_cells(pre) - _median_cells(mid)
    missing = ~np.isfinite(offset)
    filled = []
    for angle in range(5):
        zone_missing = missing[angle]
        if not zone_missing.any():
            continue
        known = offset[angle][~zone_missing]
        if known.size:
            offset[angle][zone_missing] = np.nanmedian(known)
            filled.extend(int(z) for z in np.flatnonzero(zone_missing))
    if np.isnan(offset).any():
        overall = offset[np.isfinite(offset)]
        if overall.size:
            offset = np.where(np.isfinite(offset), offset, np.nanmedian(overall))
    if np.isnan(offset).any():
        result.update(available=False, reason="No blank cell is usable for this shift")
        return result
    peak = float(np.max(np.abs(offset)))
    if peak > MAX_OFFSET:
        result.update(available=False, offset_peak=peak,
                      reason="The blank offset is too large to trust")
        return result
    result.update(
        available=True,
        applied=True,
        used_blank_ids=sorted(row["id"] for row in usable),
        offset=[[round(float(value), SIGNATURE_DIGITS) for value in row] for row in offset],
        offset_peak=peak,
        filled_zones=sorted(set(filled)),
    )
    return result


def prepare(scan_values, blank_profile, head):
    """Apply the shift offset to a raw read and derive a stable signature.

    The raw scan is never rewritten; this is a pure function of the stored
    read, the blanks of its shift and the head pattern, so any read-back is
    reproducible and a repeated retry signs the same result.
    """
    raw = np.asarray(scan_values, dtype=float).reshape(5, 8)
    applied = bool(blank_profile and blank_profile.get("available"))
    if applied:
        offset = np.asarray(blank_profile["offset"], dtype=float)
        # Clamping only guards the reflectance range; a true reading that
        # saturates at 0 or 1 would be physically impossible for a coupon.
        calibrated = np.clip(raw + offset, 0.0, 1.0)
        reason = None
    else:
        offset = np.zeros((5, 8), dtype=float)
        calibrated = raw
        reason = (blank_profile or {}).get("reason", "No shift was recorded for this sample")
    meta = {
        "shift_code": (blank_profile or {}).get("shift_code"),
        "policy": POLICY_VERSION,
        "applied": applied,
        "reason": reason,
        "pre_blank_ids": (blank_profile or {}).get("pre_blank_ids", []),
        "mid_blank_ids": (blank_profile or {}).get("mid_blank_ids", []),
        "used_blank_ids": (blank_profile or {}).get("used_blank_ids", []),
        "usable_blank_ids": (blank_profile or {}).get("usable_blank_ids", []),
        "masked_blank_ids": (blank_profile or {}).get("masked_blank_ids", []),
        "excluded_blank_ids": (blank_profile or {}).get("excluded_blank_ids", []),
        "filled_zones": (blank_profile or {}).get("filled_zones", []),
        "offset_peak": (blank_profile or {}).get("offset_peak"),
        "offset": [[round(float(value), SIGNATURE_DIGITS) for value in row] for row in offset],
    }
    signature_source = {
        "scan": [round(float(value), SIGNATURE_DIGITS) for value in raw.ravel()],
        "offset": meta["offset"],
        "pre": meta["pre_blank_ids"],
        "mid": meta["mid_blank_ids"],
        "used": meta["used_blank_ids"],
        "excluded": meta["excluded_blank_ids"],
        "applied": applied,
        "head": [head["code"], head["background_limit"], head["bleed_limit"]],
        "policy": POLICY_VERSION,
    }
    signature = sha256(
        json.dumps(signature_source, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return calibrated.ravel().tolist(), meta, signature
