#!/usr/bin/env python3
"""The production choke point: dispatch a task through the bus.

Part 2 of the migration push, completed on his order
2026-11-27 ("clear all this out at once"): production
router_live rows accrue only when real dispatches traverse
one entry. This CLI is that entry. It wraps the two-phase
pair (decide_route / emit_route) because a production
dispatcher decides at admission and knows its executed
lane only at completion:

  Phase 1 (admission):
    dispatch_run.py decide --desk D --task-id T
        --task-class C --seat-lane L [--data-class X]
        [--authority-class A] [--custody]
    Prints the decision JSON. On an A draw the brain has
    been consulted (timed) and its pick rides the decision.
    A gated decision prints {"gated": reason} — run the
    task seat-default; NO row is ever emitted for it.

  Phase 2 (completion):
    dispatch_run.py complete --desk D --task-id T
        --decision decision.json --executed-lane L
        [--tokens-in N --tokens-out N] [--pointer P]
    Emits the router_live row with the lane that ACTUALLY
    executed and the work's actual tokens. Exit 0 = row
    written (or spooled by the emitter under a broker
    outage — the spool is the emitter's designed behavior,
    and a spooled row is NOT table proof).

  One-shot (the routing decision IS the work):
    dispatch_run.py route --desk D --task-id T
        --task-class C --seat-lane L [...]
    decide_route + emit_route in one call (route_and_log).

The milestone this serves: the first A-arm PRODUCTION rows
in the table read. A = the brain arm (25% at the live
config): the brain picks the lane and execution follows
its pick. B = the seat control: the seat lane executes and
the row still emits. Neither prints as proven until read
back from the table — spool evidence never counts.
"""
import argparse
import json
import sys

sys.path.insert(0, "src")
from coordination_bus.dispatch import (decide_route,  # noqa: E402
                                       emit_route,
                                       route_and_log)


def _task(args) -> dict:
    task = {"task_class": args.task_class,
            "data_class": args.data_class or "internal"}
    if args.authority_class:
        task["authority_class"] = args.authority_class
    if args.custody:
        task["custody_sensitive"] = True
    return task


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="phase", required=True)
    for name in ("decide", "route"):
        p = sub.add_parser(name)
        p.add_argument("--desk", required=True)
        p.add_argument("--task-id", required=True)
        p.add_argument("--task-class", required=True)
        p.add_argument("--seat-lane", required=True)
        p.add_argument("--data-class", default="")
        p.add_argument("--authority-class", default="")
        p.add_argument("--custody", action="store_true")
        p.add_argument("--pointer", default="")
    pc = sub.add_parser("complete")
    pc.add_argument("--desk", required=True)
    pc.add_argument("--task-id", required=True)
    pc.add_argument("--decision", required=True,
                    help="path to the decide-phase JSON")
    pc.add_argument("--executed-lane", required=True)
    pc.add_argument("--tokens-in", type=int, default=None)
    pc.add_argument("--tokens-out", type=int, default=None)
    pc.add_argument("--outcome", default="completed",
                    help="the completion's outcome, attested by "
                         "the caller (default: completed)")
    pc.add_argument("--pointer", default="")
    args = ap.parse_args()

    if args.phase == "decide":
        decision = decide_route(args.task_id, _task(args),
                                args.seat_lane, desk=args.desk)
        print(json.dumps(decision))
        return 0
    if args.phase == "route":
        result = route_and_log(args.desk, args.task_id,
                               _task(args), args.seat_lane,
                               pointer=args.pointer)
        print(json.dumps(result))
        return 0
    # complete
    decision = json.load(open(args.decision))
    if "gated" in decision:
        print(json.dumps({"emitted": False,
                          "reason": "gated decisions never "
                                    "emit"}))
        return 0
    if decision.get("seat_only"):
        print(json.dumps({"emitted": False,
                          "reason": "seat-only decisions "
                                    "never emit"}))
        return 0
    tokens = None
    if args.tokens_in is not None and args.tokens_out is not None:
        tokens = (args.tokens_in, args.tokens_out)
    rc = emit_route(args.desk, args.task_id, decision,
                    executed_lane=args.executed_lane,
                    tokens=tokens, pointer=args.pointer,
                    outcome=args.outcome)
    # rc 0 = written to the table · rc 3 = SPOOLED by the
    # emitter (broker outage): a successful hand-off to the
    # spool, NOT a caller failure — retrying would double-
    # emit when the spool drains. Both exit 0; the state
    # prints on the face, and only "written" is table proof.
    state = {0: "written", 3: "spooled"}.get(rc, "refused")
    print(json.dumps({"emit_state": state, "emit_rc": rc}))
    return 0 if rc in (0, 3) else 1


if __name__ == "__main__":
    raise SystemExit(main())
