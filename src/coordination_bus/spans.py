"""Dispatch spans — the tracing interface (shortlist item 12).

The pattern (OpenAI Agents' tracing, teardown C §3): every
routed call emits ONE typed span record — trace/span ids,
the route taken, the arm, the basis for the pick, and the
cost with its basis named — in a plain-dict shape any
exporter can consume. The bus's dispatch emits rows in its
own event shape today; spans are the portable form of the
same record, for exporters that are not the bus.

An exporter is any callable taking a span dict. Two ship
here: in-memory (tests, embedding) and JSONL (a file any
downstream reader can tail). Spans validate at build:
a span without a route, a basis, or a cost basis refuses —
an untyped routing record is the failure this exists to
end.
"""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

SPAN_FIELDS = ("trace_id", "span_id", "parent_id", "route", "arm",
               "basis", "cost_usd", "cost_basis", "status", "started", "ended")


class SpanError(ValueError):
    pass


def new_trace_id() -> str:
    return uuid.uuid4().hex[:16]


def build_span(*, trace_id: str, route: str, basis: str,
               cost_usd: float, cost_basis: str, arm: str | None = None,
               parent_id: str | None = None, status: str = "ok",
               started: float | None = None, ended: float | None = None) -> dict:
    if not route or not basis or not cost_basis:
        raise SpanError("a span names its route, its basis, and its cost basis — all three")
    if cost_usd < 0:
        raise SpanError(f"cost_usd must be >= 0, got {cost_usd}")
    now = time.time()
    return {
        "trace_id": trace_id,
        "span_id": uuid.uuid4().hex[:12],
        "parent_id": parent_id,
        "route": route,
        "arm": arm,
        "basis": basis,
        "cost_usd": cost_usd,
        "cost_basis": cost_basis,
        "status": status,
        "started": started if started is not None else now,
        "ended": ended if ended is not None else now,
    }


class MemoryExporter:
    def __init__(self):
        self.spans: list[dict] = []

    def __call__(self, span: dict) -> None:
        self.spans.append(span)


class JsonlExporter:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def __call__(self, span: dict) -> None:
        with open(self.path, "a") as fh:
            fh.write(json.dumps(span, sort_keys=True) + "\n")


def emit_span(exporter, **kwargs) -> dict:
    span = build_span(**kwargs)
    exporter(span)
    return span
