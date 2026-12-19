"""The Witness Spine, step 2 — trace emission to Langfuse.

His order (2026-11-24, via CoS): Langfuse, self-hosted on
your-token-broker, is the tracing platform (the consensus stack's
default; Phoenix is the recorded alternative if Langfuse
hits a named wall). The dispatch path instruments FIRST:
the helper's calls emit traces at the moment of work
(Claims rule 2 — the trace is born with the work, not
reconstructed after it).

Transport: OTLP/HTTP JSON to Langfuse's OTel endpoint
(/api/public/otel/v1/traces), stdlib only, Basic auth from
LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY. INERT BY
DEFAULT: with LANGFUSE_HOST unset, every call here is a
no-op returning False — the dispatch path behaves exactly
as before until the platform is installed and the env is
set on the acting host. A trace failure never breaks a
dispatch (best-effort, swallowed, counted locally).
"""
from __future__ import annotations

import base64
import json
import os
import secrets
import time
import urllib.request

_failed = 0  # trace posts attempted and lost this process


def enabled() -> bool:
    return bool(os.environ.get("LANGFUSE_HOST"))


def _hex(nbytes: int) -> str:
    return secrets.token_hex(nbytes)


def span(name: str, attributes: dict, started_ns: int,
         ended_ns: int, trace_id: str | None = None,
         parent_id: str | None = None) -> bool:
    """Emit one finished span. Returns True when posted."""
    global _failed
    if not enabled():
        return False
    host = os.environ["LANGFUSE_HOST"].rstrip("/")
    pk = os.environ.get("LANGFUSE_PUBLIC_KEY", "")
    sk = os.environ.get("LANGFUSE_SECRET_KEY", "")
    attrs = [{"key": k, "value": {"stringValue": str(v)}}
             for k, v in attributes.items()]
    body = {"resourceSpans": [{
        "resource": {"attributes": [
            {"key": "service.name",
             "value": {"stringValue": "coordination-bus"}}]},
        "scopeSpans": [{
            "scope": {"name": "coordination_bus.traces"},
            "spans": [{
                "traceId": trace_id or _hex(16),
                "spanId": _hex(8),
                **({"parentSpanId": parent_id}
                   if parent_id else {}),
                "name": name,
                "kind": 1,
                "startTimeUnixNano": str(started_ns),
                "endTimeUnixNano": str(ended_ns),
                "attributes": attrs,
            }],
        }],
    }]}
    try:
        req = urllib.request.Request(
            f"{host}/api/public/otel/v1/traces",
            data=json.dumps(body).encode(),
            headers={
                "Content-Type": "application/json",
                "Authorization": "Basic " + base64.b64encode(
                    f"{pk}:{sk}".encode()).decode(),
            })
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler(
                {"http": "", "https": ""}))
        with opener.open(req, timeout=5) as resp:
            resp.read()
        return True
    except Exception:
        _failed += 1
        return False


class traced:
    """Context manager: time a block, emit its span on exit.
    Usage: with traced('dispatch.decide', {'desk': d}): ..."""

    def __init__(self, name: str, attributes: dict):
        self.name = name
        self.attributes = attributes
        self.trace_id = _hex(16)

    def __enter__(self):
        self.started = time.time_ns()
        return self

    def __exit__(self, *exc):
        span(self.name, self.attributes, self.started,
             time.time_ns(), trace_id=self.trace_id)
        return False
