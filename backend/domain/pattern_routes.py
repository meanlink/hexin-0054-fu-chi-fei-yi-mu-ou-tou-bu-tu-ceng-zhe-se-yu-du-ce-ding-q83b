from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain import heads, samples
from domain.contracts import SampleInput

router = APIRouter(tags=["Head patterns and screening"])


@router.get("/head-patterns")
def patterns(_user=Depends(allow())):
    with transaction() as conn:
        return conn.execute("SELECT * FROM head_patterns ORDER BY code").fetchall()


@router.get("/coating-recipes")
def recipes(_user=Depends(allow())):
    with transaction() as conn:
        return conn.execute("SELECT * FROM coating_recipes ORDER BY code").fetchall()


@router.get("/head-patterns/{key}")
def pattern(key: int, _user=Depends(allow())):
    with transaction() as conn:
        return {**heads.get(conn, key), "zones": heads.zones(conn, key), "selection": heads.selection(conn, key)}


@router.post("/head-patterns/{key}/samples", status_code=202)
def sample(key: int, body: SampleInput, user=Depends(allow("operator"))):
    with transaction() as conn:
        return samples.queue(conn, key, body, user["id"])
