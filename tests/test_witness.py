"""The claim-vs-trace gate: verdict logic against stubbed
resolvers (offline; the live proof rides the staging run)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__),
                                "..", "src"))
from coordination_bus import witness  # noqa: E402


def _claim(pointer, state="completed"):
    return {"event_id": "ev-1", "desk": "some-desk",
            "task": "claim-x", "state": state, "delta": "done",
            "pointer": pointer}


def test_no_trace_pointer():
    v = witness.check_claim("t", _claim(""))
    assert v["verdict"] == "NO-TRACE"


def test_bus_match():
    r = {"bus": lambda t, e: {"state": "completed",
                              "desk": "d", "task": "x"}}
    v = witness.check_claim("t", _claim("bus:ev-9"), r)
    assert v["verdict"] == "MATCH"


def test_bus_missing():
    r = {"bus": lambda t, e: None}
    v = witness.check_claim("t", _claim("bus:ev-9"), r)
    assert v["verdict"] == "NO-TRACE"


def test_bus_contradicted():
    r = {"bus": lambda t, e: {"state": "failed",
                              "desk": "d", "task": "x"}}
    v = witness.check_claim("t", _claim("bus:ev-9"), r)
    assert v["verdict"] == "CONTRADICTED"


def test_receipt_and_git_and_provider():
    r = {"receipt": lambda ref: True,
         "git": lambda ref: False}
    assert witness.check_claim(
        "t", _claim("receipt:~/x.pdf"), r)["verdict"] == "MATCH"
    assert witness.check_claim(
        "t", _claim("git:o/r@abc"), r)["verdict"] == "NO-TRACE"
    v = witness.check_claim("t", _claim("provider:q:x"), r)
    assert v["verdict"] == "NO-TRACE"
    assert "no checker" in v["detail"]


def test_traces_inert_without_host(monkeypatch):
    from coordination_bus import traces
    monkeypatch.delenv("LANGFUSE_HOST", raising=False)
    assert traces.enabled() is False
    assert traces.span("x", {}, 0, 1) is False
    with traces.traced("dispatch.decide", {"desk": "d"}):
        pass  # must not raise


def test_stale_verdict():
    old = "2026-11-20T00:00:00Z"
    claim = _claim("bus:ev-9")
    claim["ts"] = "2026-11-24T00:00:00Z"
    r = {"bus": lambda t, e: {"state": "completed",
                              "desk": "d", "task": "x",
                              "ts": old}}
    v = witness.check_claim("t", claim, r)
    assert v["verdict"] == "STALE"


def test_provider_registry():
    r = {"provider": lambda n, ref: {"verdict": "MATCH",
                                     "detail": "stubbed"}}
    v = witness.check_claim(
        "t", _claim("provider:cloudflare:zone:x.com"), r)
    assert v["verdict"] == "MATCH"
    v2 = witness.resolve_provider("notebooklm", "count:3")
    assert v2["verdict"] == "NO-TRACE"
    assert "browser-shaped" in v2["detail"]
    v3 = witness.resolve_provider("unknown-svc", "x")
    assert v3["verdict"] == "NO-TRACE"
