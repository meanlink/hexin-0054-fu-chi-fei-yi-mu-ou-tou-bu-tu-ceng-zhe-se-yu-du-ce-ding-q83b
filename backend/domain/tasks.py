from core.errors import DomainError
from domain import samples


def run(conn, kind, payload):
    if kind != samples.TASK:
        raise DomainError(422, "Unknown puppet coupon task")
    if "sample_codes" in payload:
        cache = {}
        return {"samples": [
            samples.execute(conn, sample_id, trigger="submit", cache=cache)
            for sample_id in samples.pending_ids(conn, payload["sample_codes"])
        ]}
    trigger = "recalibrate" if payload.get("recalibrate") else "submit"
    return samples.execute(conn, payload["sample_id"], trigger=trigger)
