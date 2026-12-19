"""Item 3 proofs: the disposition typing + the no-blind-retry rule."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pkg"))
from coordination_bus.disposition import classify, retry_permitted, DISPOSITIONS
from coordination_bus.schema import build_event, EventError


def test_classify():
    assert classify(False, False) == "not_delivered"
    assert classify(False, True) == "not_delivered"
    assert classify(True, True) == "delivered"
    assert classify(True, False) == "delivered_unverified"


def test_retry_rule():
    assert retry_permitted("not_delivered") is True
    assert retry_permitted("delivered") is False
    # THE rule: an unconfirmed effect is never blind-retried.
    assert retry_permitted("delivered_unverified") is False
    # Legacy untyped rows keep prior behavior.
    assert retry_permitted(None) is True


def test_schema_accepts_and_refuses():
    row = build_event("desk-a", "task-a", "completed", disposition="delivered_unverified")
    assert row["disposition"] == "delivered_unverified"
    row = build_event("desk-a", "task-a", "completed")
    assert row["disposition"] is None
    try:
        build_event("desk-a", "task-a", "completed", disposition="probably-sent")
        raise AssertionError("untyped disposition accepted")
    except EventError:
        pass
    assert set(DISPOSITIONS) == {"delivered", "not_delivered", "delivered_unverified"}
