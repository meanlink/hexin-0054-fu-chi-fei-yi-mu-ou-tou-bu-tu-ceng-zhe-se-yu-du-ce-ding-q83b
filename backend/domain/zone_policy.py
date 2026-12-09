import numpy as np

from domain.robust_pca import separate


def classify(scan_values, targets, head):
    reflectance = np.asarray(scan_values).reshape(5, 8)
    delta = np.asarray(targets) - reflectance
    base, bleed, error, rank = separate(delta)
    background = base.mean(axis=0)
    peaks = np.max(np.abs(bleed), axis=0)
    overall = float(np.max(np.abs(background)))
    local = [int(i) for i in np.flatnonzero(peaks > head["bleed_limit"])]
    if error > 1e-4 or overall > head["background_limit"]:
        state = "rework_full"
    elif local:
        state = "rework_local"
    else:
        state = "ready"
    metrics = {
        "background_error": overall,
        "sparse_peak": float(peaks.max()),
        "decomposition_error": error,
        "low_rank": rank,
    }
    results = [(i, float(base_val), float(peak), i in local)
               for i, (base_val, peak) in enumerate(zip(background, peaks, strict=True))]
    return state, metrics, results
