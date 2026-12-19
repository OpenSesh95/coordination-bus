"""Choke-point CLI tests (Part 2 completion, 2026-11-27).

The CLI wraps decide_route / emit_route. Tests inject a
fake brain pick and a fake emitter so nothing here touches
the live table or the brain; arm draws are found through
draw_arm itself, never hardcoded.
Run: python -m pytest tests/test_dispatch_run.py -q
"""
import importlib.util
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__),
                                "..", "src"))
from coordination_bus import dispatch as D  # noqa: E402

spec = importlib.util.spec_from_file_location(
    "dispatch_run",
    os.path.join(os.path.dirname(__file__), "..", "scripts",
                 "dispatch_run.py"))
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)


def _pick(lane="batch_api:anthropic", model="mistral-large-2512"):
    # _timed_pick times the call itself: the pick returns
    # (lane, model, tokens_in, tokens_out) — four values.
    return lambda task: (lane, model, 10, 5)


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def pinned_config(tmp_path, monkeypatch):
    """Hermetic-config rule: decide_route reads the dispatch
    config from the environment — pin a fixture config so
    the test measures the code, not this machine's live
    config (or its absence)."""
    cfg = tmp_path / "dispatch-config.json"
    cfg.write_text(json.dumps({"brain_share_pct": 25}))
    monkeypatch.setenv("BUS_DISPATCH_CONFIG", str(cfg))


def _task_id_for(arm):
    for i in range(500):
        tid = f"choke-test-{i}"
        if D.draw_arm(tid, 25) == arm:
            return tid
    raise AssertionError("no task id found for arm " + arm)


def test_decide_b_draw_needs_no_brain():
    tid = _task_id_for("B")
    d = D.decide_route(tid, {"task_class": "extraction"},
                       "seat_job", brain_pick=_pick())
    assert d == {"arm": "B", "seat_lane": "seat_job"}


def test_decide_a_draw_carries_the_pick():
    tid = _task_id_for("A")
    d = D.decide_route(tid, {"task_class": "extraction"},
                       "seat_job", brain_pick=_pick())
    assert d["arm"] == "A"
    assert d["brain_lane"] == "batch_api:anthropic"
    assert d["brain_tokens"] == (10, 5)


def test_decide_gated_class_refuses():
    d = D.decide_route("any", {"task_class": "x",
                               "authority_class": "money_out"},
                       "seat_job", brain_pick=_pick())
    assert "gated" in d


def test_complete_gated_decision_never_emits(capsys,
                                             monkeypatch):
    monkeypatch.setattr(cli, "emit_route",
                        lambda *a, **k: 1 / 0)
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".json",
                                     delete=False) as f:
        json.dump({"gated": "never-brain class: money_out"}, f)
        path = f.name
    monkeypatch.setattr(sys, "argv",
                        ["x", "complete", "--desk", "d",
                         "--task-id", "t", "--decision", path,
                         "--executed-lane", "seat_job"])
    assert cli.main() == 0
    out = json.loads(capsys.readouterr().out)
    assert out["emitted"] is False


def test_complete_spool_is_success_not_failure(monkeypatch,
                                               capsys):
    import tempfile
    monkeypatch.setattr(cli, "emit_route", lambda *a, **k: 3)
    with tempfile.NamedTemporaryFile("w", suffix=".json",
                                     delete=False) as f:
        json.dump({"arm": "B", "seat_lane": "seat_job"}, f)
        path = f.name
    monkeypatch.setattr(sys, "argv",
                        ["x", "complete", "--desk", "d",
                         "--task-id", "t", "--decision", path,
                         "--executed-lane", "seat_job"])
    assert cli.main() == 0
    out = json.loads(capsys.readouterr().out)
    assert out["emit_state"] == "spooled"
