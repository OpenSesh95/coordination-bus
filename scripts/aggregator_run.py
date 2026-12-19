#!/usr/bin/env python3
"""Aggregator timer wrapper — the Wall #14 install packet's entry
point (packet: 
PACKET.md). Runs the aggregator, then leaves ONE heartbeat row on
the bus so the timer's liveness is provable from the table side:

  python3 scripts/aggregator_run.py <out_dir>

Contract (as the packet records it): the aggregator runs first (the
same module invocation the desk runtime uses); on its exit 0 this
wrapper emits one row — desk=coordination-bus · task=aggregator-run
· state=note · purpose=meter with stated zero tokens (deterministic:
the run spends no model tokens) · lane_class=deterministic — and
exits 0. On aggregator failure it emits NOTHING and exits with the
aggregator's code: a missing heartbeat is the failure signal, never
a false one.

Environment is the packet's: PYTHONPATH carries the repo's src/;
HTTPS_PROXY is set EMPTY on the unit's face — on the worker the
token broker is the same box, so both the broker fetch and the
BigQuery calls go direct (the bus code's proxy logic keys off that
variable; empty means direct).
"""
from __future__ import annotations

import subprocess
import sys

from coordination_bus.bus import emit


def main(argv: list[str]) -> int:
    out_dir = argv[1] if len(argv) > 1 else "."
    proc = subprocess.run(
        [sys.executable, "-m", "coordination_bus.aggregate", out_dir])
    agg_rc = proc.returncode
    # The witness leg (I&A co-design, 2026-11-24): shared
    # placement, INDEPENDENT failure domain — the gate
    # computes and reports (its own meter row) even when the
    # aggregator leg failed. Its verdicts never ride the
    # aggregator's exit code, and its absence is its own
    # missing meter row, not this wrapper's silence.
    try:
        subprocess.run(
            [sys.executable, "-m", "coordination_bus.witness"],
            timeout=600)
    except Exception:
        pass
    if agg_rc != 0:
        return agg_rc
    rc = emit(["emit", "--desk", "coordination-bus",
               "--task", "aggregator-run", "--state", "note",
               "--purpose", "meter", "--tokens-in", "0",
               "--tokens-out", "0", "--lane-class", "deterministic",
               "--delta",
               "aggregator run complete; board state refreshed",
               "--pointer", out_dir])
    return 0 if rc in (0, 3) else rc


if __name__ == "__main__":
    sys.exit(main(sys.argv))
