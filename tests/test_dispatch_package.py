"""Proofs for the dispatch package (shortlist item 12)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from coordination_bus.spans import MemoryExporter, SpanError, build_span, emit_span
from coordination_bus.declarations import DeclarationError, Declarations


def test_span_validation_and_export():
    ex = MemoryExporter()
    span = emit_span(ex, trace_id="t1", route="brain", basis="config share",
                     cost_usd=0.01, cost_basis="metered")
    assert ex.spans == [span] and span["route"] == "brain"
    with pytest.raises(SpanError):
        build_span(trace_id="t1", route="", basis="b", cost_usd=0, cost_basis="metered")
    with pytest.raises(SpanError):
        build_span(trace_id="t1", route="r", basis="b", cost_usd=-1, cost_basis="metered")


TARGETS = [
    {"name": "opus", "capabilities": ["judgment"], "cost_class": "high", "fallback": ["sonnet"]},
    {"name": "sonnet", "capabilities": ["judgment", "drafting"], "cost_class": "mid", "fallback": ["haiku"]},
    {"name": "haiku", "capabilities": ["drafting"], "cost_class": "low", "fallback": []},
]


def test_declarations_resolve_fallbacks_in_order():
    d = Declarations(TARGETS)
    assert d.resolve("opus", set()) == "opus"
    assert d.resolve("opus", {"opus"}) == "sonnet"
    assert d.resolve("opus", {"opus", "sonnet"}) == "haiku"
    assert d.resolve("opus", {"opus", "sonnet", "haiku"}) is None
    assert d.capable("drafting") == ["sonnet", "haiku"]


def test_declaration_set_refusals():
    with pytest.raises(DeclarationError):
        Declarations([{"name": "a", "fallback": ["ghost"]}])
    with pytest.raises(DeclarationError):
        Declarations([{"name": "a", "fallback": ["b"]}, {"name": "b", "fallback": ["a"]}])
    with pytest.raises(DeclarationError):
        Declarations([{"name": "a"}, {"name": "a"}])
