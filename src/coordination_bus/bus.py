"""Coordination Bus emitter — append one event to the BigQuery log.

Zero tokens to use: a deterministic CLI. Transport is the estate's proven
pattern — the access token comes from the your-token-broker broker (private lane),
the BigQuery call rides the plain egress lane. If the transport fails, the
event is written to a local spool file and the exit code says so: an event
is never silently lost.

Usage:
  bus emit --desk coding-studio --task mitya-sweep --state completed \
      --delta "27 of 28 reviewed" --pointer ./runs/ \
      --purpose ops [--tokens-in N --tokens-out N]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request

from .schema import build_event, EventError, ScreenError

PROJECT = os.environ.get("BUS_PROJECT", "your-gcp-project")
DATASET = os.environ.get("BUS_DATASET", "coordination_bus")
TABLE = os.environ.get("BUS_TABLE", "events")
SPOOL = os.environ.get(
    "BUS_SPOOL",
    os.path.expanduser("~/.coordination-bus/spool.jsonl"))


def _proxies() -> dict:
    """Token fetch rides the private lane (your proxy port); API calls the
    plain egress lane (the HTTPS_PROXY as given). Proven 2026-11-21/22."""
    base = os.environ.get("HTTPS_PROXY", "")
    if not base:
        return {}
    private network = base.rsplit(":", 1)[0] + ":3128" if ":" in base else base
    return {"http": private network, "https": base}


def get_token() -> str:
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler(_proxies()))
    req = urllib.request.Request("http://localhost:8791/token")
    with opener.open(req, timeout=20) as r:
        return json.loads(r.read())["access_token"]


def insert_events_raw(token: str, rows: list[dict]) -> None:
    """Batch insert over the same insertAll transport the single
    emitter uses (one request, many rows, insertId dedupe per
    row). Rows must already carry ingest_ts (see stamp_ingest) —
    this is the bulk path for suite bursts and replay loads; the
    per-row CLI remains the desk-facing shape."""
    rows = [r if r.get("ingest_ts") else stamp_ingest(r)
            for r in rows]
    url = (f"https://bigquery.googleapis.com/bigquery/v2/projects/{PROJECT}"
           f"/datasets/{DATASET}/tables/{TABLE}/insertAll")
    body = {"kind": "bigquery#tableDataInsertAllRequest",
            "skipInvalidRows": False, "ignoreUnknownValues": False,
            "rows": [{"insertId": r["event_id"], "json": r}
                     for r in rows]}
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler(_proxies()))
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {token}",
                 "Content-Type": "application/json"})
    with opener.open(req, timeout=120) as resp:
        payload = json.loads(resp.read())
    errors = payload.get("insertErrors") or []
    if errors:
        raise RuntimeError(f"insertAll errors: {errors[:2]}")


def insert_event(token: str, row: dict) -> None:
    url = (f"https://bigquery.googleapis.com/bigquery/v2/projects/{PROJECT}"
           f"/datasets/{DATASET}/tables/{TABLE}/insertAll")
    body = {"kind": "bigquery#tableDataInsertAllRequest",
            "skipInvalidRows": False, "ignoreUnknownValues": False,
            "rows": [{"insertId": row["event_id"], "json": row}]}
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler(_proxies()))
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {token}",
                 "Content-Type": "application/json"})
    with opener.open(req, timeout=30) as r:
        resp = json.loads(r.read())
    if resp.get("insertErrors"):
        raise RuntimeError(f"insertErrors: {resp['insertErrors']}")


def stamp_ingest(row: dict, when=None) -> dict:
    """Stamp ingest_ts at the insert call. A spooled row carries none
    until it is actually ingested — event time and ingest time are
    different facts, and the spool path is where they separate."""
    from datetime import datetime, timezone
    w = when or datetime.now(timezone.utc)
    row["ingest_ts"] = w.strftime("%Y-%m-%dT%H:%M:%SZ")
    return row


def flush_spool(token: str | None = None) -> int:
    """Replay the spool: insert every waiting row (stamping
    ingest_ts at replay, per the export rule) and keep only the
    rows that still fail. RC2-7 (round 2): the spool had NO
    drain — rows written on transport failure waited forever,
    which breaks the second half of the never-lost contract.
    Returns the number of rows flushed."""
    if not os.path.exists(SPOOL):
        return 0
    with open(SPOOL) as f:
        lines = [ln for ln in f if ln.strip()]
    if not lines:
        return 0
    token = token or get_token()
    kept, flushed = [], 0
    for ln in lines:
        row = json.loads(ln)
        try:
            insert_event(token, stamp_ingest(row))
            flushed += 1
        except Exception:
            kept.append(ln)
    with open(SPOOL, "w") as f:
        f.writelines(kept)
    return flushed


def spool(row: dict) -> str:
    os.makedirs(os.path.dirname(SPOOL), exist_ok=True)
    with open(SPOOL, "a") as f:
        f.write(json.dumps(row) + "\n")
    return SPOOL


def emit(argv=None) -> int:
    p = argparse.ArgumentParser(prog="bus")
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("emit")
    e.add_argument("--desk", required=True)
    e.add_argument("--task", required=True)
    e.add_argument("--state", required=True)
    e.add_argument("--delta", default="")
    e.add_argument("--pointer", default="")
    e.add_argument("--tokens-in", type=int, default=None)
    e.add_argument("--tokens-out", type=int, default=None)
    e.add_argument("--purpose", default="ops")
    e.add_argument("--data-class", default="metadata_only")
    e.add_argument("--run-id")
    e.add_argument("--job-id")
    e.add_argument("--worker-agent-id")
    e.add_argument("--lane-class")
    e.add_argument("--model")
    e.add_argument("--pick-match", choices=["true", "false"], default=None)
    e.add_argument("--ab-arm", choices=["A", "B"], default=None)
    e.add_argument("--latency-ms", type=int, default=None)
    e.add_argument("--cost-amount", type=float, default=None)
    e.add_argument("--cost-currency")
    e.add_argument("--cost-basis")
    e.add_argument("--cost-source")
    a = p.parse_args(argv)
    optional = {k: v for k, v in (
        ("run_id", a.run_id), ("job_id", a.job_id),
        ("worker_agent_id", a.worker_agent_id),
        ("lane_class", a.lane_class), ("model", a.model),
        ("cost_currency", a.cost_currency), ("cost_basis", a.cost_basis),
        ("cost_source", a.cost_source)) if v is not None}
    try:
        if a.ab_arm is not None:
            optional["ab_arm"] = a.ab_arm
        row = build_event(a.desk, a.task, a.state, a.delta, a.pointer,
                          a.tokens_in, a.tokens_out, a.purpose,
                          data_class=a.data_class, cost_amount=a.cost_amount,
                          pick_match=(None if a.pick_match is None
                                      else a.pick_match == "true"),
                          latency_ms=a.latency_ms,
                          **optional)
    except ScreenError as ex:
        # RC-1: a screen refusal emits a content-free counter row
        # (desk · field · class — no value, no hash), then refuses.
        # The counter row is built from enums only and inserted
        # directly; it never passes the screen with user content.
        print(f"REFUSED: {ex}", file=sys.stderr)
        try:
            counter = build_event(
                a.desk, "bus-screen-refusal", "note",
                delta=f"screen refusal field={ex.field} "
                      f"class={ex.pattern_class}",
                purpose="ops")
            insert_event(get_token(), stamp_ingest(counter))
        except Exception:
            pass  # the refusal stands even if the counter fails
        return 2
    except EventError as ex:
        print(f"REFUSED: {ex}", file=sys.stderr)
        return 2
    try:
        insert_event(get_token(), stamp_ingest(row))
    except Exception as ex:  # transport failure: spool, never lose it
        where = spool(row)
        print(f"SPOOLED to {where} (transport: {ex})", file=sys.stderr)
        return 3
    try:
        flush_spool()  # normal traffic drains the spool (RC2-7)
    except Exception:
        pass
    print(row["event_id"])
    return 0


if __name__ == "__main__":
    sys.exit(emit())
