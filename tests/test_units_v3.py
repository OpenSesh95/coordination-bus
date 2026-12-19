"""Round-3 unit coverage: the functions the suites exercised
only end-to-end (or not at all). Written against the code's
real contracts — where a first draft assumed a shape, the
code's shape won and the test pins it."""
import json
import sys

sys.path.insert(0, "src")

import pytest  # noqa: E402

from coordination_bus.schema import (  # noqa: E402
    derive_cost_class, build_event, EventError)
from coordination_bus import signals, bus  # noqa: E402
from coordination_bus.export import _file_watermark  # noqa: E402
from coordination_bus.dispatch import task_classes_of  # noqa: E402


@pytest.mark.parametrize("lane,want", [
    ("seat_job", "seat"), ("seat_subagent", "seat"),
    ("batch_api:anthropic", "batch"),
    ("realtime_api:mistral", "api"),
    ("local", "local"), ("deterministic", "deterministic"),
    ("router_shadow:local", "local"),
    ("router_live:batch:openai", "batch"),
    ("router_shadow:api:mistral", "api"),
    ("router_replay:seat", "seat"),
    (None, None),
])
def test_derive_cost_class(lane, want):
    assert derive_cost_class(lane) == want


def test_derive_cost_class_unmapped_raises():
    with pytest.raises(EventError):
        derive_cost_class("carrier-pigeon")


def test_signals_wrappers_shape(monkeypatch):
    seen = {}
    monkeypatch.setattr(signals, "_emit",
                        lambda argv: seen.update(argv=argv) or 0)
    signals.status("desk-a", "task-b", "delta here")
    assert "--purpose" in seen["argv"] and "ops" in seen["argv"]
    signals.probe("desk-a", "task-b", "p")
    assert "probe-task-b" in seen["argv"]
    signals.watermark("desk-a", "job-1", "2026-11-24T00:00:00Z")
    assert "watermark-job-1" in seen["argv"]


def test_signals_meter_states_tokens(monkeypatch):
    seen = {}
    monkeypatch.setattr(signals, "_emit",
                        lambda argv: seen.update(argv=argv) or 0)
    signals.meter("d", "t", 10, 5, lane_class="local")
    assert "meter" in seen["argv"] and "10" in seen["argv"]


def test_file_watermark_round_trip(tmp_path):
    f = tmp_path / "m.jsonl"
    wm, total = _file_watermark(str(f))
    assert total == 0 and wm.startswith("1970")
    f.write_text(json.dumps(
        {"type": "header", "watermark_to": "2026-11-24T00:00:00Z",
         "rows": 1}
    ) + "\n" + json.dumps({"event_id": "x"}) + "\n")
    wm, _ = _file_watermark(str(f))
    assert wm == "2026-11-24T00:00:00Z"


def test_flush_spool_replays_and_keeps_failures(tmp_path,
                                                monkeypatch):
    spool = tmp_path / "spool.jsonl"
    rows = [build_event("d", f"t-{i}", "note", purpose="ops")
            for i in range(3)]
    spool.write_text("".join(json.dumps(r) + "\n" for r in rows))
    monkeypatch.setattr(bus, "SPOOL", str(spool))
    sent = []
    monkeypatch.setattr(bus, "insert_event",
                        lambda tok, row: sent.append(row))
    assert bus.flush_spool(token="tok") == 3
    assert len(sent) == 3
    assert spool.read_text() == ""
    spool.write_text(json.dumps(rows[0]) + "\n")

    def boom(tok, row):
        raise RuntimeError("down")
    monkeypatch.setattr(bus, "insert_event", boom)
    assert bus.flush_spool(token="tok") == 0
    assert len(spool.read_text().strip().splitlines()) == 1


def test_task_classes_of_collects_every_key():
    task = {"task_class": "a", "category": "b", "class": "c",
            "authority_class": "d"}
    assert set(task_classes_of(task)) == {"a", "b", "c", "d"}
    assert task_classes_of({}) == []
    # a truthy non-string value is carried (and simply never
    # matches a class set) — the code's real contract
    assert task_classes_of({"task_class": 7}) == [7]
