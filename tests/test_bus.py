"""Tests for the schema contract + the aggregation math.

The transport (BigQuery) is not tested here — it is proven at the acting
layer by the first live emit. Everything deterministic is tested here.
"""
import json
import sys
from datetime import datetime, timezone, timedelta

sys.path.insert(0, "src")

from coordination_bus.schema import build_event, EventError
from coordination_bus.aggregate import aggregate, render_text

NOW = datetime(2026, 11, 23, 7, 0, 0, tzinfo=timezone.utc)


def _row(desk, task, state, minutes_ago, **kw):
    ts = NOW - timedelta(minutes=minutes_ago)
    return build_event(desk, task, state, ts=ts, **kw)


def test_event_shape_and_null_tokens():
    e = build_event("coding-studio", "mitya-sweep", "completed",
                    delta="done", ts=NOW)
    assert e["tokens_in"] is None and e["tokens_out"] is None
    assert e["state"] == "completed" and e["purpose"] == "ops"
    assert len(e["event_id"]) == 36


def test_refusals():
    for bad in (
        lambda: build_event("Coding Studio", "t", "completed"),
        lambda: build_event("coding-studio", "t", "vanished"),
        lambda: build_event("coding-studio", "t", "completed", purpose="secret"),
        lambda: build_event("coding-studio", "t", "completed", delta="x" * 201),
        lambda: build_event("coding-studio", "t", "note", tokens_in=-1),
    ):
        try:
            bad()
        except EventError:
            continue
        raise AssertionError("expected EventError")


def test_aggregate_counts_exceptions_staleness():
    rows = [
        _row("coding-studio", "mitya-sweep", "completed", 30, delta="27 of 28"),
        _row("coding-studio", "bus-build", "started", 5),
        _row("cloud-finops", "duty", "blocked", 60, delta="capacity"),
        _row("token-burn", "meter", "note", 10, purpose="meter",
             tokens_in=100, tokens_out=25),
    ]
    st = aggregate(rows, NOW, known_desks=["coding-studio", "cloud-finops",
                                           "token-burn", "governance"])
    assert st["counts"] == {"completed": 1, "started": 1, "blocked": 1, "note": 1}
    assert st["blocked"] == ["cloud-finops/duty"]
    assert st["exceptions"][0]["desk"] == "cloud-finops"
    assert st["stale_desks"] == ["governance"]
    assert st["meter_rows"] == 1
    assert st["tokens_in_total"] == 100 and st["tokens_out_total"] == 25
    # latest per desk wins: coding-studio's latest is the started row
    assert st["latest"]["coding-studio"]["task"] == "bus-build"
    txt = render_text(st)
    assert "BOARD STATE" in txt and "cloud-finops/duty" in txt


def test_meter_rows_must_carry_stated_tokens():
    try:
        build_event("token-burn", "leg-f", "note", purpose="meter")
    except EventError:
        pass
    else:
        raise AssertionError("meter row without tokens must be refused")
    e = build_event("token-burn", "leg-f", "note", purpose="meter",
                    tokens_in=0, tokens_out=0, ts=NOW)
    assert e["tokens_in"] == 0 and e["data_class"] == "metadata_only"
    assert e["run_id"] is None  # attribution null is a stated fact


def test_v11_fields_and_refusals():
    e = build_event("cloud-finops", "duty", "completed", ts=NOW,
                    lane_class="deterministic", cost_basis="billed",
                    cost_amount=0.04, cost_currency="USD",
                    cost_source="duty-roster", bank_ref="duty-20261122-004")
    assert e["lane_class"] == "deterministic" and e["cost_amount"] == 0.04
    for bad in (
        lambda: build_event("cloud-finops", "duty", "completed",
                            cost_basis="guessed"),
        lambda: build_event("cloud-finops", "duty", "completed",
                            nickname="x"),
        lambda: build_event("cloud-finops", "duty", "completed",
                            data_class="payload"),
    ):
        try:
            bad()
        except EventError:
            continue
        raise AssertionError("expected EventError")


def test_export_watermark_delta(tmp_path, monkeypatch):
    import coordination_bus.export as ex
    rows = [{"event_id": "e1", "ingest_ts": "2026-11-23T07:00:00Z",
             "ts": "2026-11-23T07:00:00Z", "tokens_in": None,
             "tokens_out": None, "latency_ms": None,
             "pick_match": None, "cost_amount": None},
            {"event_id": "e2", "ingest_ts": "2026-11-23T07:05:00Z",
             "ts": "2026-11-23T07:05:00Z", "tokens_in": None,
             "tokens_out": None, "latency_ms": None,
             "pick_match": None, "cost_amount": None}]
    monkeypatch.setattr(ex, "_query", lambda t, s: rows)
    out = str(tmp_path / "m.jsonl")
    r1 = ex.export(out, token="x", emit=False)
    assert r1["rows"] == 2 and r1["watermark"] == "2026-11-23T07:05:00Z"
    monkeypatch.setattr(ex, "_query", lambda t, s: [])
    r2 = ex.export(out, token="x", emit=False)
    assert r2["rows"] == 0 and r2["total_exported"] == 2
    lines = open(out).read().strip().split("\n")
    assert json.loads(lines[0])["type"] == "header"
    assert json.loads(lines[0])["rows"] == 2


def test_cost_class_derivation():
    from coordination_bus.schema import derive_cost_class
    assert derive_cost_class(None) is None
    assert derive_cost_class("seat_job") == "seat"
    assert derive_cost_class("batch_api:openai") == "batch"
    assert derive_cost_class("realtime_api:mistral") == "api"
    assert derive_cost_class("local") == "local"
    assert derive_cost_class("deterministic") == "deterministic"
    assert derive_cost_class("router_shadow:api:mistral") == "api"
    assert derive_cost_class("router_replay:local") == "local"
    assert derive_cost_class("router_regression:api:mistral") == "api"
    try:
        derive_cost_class("carrier_pigeon")
    except EventError:
        pass
    else:
        raise AssertionError("unmapped lane_class must raise")


def test_ab_arm_and_latency():
    e = build_event("coding-studio", "dispatch", "note", ts=NOW,
                    ab_arm="A", latency_ms=1234)
    assert e["ab_arm"] == "A" and e["latency_ms"] == 1234
    for bad in (
        lambda: build_event("coding-studio", "t", "note", ab_arm="C"),
        lambda: build_event("coding-studio", "t", "note", latency_ms=-1),
    ):
        try:
            bad()
        except EventError:
            continue
        raise AssertionError("expected EventError")


def test_pick_match_and_router_purposes():
    e = build_event("coding-studio", "router-shadow", "note", ts=NOW,
                    purpose="router_shadow", pick_match=False)
    assert e["pick_match"] is False
    e2 = build_event("coding-studio", "router-shadow", "note", ts=NOW,
                     purpose="router_live")
    assert e2["pick_match"] is None  # not a comparison row
    try:
        build_event("coding-studio", "t", "note", pick_match="yes")
    except EventError:
        pass
    else:
        raise AssertionError("expected EventError")


def test_three_axis_defaults_and_refusals():
    e = build_event("coding-studio", "t", "note", ts=NOW)
    assert e["event_function"] == "record" and e["origin"] == "desk"
    e2 = build_event("coding-studio", "t", "note", ts=NOW,
                     event_function="escalate", origin="program")
    assert e2["event_function"] == "escalate" and e2["origin"] == "program"
    for bad in (
        lambda: build_event("coding-studio", "t", "note",
                            event_function="shout"),
        lambda: build_event("coding-studio", "t", "note", origin="agent"),
    ):
        try:
            bad()
        except EventError:
            continue
        raise AssertionError("expected EventError")


def test_union_time_fields_and_quality_category():
    e = build_event("coding-studio", "bus-build", "completed", ts=NOW,
                    scheduled_for=NOW - timedelta(minutes=10),
                    finished_at=NOW, quality_category=None)
    assert e["scheduled_for"] is not None and e["finished_at"] is not None
    assert e["quality_category"] is None  # null until Leg D values land


def test_ingest_stamp_separates_from_event_time():
    from coordination_bus.bus import stamp_ingest
    e = build_event("coding-studio", "t", "note", ts=NOW)
    assert "ingest_ts" not in e  # build does not stamp
    stamp_ingest(e, when=NOW + timedelta(hours=2))
    assert e["ingest_ts"] != e["ts"]  # spooled replay: times separate


def test_empty_log_renders():
    st = aggregate([], NOW, known_desks=["governance"])
    assert st["events"] == 0 and st["stale_desks"] == ["governance"]
    assert "0 events" in render_text(st)
