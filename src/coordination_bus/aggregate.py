"""Coordination Bus aggregator — board state from the event log.

Reads the events table, computes the board state (per-desk latest ·
counts · exceptions · staleness · blocked list), and writes it as JSON +
a plain-text rendering. Zero tokens. The aggregation math is a pure
function over rows so it is testable without BigQuery; the query is a
thin shell around it.

Placement: anywhere the token pattern works. On the always-on worker it
runs on a schedule; the same script runs from a desk for an on-demand
read. Output shape is identical either way — placement is not semantics.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
from datetime import datetime, timezone, timedelta

from .bus import get_token, PROJECT, DATASET, TABLE, _proxies

# Desks expected to report; a desk with no event inside the staleness
# window is listed stale rather than silently absent.
KNOWN_DESKS = [
    "chief-of-staff", "project-manager", "coding-studio", "cloud-finops",
    "token-burn", "gate-desk", "governance", "executive-assistant",
    "hugging-face-desk", "identity-access", "automation-reliability",
    "job-pipeline", "shipping-dock", "treasury", "notion-workspace",
]
STALE_HOURS = 12


def aggregate(rows: list[dict], now: datetime,
              known_desks=KNOWN_DESKS, stale_hours: int = STALE_HOURS) -> dict:
    """Pure board-state computation over event rows (dicts with the
    schema fields; ts as an ISO string)."""
    def parse(ts: str) -> datetime:
        return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc)

    # RC2-6 (round 2): insertId dedupe is a short-window guard,
    # not an identity guarantee — the same event reinserted
    # minutes later lands twice. The board dedupes by event_id
    # at read, keeping the first occurrence, so a duplicated
    # insert never double-counts or double-reports.
    seen: set = set()
    deduped = []
    for r in sorted(rows, key=lambda r: r["ts"]):
        eid = r.get("event_id")
        if eid and eid in seen:
            continue
        if eid:
            seen.add(eid)
        deduped.append(r)
    rows = deduped
    latest: dict[str, dict] = {}
    counts: dict[str, int] = {}
    for r in rows:
        latest[r["desk"]] = r
        counts[r["state"]] = counts.get(r["state"], 0) + 1
    exceptions = [r for r in latest.values()
                  if r["state"] in ("blocked", "failed")]
    cutoff = now - timedelta(hours=stale_hours)
    stale = [d for d in known_desks
             if d not in latest or parse(latest[d]["ts"]) < cutoff]
    meters = [r for r in rows if r.get("purpose") == "meter"]
    return {
        "as_of": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "events": len(rows),
        "counts": counts,
        "desks_reporting": sorted(latest),
        "latest": {d: {"task": r["task"], "state": r["state"],
                       "delta": r["delta"], "ts": r["ts"],
                       "pointer": r["pointer"]}
                   for d, r in sorted(latest.items())},
        "exceptions": [{"desk": r["desk"], "task": r["task"],
                        "state": r["state"], "delta": r["delta"],
                        "ts": r["ts"]} for r in exceptions],
        "blocked": [r["desk"] + "/" + r["task"] for r in exceptions
                    if r["state"] == "blocked"],
        "stale_desks": stale,
        "meter_rows": len(meters),
        "tokens_in_total": sum(r["tokens_in"] or 0 for r in meters),
        "tokens_out_total": sum(r["tokens_out"] or 0 for r in meters),
    }


def render_text(state: dict) -> str:
    lines = [f"BOARD STATE as of {state['as_of']} · {state['events']} events",
             f"counts: {state['counts']}",
             "desks:"]
    for desk, r in state["latest"].items():
        lines.append(f"- {desk}: {r['task']} · {r['state']} · {r['delta']}")
    if state["exceptions"]:
        lines.append("exceptions:")
        for r in state["exceptions"]:
            lines.append(f"- {r['desk']}/{r['task']}: {r['state']} · {r['delta']}")
    if state["stale_desks"]:
        lines.append("stale (no event in window): " + ", ".join(state["stale_desks"]))
    if state["meter_rows"]:
        lines.append(f"meter: {state['meter_rows']} rows · "
                     f"in {state['tokens_in_total']} · out {state['tokens_out_total']}")
    return "\n".join(lines) + "\n"


def fetch_rows(token: str, hours: int = 24) -> list[dict]:
    # The ingest_ts predicate is what prunes the DAY partitions;
    # the ts predicate carries the semantics. The ingest window is
    # wider (hours + 24) so a replayed spool row, whose ingest_ts
    # postdates its ts, is never pruned out of its own board.
    sql = (f"SELECT event_id, ts, desk, task, state, delta, pointer, "
           f"tokens_in, tokens_out, purpose FROM "
           f"`{PROJECT}.{DATASET}.{TABLE}` "
           f"WHERE ts >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL {hours} HOUR) "
           f"AND ingest_ts >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), "
           f"INTERVAL {hours + 24} HOUR) "
           f"ORDER BY ts")
    url = f"https://bigquery.googleapis.com/bigquery/v2/projects/{PROJECT}/queries"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler(_proxies()))
    req = urllib.request.Request(
        url, data=json.dumps({"query": sql, "useLegacySql": False}).encode(),
        headers={"Authorization": f"Bearer {token}",
                 "Content-Type": "application/json"})
    with opener.open(req, timeout=60) as r:
        resp = json.loads(r.read())
    fields = [f["name"] for f in resp["schema"]["fields"]]
    out = []
    for row in resp.get("rows", []):
        vals = [c.get("v") for c in row["f"]]
        d = dict(zip(fields, vals))
        # BigQuery returns TIMESTAMP as epoch seconds in JSON rows.
        d["ts"] = datetime.fromtimestamp(
            float(d["ts"]), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        for k in ("tokens_in", "tokens_out"):
            d[k] = int(d[k]) if d[k] is not None else None
        out.append(d)
    return out


def main(argv=None) -> int:
    out_dir = argv[1] if argv and len(argv) > 1 else "."
    os.makedirs(out_dir, exist_ok=True)
    rows = fetch_rows(get_token())
    state = aggregate(rows, datetime.now(timezone.utc))
    with open(os.path.join(out_dir, "board-state.json"), "w") as f:
        json.dump(state, f, indent=2)
    with open(os.path.join(out_dir, "board-state.txt"), "w") as f:
        f.write(render_text(state))
    print(render_text(state))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
