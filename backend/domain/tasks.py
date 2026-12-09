from core.errors import DomainError

from domain import samples


def run(conn, kind, payload):
    if kind != samples.TASK:
        raise DomainError(422, "Unknown puppet coupon task")
    return samples.execute(conn, payload["sample_id"])
