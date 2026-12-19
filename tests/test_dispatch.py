"""Offline tests for the dispatch helper + signal wrappers.

The brain pick and the row insert are stubbed — these tests prove
the gate, the draw, and the row shapes, never the network.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from coordination_bus import dispatch as d


ROWS = []


def fake_emit_row(row):
    ROWS.append(row)
    return 0


def stub_brain(task):
    return ("batch_api:google-gemini", "mistral-large-2512", 100, 12)


_REAL_LOAD_CONFIG = d.load_config


def setup_function():
    ROWS.clear()
    d._emit_row = fake_emit_row  # noqa: SLF001 - test stub
    # RC3-1: pin the dispatch config so the suite never
    # inherits the ambient config of whatever machine runs it.
    d.load_config = lambda: {"brain_share_pct": 25}  # noqa: SLF001


def teardown_function():
    d.load_config = _REAL_LOAD_CONFIG  # noqa: SLF001


def test_gate_refuses_never_brain():
    r = d.route_and_log("desk-x", "t1", {"authority_class": "money_out"},
                        "seat_job")
    assert r["arm"] is None and r["routed_by"] == "gate"
    assert ROWS == []


def test_gate_refuses_custody_flag_over_label():
    r = d.route_and_log("desk-x", "t2",
                        {"category": "research", "custody_sensitive": True},
                        "seat_job")
    assert r["arm"] is None and "custody" in r["reason"]
    assert ROWS == []


def test_draw_is_deterministic():
    arms = {d.draw_arm(f"task-{i}", 25) for i in range(50)}
    assert arms <= {"A", "B"}
    assert d.draw_arm("same-id", 25) == d.draw_arm("same-id", 25)
    assert d.draw_arm("same-id", 0) == "B"
    assert d.draw_arm("same-id", 100) == "A"


def test_b_arm_emits_control_row():
    # find an id that draws B at share 25
    tid = next(f"b-{i}" for i in range(200)
               if d.draw_arm(f"b-{i}", 25) == "B")
    r = d.route_and_log("desk-x", tid, {"category": "summarize"},
                        "seat_job")
    assert r["arm"] == "B" and r["routed_by"] == "seat-default"
    assert len(ROWS) == 1
    row = ROWS[0]
    assert row["purpose"] == "router_live" and row["ab_arm"] == "B"
    assert row["pick_match"] is None


def test_a_arm_emits_brain_row_with_pick_match():
    tid = next(f"a-{i}" for i in range(200)
               if d.draw_arm(f"a-{i}", 25) == "A")
    r = d.route_and_log("desk-x", tid, {"category": "research-synthesis"},
                        "batch_api:google-gemini", brain_pick=stub_brain)
    assert r["arm"] == "A" and r["pick_match"] is True
    row = ROWS[0]
    assert row["ab_arm"] == "A" and row["pick_match"] is True
    assert row["tokens_in"] == 100 and row["latency_ms"] is not None


def test_b_row_carries_payload_at_emission():
    # Summer Opening field-discipline fix (2026-11-28): the B
    # branch used to DROP the tokens the caller supplied and
    # emit outcome/cost as null. The row now carries outcome +
    # stated tokens + cost priced at the executed lane's rate.
    decision = {"arm": "B", "seat_lane": "claude"}
    rc = d.emit_route("desk-x", "b-payload", decision,
                      executed_lane="claude", tokens=(1000, 500))
    assert rc == 0 and len(ROWS) == 1
    row = ROWS[0]
    assert row["ab_arm"] == "B" and row["pick_match"] is None
    assert row["outcome"] == "completed"
    assert row["tokens_in"] == 1000 and row["tokens_out"] == 500
    assert row["cost_amount"] == round(1000 / 1e6 * 4.0
                                        + 500 / 1e6 * 20.0, 6)
    assert row["cost_currency"] == "USD"
    assert row["cost_basis"] == "list" and row["cost_source"]


def test_b_row_without_tokens_carries_outcome_cost_absent():
    # No stated tokens -> no fabricated cost: the quartet is
    # absent together (never a $0), outcome still carried.
    decision = {"arm": "B", "seat_lane": "claude"}
    d.emit_route("desk-x", "b-bare", decision,
                 executed_lane="claude", outcome="completed")
    row = ROWS[0]
    assert row["outcome"] == "completed"
    assert row["tokens_in"] is None and row["cost_amount"] is None


def test_b_row_unrated_lane_gets_no_cost_quartet():
    # A lane with no verified rate (gemini) prices nothing.
    decision = {"arm": "B", "seat_lane": "batch_api:google-gemini"}
    d.emit_route("desk-x", "b-unrated", decision,
                 tokens=(1000, 500))
    row = ROWS[0]
    assert row["tokens_in"] == 1000 and row["cost_amount"] is None


def test_a_row_carries_outcome_and_brain_cost():
    decision = {"arm": "A", "seat_lane": "claude",
                "brain_lane": "grok", "brain_tokens": (965, 46),
                "model": "mistral-large-2512", "latency_ms": 2072}
    d.emit_route("desk-x", "a-payload", decision,
                 executed_lane="claude")
    row = ROWS[0]
    assert row["outcome"] == "completed"
    assert row["cost_amount"] == round(965 / 1e6 * 2.0
                                        + 46 / 1e6 * 6.0, 6)


def test_shadow_mode_scoped_class_emits_shadow_row():
    # Q58 (2026-11-28): in shadow mode an in-scope class gets
    # a logged pick under purpose router_shadow — no arm is
    # drawn, the seat executes, the row never counts toward
    # the router_live checkpoint.
    d.load_config = lambda: {"brain_share_pct": 25,
                             "mode": "shadow"}
    r = d.route_and_log("desk-x", "s-1", {"category": "extraction"},
                        "seat_job", brain_pick=stub_brain)
    assert r["routed_by"] == "shadow" and r["arm"] is None
    assert len(ROWS) == 1
    row = ROWS[0]
    assert row["purpose"] == "router_shadow"
    assert row["ab_arm"] is None and row["lane_class"] == "seat_job"
    assert row["pick_match"] is False  # brain picked gemini lane
    assert row["tokens_in"] == 100 and row["tokens_out"] == 12
    assert row["cost_amount"] == round(100 / 1e6 * 2.0
                                        + 12 / 1e6 * 6.0, 6)


def test_shadow_mode_unscoped_class_is_seat_only():
    d.load_config = lambda: {"brain_share_pct": 25,
                             "mode": "shadow"}
    r = d.route_and_log("desk-x", "s-2",
                        {"category": "research-synthesis"},
                        "seat_job", brain_pick=stub_brain)
    assert r["routed_by"] == "seat-only" and ROWS == []


def test_shadow_mode_brain_failure_records_attempt():
    def dead_brain(task):
        raise RuntimeError("lane down")
    d.load_config = lambda: {"brain_share_pct": 25,
                             "mode": "shadow"}
    r = d.route_and_log("desk-x", "s-3", {"category": "classification"},
                        "seat_job", brain_pick=dead_brain)
    assert r["routed_by"] == "shadow" and len(ROWS) == 1
    row = ROWS[0]
    assert row["purpose"] == "router_shadow"
    assert row["pick_match"] is None
    assert row["outcome"] == "brain-unavailable"


def test_shadow_mode_gate_still_refuses():
    d.load_config = lambda: {"brain_share_pct": 25,
                             "mode": "shadow"}
    r = d.route_and_log("desk-x", "s-4", {"authority_class": "money_out"},
                        "seat_job", brain_pick=stub_brain)
    assert r["routed_by"] == "gate" and ROWS == []


def test_brain_failure_emits_fallback_row():
    # I&A's round-2 definition (superseding round 1's no-row
    # shape): the fallback is EMITTED — a row with ab_arm null,
    # pick_match null, outcome brain-unavailable. It records the
    # fallback and is never counted as a pick.
    def dead_brain(task):
        raise RuntimeError("lane down")
    tid = next(f"a-{i}" for i in range(200)
               if d.draw_arm(f"a-{i}", 25) == "A")
    r = d.route_and_log("desk-x", tid, {"category": "research-synthesis"},
                        "seat_job", brain_pick=dead_brain)
    assert r["arm"] is None and r["routed_by"] == "brain-unavailable"
    assert r["fallback_row"] is True and len(ROWS) == 1
    row = ROWS[0]
    assert row["ab_arm"] is None and row["pick_match"] is None
    assert row["outcome"] == "brain-unavailable"
