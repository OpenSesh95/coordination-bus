"""Proofs for durable approvals (shortlist item 5)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from coordination_bus.approvals import (
    ApprovalBook, ApprovalError, FileSaver, InMemorySaver,
    dumps_checkpoint, loads_checkpoint,
)


def conformance(make_saver):
    saver = make_saver()
    assert saver.get("t1") is None
    saver.put("t1", {"a": 1})
    saver.put("t2", {"b": 2})
    assert saver.get("t1") == {"a": 1}
    assert saver.list_threads() == ["t1", "t2"]


def test_saver_conformance_both_backends(tmp_path):
    conformance(lambda: InMemorySaver())
    conformance(lambda: FileSaver(tmp_path))


def test_unknown_schema_version_refuses():
    raw = dumps_checkpoint({"x": 1}).replace('"1.0"', '"9.9"')
    with pytest.raises(ApprovalError):
        loads_checkpoint(raw)


def test_suspend_survives_process_death_and_resumes(tmp_path):
    book = ApprovalBook(FileSaver(tmp_path))
    cp = book.request("thread-7", "Ship the release?", ["yes", "no"], requested_by="desk-a")
    qh = cp["interrupt"]["question_hash"]
    # a new book over the same files = the process died and restarted
    book2 = ApprovalBook(FileSaver(tmp_path))
    assert [p["thread_id"] for p in book2.pending()] == ["thread-7"]
    decided = book2.resume("thread-7", "yes", answered_by="owner", question_hash=qh)
    assert decided["status"] == "decided"
    assert decided["decision"]["scope"] == "thread-7"
    assert book2.pending() == []


def test_decision_is_single_use_and_question_bound(tmp_path):
    book = ApprovalBook(FileSaver(tmp_path))
    cp = book.request("t", "Q1?", ["yes", "no"], requested_by="d")
    qh = cp["interrupt"]["question_hash"]
    with pytest.raises(ApprovalError):
        book.resume("t", "yes", answered_by="o", question_hash="different-question")
    with pytest.raises(ApprovalError):
        book.resume("t", "maybe", answered_by="o", question_hash=qh)
    book.resume("t", "no", answered_by="o", question_hash=qh)
    with pytest.raises(ApprovalError):
        book.resume("t", "yes", answered_by="o", question_hash=qh)


def test_no_ratchet_surface_exists():
    import coordination_bus.approvals as m
    public = [n for n in dir(m) if not n.startswith("_")]
    assert not any("policy" in n.lower() or "always" in n.lower() for n in public), public
    src = Path(m.__file__).read_text().lower()
    assert "proceedalways" not in src.replace(" ", "").replace("_", "")
