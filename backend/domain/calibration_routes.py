from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain import calibration, heads, samples
from domain.contracts import BlankInput, RecalibrateRequest

router = APIRouter(tags=["Lighting blanks"])


@router.post("/head-patterns/{key}/blanks", status_code=201)
def register_blank(key: int, body: BlankInput, user=Depends(allow("operator"))):
    with transaction() as conn:
        heads.get(conn, key, lock=True)
        return calibration.register(conn, key, body, user["id"])


@router.get("/head-patterns/{key}/blanks")
def shift_blanks(key: int, shift_code: str, _user=Depends(allow())):
    with transaction() as conn:
        heads.get(conn, key)
        rows = calibration.blanks(conn, key, shift_code)
        profile = calibration.profile(conn, key, shift_code)
        return {"blanks": rows, "profile": profile}


@router.post("/head-patterns/{key}/recalibrate", status_code=202)
def recalibrate(key: int, body: RecalibrateRequest, _user=Depends(allow("operator"))):
    """Re-read every same-shift coupon of this head from its stored raw scan."""
    with transaction() as conn:
        return samples.enqueue_shift_recalibrate(conn, key, body.shift_code)


@router.post("/coating-samples/{key}/recalibrate", status_code=202)
def recalibrate_sample(key: int, body: RecalibrateRequest, _user=Depends(allow("operator"))):
    """Attach a shift to an existing coupon and re-read it in place.

    This is how a coupon registered before the blanks were understood joins
    its shift; the archived raw scan is untouched.
    """
    with transaction() as conn:
        return samples.attach_shift(conn, key, body.shift_code)
