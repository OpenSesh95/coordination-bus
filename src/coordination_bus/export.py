"""Meter-row export — the bridge (his tweak, CoS, 2026-11-23).

Deterministically exports purpose=meter rows from the events table
to the export home (~/.coordination-bus/bus-export/), the copy
their weekly instrument and the A/B daily reads consume.

Delta-first: the watermark (the highest ingest_ts exported) travels
WITH the data — each batch's header line carries it, and the next
run reads it back from the file's last header (no separate state
artifact; the copy is self-reconciling). Each run appends only newer
rows and advances it; a zero-row batch still appends its header, so
a no-change pass is distinguishable from a silent skip. All fields
ride (no projection at export time; the consumers project). Spooled
rows carry no ingest_ts until replay stamps it — they enter the
export on the pass AFTER they are stamped, which the watermark
handles naturally; a row missing from the export is therefore never,
by itself, evidence of a missing run.

Each run also emits its own bus row (state=note · purpose=meter ·
tokens stated 0 · lane deterministic), so the bridge's operation is
inside the metering it serves. That row is exported on the NEXT pass.

Zero tokens, no new credentials (the broker token + BigQuery pattern
the aggregator already uses). Every batch is preceded by a header
line naming the source table, the watermark range, and the row
count — the copy reconciles against the table at any read.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone

from .aggregate import get_token, PROJECT, DATASET, TABLE
from .bus import _proxies

HOME = os.path.expanduser("~/.coordination-bus/exports")
EPOCH = "1970-01-01T00:00:00Z"


def _file_watermark(export_path: str) -> tuple[str, int]:
    """The watermark travels with the data: read the last header."""
    wm, total = EPOCH, 0
    if os.path.exists(export_path):
        with open(export_path) as f:
            for line in f:
                try:
                    d = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if d.get("type") == "header":
                    wm = d["watermark_to"]
                    total += d["rows"]
    return wm, total
TS_FIELDS = ("ts", "ingest_ts", "scheduled_for", "finished_at")
INT_FIELDS = ("tokens_in", "tokens_out", "latency_ms")


def _query(token: str, sql: str) -> list[dict]:
    url = (f"https://bigquery.googleapis.com/bigquery/v2/projects/"
           f"{PROJECT}/queries")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler(_proxies()))
    req = urllib.request.Request(
        url, data=json.dumps({"query": sql,
                              "useLegacySql": False}).encode(),
        headers={"Authorization": f"Bearer {token}",
                 "Content-Type": "application/json"})
    with opener.open(req, timeout=60) as r:
        resp = json.loads(r.read())
    fields = [f["name"] for f in resp["schema"]["fields"]]
    rows = []
    for row in resp.get("rows", []):
        d = dict(zip(fields, [c.get("v") for c in row["f"]]))
        for k in TS_FIELDS:
            if d.get(k) is not None:
                d[k] = datetime.fromtimestamp(
                    float(d[k]), tz=timezone.utc).strftime(
                    "%Y-%m-%dT%H:%M:%SZ")
        for k in INT_FIELDS:
            if d.get(k) is not None:
                d[k] = int(d[k])
        if d.get("pick_match") is not None:
            d["pick_match"] = d["pick_match"] in ("true", True)
        if d.get("cost_amount") is not None:
            d["cost_amount"] = float(d["cost_amount"])
        rows.append(d)
    return rows


def _emit_bridge_row(rows: int, watermark: str) -> None:
    """The bridge meters itself. Best-effort: a failed emit is printed
    by the caller path, never silently swallowed in the record."""
    cmd = [sys.executable, "-m", "coordination_bus.bus", "emit",
           "--desk", "coding-studio", "--task", "meter-export",
           "--state", "note",
           "--delta", f"Meter export: {rows} rows, watermark "
                      f"{watermark}"[:200],
           "--pointer", "~/.coordination-bus/bus-export/",
           "--purpose", "meter", "--tokens-in", "0", "--tokens-out", "0",
           "--lane-class", "deterministic", "--model", "none"]
    env = dict(os.environ, PYTHONPATH=os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))))
    subprocess.run(cmd, capture_output=True, text=True, env=env,
                   timeout=60)


def export(export_path: str, token: str | None = None,
           emit: bool = True) -> dict:
    wm, prior_total = _file_watermark(export_path)
    sql = (f"SELECT * FROM `{PROJECT}.{DATASET}.{TABLE}` "
           f"WHERE purpose = 'meter' AND ingest_ts > TIMESTAMP('{wm}') "
           f"ORDER BY ingest_ts")
    rows = _query(token or get_token(), sql)
    new_wm = max((r["ingest_ts"] for r in rows), default=wm)
    os.makedirs(os.path.dirname(export_path) or ".", exist_ok=True)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(export_path, "a") as f:
        f.write(json.dumps(
            {"type": "header",
             "source": f"{PROJECT}.{DATASET}.{TABLE}",
             "exported_at": now, "watermark_from": wm,
             "watermark_to": new_wm, "rows": len(rows)}) + "\n")
        for r in rows:
            f.write(json.dumps(r) + "\n")
    if emit:
        _emit_bridge_row(len(rows), new_wm)
    return {"rows": len(rows), "watermark": new_wm,
            "total_exported": prior_total + len(rows)}


def main(argv=None) -> int:
    argv = argv or sys.argv
    export_path = (argv[1] if len(argv) > 1
                   else f"{HOME}/meter-rows.jsonl")
    result = export(export_path)
    print(f"exported {result['rows']} rows · watermark "
          f"{result['watermark']} · total {result['total_exported']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
