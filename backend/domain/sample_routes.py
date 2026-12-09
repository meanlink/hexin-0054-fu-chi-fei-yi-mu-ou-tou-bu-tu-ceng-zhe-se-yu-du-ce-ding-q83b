from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain import archive, rework, sample_store
from domain.contracts import ArchiveNote, Replacement

router = APIRouter(tags=["Coating analysis, correction and archive"])


@router.get("/coating-samples/{key}")
def sample(key: int, _user=Depends(allow())):
    with transaction() as conn:
        return sample_store.detail(conn, key)


@router.post("/coating-samples/{key}/select", status_code=201)
def choose(key: int, body: ArchiveNote, user=Depends(allow("admin"))):
    with transaction() as conn:
        return archive.choose(conn, key, user["id"], body.note)


@router.get("/coat-rework/{key}")
def rework_order(key: int, _user=Depends(allow())):
    with transaction() as conn:
        return rework.get(conn, key)


@router.post("/coat-rework/{key}/rescan", status_code=202)
def rescan(key: int, body: Replacement, user=Depends(allow("operator"))):
    with transaction() as conn:
        return rework.submit(conn, key, body, user["id"])
