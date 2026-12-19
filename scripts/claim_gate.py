#!/usr/bin/env python3
"""Claim gate — the thin path for CHAT-ORIGINATED claims
(his order via CoS, Tue 2026-11-24). The witness gate only
sees bus rows; chat prose never passed it, and a briefing
claim was convicted by a manual Dragnet (4 of 8 sub-claims
false) for exactly that reason. This wrapper files a
factual claim as a bus row citing a typed trace BEFORE the
claim is used, then runs the landed gate on it:

  python3 scripts/claim_gate.py file \
      --desk <desk> --task <slug> \
      --claim "the statement, <=200 chars" \
      --trace receipt:/path/to/evidence.md \
      [--state note] [--dry-run]

Verdicts: MATCH (the trace resolves and agrees) ·
NO-TRACE · STALE · CONTRADICTED. Exit codes make the rule
mechanical: 0 = MATCH (the claim may ship) · 4 = NO-TRACE ·
5 = CONTRADICTED · 6 = STALE (non-MATCH claims do not
ship — they are narrowed to what the trace supports or
dropped). --dry-run checks without filing the row.
The gate is deterministic: 0 model tokens, metered on the
bus by witness.run_gate / its own claim row.
"""
from __future__ import annotations

import argparse
import sys
import os

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from coordination_bus.bus import get_token, insert_event, \
    stamp_ingest  # noqa: E402
from coordination_bus.schema import build_event  # noqa: E402
from coordination_bus.witness import check_claim  # noqa: E402

EXIT = {"MATCH": 0, "NO-TRACE": 4, "CONTRADICTED": 5,
        "STALE": 6}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="claim_gate")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("file")
    f.add_argument("--desk", required=True)
    f.add_argument("--task", required=True)
    f.add_argument("--claim", required=True)
    f.add_argument("--trace", required=True,
                   help="typed trace: bus:<event_id> · "
                        "git:<owner/repo>@<sha> · "
                        "receipt:<path> · "
                        "provider:<name>:<ref>")
    f.add_argument("--state", default="note",
                   choices=["note", "completed", "started",
                            "blocked", "failed"])
    f.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    row = build_event(args.desk, args.task, args.state,
                      purpose="claim", delta=args.claim[:200],
                      pointer=args.trace)
    token = get_token()
    if not args.dry_run:
        insert_event(token, stamp_ingest(row))
    claim = {"state": args.state, "pointer": args.trace,
             "ts": row["ts"], "task": args.task,
             "delta": args.claim[:200]}
    verdict = check_claim(token, claim)
    print(f"claim: {args.claim[:200]}")
    print(f"trace: {args.trace}")
    print(f"filed: {'no (dry-run)' if args.dry_run else 'yes'}"
          f" · event_id {row['event_id']}")
    print(f"VERDICT: {verdict['verdict']} — "
          f"{verdict['detail']}")
    return EXIT[verdict["verdict"]]


if __name__ == "__main__":
    sys.exit(main())
