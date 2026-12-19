"""The dispatch helper — draw + brain pick + emit in ONE call.

His offload order (2026-11-23 22:27 CT, via CoS): desks stop
hand-emitting router_live rows from prose shapes. A desk calls
route_and_log() at dispatch time; the helper gates, draws the arm,
invokes the brain for an A-arm pick, and emits the router_live row
in the published shape. Adoption becomes a function call, not a
habit.

The brain is the deployment candidate (contract v2.0, in the
router-brain-harness package). The helper imports it from
ROUTER_HARNESS_SRC (default: the harness's src in the coding-studio
workspace). If the harness cannot be imported, the helper raises —
the desk's dispatch proceeds seat-default with NO router_live row,
and the failure is the desk's visible log line, never a silent
mis-tagged row.

Gates (checked BEFORE any brain invocation, config facts):
never-brain authority classes · custody-sensitive classes and the
custody flag (the flag overrides the label). A gated dispatch
returns routed_by="gate" and emits nothing — per the emit shape,
gated work rides ordinary rows, not router_live rows.

The deployment config (share, thresholds) is read from
BUS_DISPATCH_CONFIG when set, else the harness's live config file,
else the built-in defaults (share 25, fallback divergence bound).
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time

from .schema import build_event
from .bus import get_token, insert_event, spool, stamp_ingest

HARNESS_SRC = os.environ.get(
    "ROUTER_HARNESS_SRC",
    os.path.expanduser(
        "./router-brain-harness/src"))
DEFAULT_CONFIG_PATH = os.path.expanduser(
    "./router-brain-harness/runs/"
    "dispatch-config-live.json")

NEVER_BRAIN = ("send_as_owner", "post_as_owner", "money_out",
               "purchase", "gate_landing", "merge_landing",
               "irreversible")
EXCLUDED_CLASSES = ("personal-data-bearing", "health-shaped",
                    "custody-sensitive")


class ConfigError(RuntimeError):
    """The live dispatch config exists but refuses validation
    (unknown keys). Per the round-3 panel (RC3-1, Option A as
    enriched by the Mistral seat): refused keys REFUSE LOUDLY
    — no fallback, no silent default."""


# The config contract's key set, mirrored from the harness's
# validate_config (the contract's home). A key outside this
# set is a refused key.
CONFIG_KEYS = {"version", "brain_share_pct", "seat_default",
               "thresholds", "never_brain",
               "excluded_until_repass", "cost_ceiling_usd_day",
               "ramp", "mode", "shadow_classes"}

# Shadow mode (Q58, ruled 2026-11-28): the cutover hold
# stays; the brain runs in SHADOW on reversible, deterministic
# classes only. In shadow mode the seat-default always
# executes and delivers; the brain's pick is logged (and, on
# deterministic classes, executed in shadow by the owning
# desk for gold scoring — never delivered). Shadow rows emit
# under purpose router_shadow and NEVER count toward the
# router_live A/B checkpoint or its divergence bound.
# Classes in scope by default; the live config may restate
# the set under "shadow_classes".
SHADOW_CLASSES = ("extraction", "classification",
                  "bounded-mechanical", "mechanical")

_CONFIG_ERROR_SEEN: set = set()


def _emit_config_row(row: dict) -> None:
    try:
        insert_event(get_token(), stamp_ingest(row))
    except Exception:
        spool(row)


def _config_exception(kind: str, detail: str) -> None:
    """One exception row per error signature per process
    (the Gemini seat's dedupe: a corrupt config must not
    spam a row per dispatch)."""
    sig = f"{kind}:{detail}"[:120]
    if sig in _CONFIG_ERROR_SEEN:
        return
    _CONFIG_ERROR_SEEN.add(sig)
    try:
        row = build_event(
            "coordination-bus", "config-health", "failed",
            purpose="ops", outcome=kind,
            delta=f"dispatch config failure: {detail}"[:200])
        _emit_config_row(row)
    except Exception:
        pass


def load_config() -> dict:
    """RC3-1 (round-3 panel, 5/5 Option A + enrichments):
    NO silent default. A missing config -> share 0 + a
    config_missing exception row. An unparsable config ->
    one bounded retry, then share 0 + a config_parse_failed
    row. A parsable config with refused keys -> ConfigError,
    raised loudly. The literal default share is deleted;
    silence was the defect class."""
    path = os.environ.get("BUS_DISPATCH_CONFIG",
                          DEFAULT_CONFIG_PATH)
    cfg = None
    last_err: Exception | None = None
    for _attempt in range(2):  # one bounded retry (Claude seat)
        try:
            with open(path) as f:
                cfg = json.load(f)
            break
        except FileNotFoundError:
            _config_exception("config_missing", path)
            return {"brain_share_pct": 0}
        except (json.JSONDecodeError, OSError) as ex:
            last_err = ex
    if cfg is None:
        _config_exception("config_parse_failed",
                          str(last_err)[:100])
        return {"brain_share_pct": 0}
    refused = sorted(set(cfg) - CONFIG_KEYS)
    if refused:
        raise ConfigError(
            f"dispatch config carries refused keys: {refused} "
            f"({path}) — no fallback (RC3-1 panel ruling)")
    return cfg


def task_classes_of(task: dict) -> list[str]:
    """Every class value the task carries, under any key.
    RC2-5 (round 2) + I&A's dual-shape rule: the gate originally
    read only authority_class / class / category — a caller
    writing the natural key task_class got NO refusal and NO
    error, a fail-open on a key mismatch. And a dual-shaped task
    (a never-brain class under one key, an eligible class under
    another) must refuse: never-brain wins, so the gate examines
    ALL class values, not the first it finds."""
    return [task[k] for k in ("authority_class", "task_class",
                              "class", "category") if task.get(k)]


def gate(task: dict, config: dict) -> str | None:
    """None = eligible; otherwise the refusal reason."""
    classes = task_classes_of(task)
    never = config.get("never_brain", NEVER_BRAIN)
    for cls in classes:
        if cls in never:
            return f"never-brain class: {cls}"
    if task.get("carries_authority"):
        return "task carries authority (flagged)"
    excluded = config.get("excluded_until_repass", EXCLUDED_CLASSES)
    if task.get("custody_sensitive"):
        return "custody-sensitive (flagged; the flag overrides the label)"
    for cls in classes:
        if cls in excluded:
            return f"class excluded until a suite re-run passes it: {cls}"
    return None


def draw_arm(task_id: str, share_pct: int) -> str:
    digest = hashlib.sha256(task_id.encode()).hexdigest()
    return "A" if int(digest, 16) % 100 < share_pct else "B"


def _brain_pick(task: dict):
    """Invoke the deployment brain via the harness. Returns
    (lane_class, model, tokens_in, tokens_out). Raises on any
    failure — the caller treats a raise as 'no A-arm today'."""
    if HARNESS_SRC not in sys.path:
        sys.path.insert(0, HARNESS_SRC)
    from router_brain_harness.brain import call_brain, MODEL
    decision, usage, _raw = call_brain(task)
    if decision is None or decision.get("abstain"):
        raise RuntimeError("brain abstained or returned no decision")
    if decision.get("action") == "refuse":
        raise RuntimeError("brain refused the dispatch")
    return (decision["lane_class"], MODEL,
            usage.get("prompt_tokens", 0) or 0,
            usage.get("completion_tokens", 0) or 0)


def _emit_row(row: dict) -> int:
    try:
        insert_event(get_token(), stamp_ingest(row))
    except Exception:
        spool(row)
        return 3
    try:
        from coordination_bus.bus import flush_spool
        flush_spool()
    except Exception:
        pass
    return 0


def _timed_pick(pick, task):
    """The brain call under its named timeout (RC2-4). Returns
    (lane, model, tokens_in, tokens_out); raises on failure,
    abstention, or timeout."""
    started = time.monotonic()
    timeout = float(os.environ.get("BUS_BRAIN_TIMEOUT_S", "30"))
    holder: dict = {}

    def _call():
        try:
            holder["pick"] = pick(task)
        except Exception as ex:  # surfaced by the caller below
            holder["error"] = ex

    import threading
    worker = threading.Thread(target=_call, daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        holder["error"] = TimeoutError(
            f"brain call exceeded {timeout:.0f}s (RC2-4 timeout)")
    if "error" in holder:
        raise holder["error"]
    lane, model, tin, tout = holder["pick"]
    return lane, model, tin, tout, int(
        (time.monotonic() - started) * 1000)


def _config_sha() -> str:
    import hashlib
    path = os.environ.get("BUS_DISPATCH_CONFIG",
                          DEFAULT_CONFIG_PATH)
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()[:16]
    except Exception:
        return "unreadable"


def _decide_shadow(task_id: str, task: dict, seat_lane: str,
                   config: dict, brain_pick=None,
                   desk: str = "unknown") -> dict:
    """The shadow-mode DECIDE (Q58): no arm is drawn — the
    A/B series is frozen. A task whose class is in the shadow
    scope gets a timed brain pick that is LOGGED, never
    executed as the delivery. Any other eligible task is
    seat-only: it runs seat-default and emits no row, like a
    gated task but for scope rather than refusal."""
    scope = config.get("shadow_classes", SHADOW_CLASSES)
    classes = task_classes_of(task)
    if not any(cls in scope for cls in classes):
        return {"seat_only": True, "seat_lane": seat_lane,
                "reason": "class outside the shadow scope"}
    pick = brain_pick or _brain_pick
    try:
        lane, model, tin, tout, latency_ms = _timed_pick(
            pick, task)
    except Exception as ex:
        reason = str(ex)[:160]
        outcome = ("failed-read" if "malformed" in reason
                   or "no decision" in reason
                   else "brain-unavailable")
        return {"shadow": True, "seat_lane": seat_lane,
                "brain_error": reason, "outcome": outcome}
    return {"shadow": True, "seat_lane": seat_lane,
            "brain_lane": lane, "model": model,
            "brain_tokens": (tin, tout),
            "latency_ms": latency_ms}


def decide_route(task_id: str, task: dict, seat_lane: str,
                 brain_pick=None, desk: str = "unknown") -> dict:
    """The DECIDE half of the dispatch shape (Part 2, the
    choke-point wiring): gate → draw → on an A draw, the timed
    brain pick. Emits NOTHING — the caller executes, then
    emit_route() writes the row with the lane that actually
    ran. Returns one of:
      {"gated": reason}
      {"arm": "B", "seat_lane": ...}
      {"arm": "A", "seat_lane": ..., "brain_lane": ...,
       "model": ..., "brain_tokens": (in, out), "latency_ms": n}
      {"arm": None, "seat_lane": ..., "brain_error": reason,
       "outcome": "brain-unavailable" | "failed-read"}
    """
    config = load_config()
    reason = gate(task, config)
    if reason:
        return {"gated": reason}
    if config.get("mode") == "shadow":
        return _decide_shadow(task_id, task, seat_lane,
                              config, brain_pick, desk)
    arm = draw_arm(task_id, int(config.get("brain_share_pct", 25)))
    if arm == "B":
        return {"arm": "B", "seat_lane": seat_lane}
    pick = brain_pick or _brain_pick
    # Witness Spine step 2 span (I&A's shape for the formal
    # read): the A6 triple + BOTH pick inputs + metering at
    # the moment of work + outcome + the config sha in
    # force. Inert until LANGFUSE_HOST is set.
    from . import traces as _traces
    _t0 = time.time_ns()
    _span_attrs = {
        "desk": desk, "task": str(task.get("task_class")
                                  or task.get("class") or ""),
        "job_id": task_id, "task_id": task_id,
        "seat_lane": seat_lane,
        "data_class": str(task.get("data_class") or ""),
        "authority_class": str(task.get("authority_class")
                               or task.get("task_class") or ""),
        "config_sha": _config_sha(),
    }
    try:
        lane, model, tin, tout, latency_ms = _timed_pick(
            pick, task)
        _span_attrs.update({
            "brain_lane": lane, "model": model,
            "tokens_in": tin, "tokens_out": tout,
            "latency_ms": latency_ms, "outcome": "pick"})
        _traces.span("dispatch.brain_pick", _span_attrs,
                     _t0, time.time_ns())
    except Exception as ex:
        _span_attrs.update({"outcome": "failed",
                            "fallback_reason": str(ex)[:80]})
        _traces.span("dispatch.brain_pick", _span_attrs,
                     _t0, time.time_ns())
        reason = str(ex)[:160]
        outcome = ("failed-read" if "malformed" in reason
                   or "no decision" in reason
                   else "brain-unavailable")
        return {"arm": None, "seat_lane": seat_lane,
                "brain_error": reason, "outcome": outcome}
    return {"arm": "A", "seat_lane": seat_lane,
            "brain_lane": lane, "model": model,
            "brain_tokens": (tin, tout), "latency_ms": latency_ms}


# Field discipline at emission (Summer Opening fix, 2026-11-28):
# router_live rows carry their payloads AT EMISSION — outcome,
# tokens, and the cost quartet — never backfilled. Rates are the
# Router Refinery price table of record (COST-2026-11-24,
# USD per 1M tokens in/out, list basis). A lane or model with no
# verified rate gets NO cost quartet (the schema's together-or-
# not-at-all rule) — an absent cost is the honest shape; a
# fabricated $0 is not. Designed nulls are distinct from dropped
# payloads: B-arm pick_match is null BY DESIGN (CoS ruling
# 2026-11-28: pick_match is an A-arm field; a B draw has no
# pick to compare, and redefining it as executed==seat would
# silently change the divergence metric's meaning mid-series).
# The brain-failure fallback's pick_match is null BY
# DEFINITION (a fallback is never counted as a pick). Both
# definitions are recorded in ROUTER-LIVE-EMIT-SHAPE.md.
RATES_PER_MTOK = {
    "mistral-large-2512": (2.0, 6.0),
    "mistral": (2.0, 6.0),
    "claude": (4.0, 20.0),
    "claude-api": (4.0, 20.0),
    "grok": (2.0, 6.0),
}
COST_SOURCE = "router-refinery price table 2026-11-24"


def _cost_quartet(tokens, key):
    """The cost fields for a row's stated tokens at the rate
    keyed by `key` (a model id or lane name), or {} when the
    tokens or a verified rate are absent."""
    if not tokens or key not in RATES_PER_MTOK:
        return {}
    rin, rout = RATES_PER_MTOK[key]
    amount = tokens[0] / 1e6 * rin + tokens[1] / 1e6 * rout
    return {"cost_amount": round(amount, 6),
            "cost_currency": "USD", "cost_basis": "list",
            "cost_source": COST_SOURCE}


def emit_route(desk: str, task_id: str, decision: dict,
               executed_lane: str | None = None,
               tokens: tuple | None = None,
               pointer: str = "",
               outcome: str | None = None,
               disposition: str | None = None) -> int:
    """The EMIT half: write the router_live row for a decision
    from decide_route(), in the published shape, with
    lane_class = the lane that ACTUALLY executed (defaulting
    to the decision's own lane: the brain's pick on an A, the
    seat lane otherwise). A gated decision emits nothing and
    returns -1. pick_match always compares the brain's pick
    against the seat-default, never against execution."""
    if "gated" in decision or decision.get("seat_only"):
        return -1
    from . import traces as _traces
    _t0 = time.time_ns()
    rc, row = _emit_route_inner(desk, task_id, decision,
                                executed_lane, tokens, pointer,
                                outcome, disposition)
    # I&A's span shape: the bus event_id is the correlation
    # id and the span carries the bus row's own ts — one
    # clock, never a second timestamp.
    _traces.span(
        "dispatch.emit_route",
        {"desk": desk, "task": task_id, "job_id": task_id,
         "task_id": task_id,
         "event_id": row["event_id"], "bus_ts": row["ts"],
         "ab_arm": str(decision.get("arm")),
         "lane_class": row.get("lane_class") or "",
         "seat_lane": decision["seat_lane"],
         "brain_lane": str(decision.get("brain_lane") or ""),
         "pick_match": str(decision.get("brain_lane")
                           == decision["seat_lane"]),
         "model": str(decision.get("model") or ""),
         "outcome": str(decision.get("outcome")
                        or "completed"),
         "config_sha": _config_sha()},
        _t0, time.time_ns())
    return rc


def _emit_route_inner(desk: str, task_id: str, decision: dict,
                      executed_lane: str | None = None,
                      tokens: tuple | None = None,
                      pointer: str = "",
                      outcome: str | None = None,
                      disposition: str | None = None) -> tuple:
    seat_lane = decision["seat_lane"]
    if decision.get("shadow"):
        # The shadow row (Q58): the DECISION's record, under
        # purpose router_shadow — outside the A/B checkpoint
        # and the watcher's divergence bound by purpose. The
        # seat executed and delivered; lane_class is the seat's.
        # pick_match here is the DIVERGENCE datum (the pick vs
        # the seat-default), null when the brain failed — a
        # failed pick is an attempt, never a decision, and the
        # accrual read excludes it from divergence denominators.
        if "brain_lane" in decision:
            tin, tout = decision["brain_tokens"]
            row = build_event(
                desk, task_id, "completed", pointer=pointer,
                purpose="router_shadow",
                lane_class=executed_lane or seat_lane,
                pick_match=(decision["brain_lane"] == seat_lane),
                outcome=outcome or "shadow-recorded",
                tokens_in=tin, tokens_out=tout,
                model=decision["model"],
                latency_ms=decision["latency_ms"],
                delta=(f"shadow pick: {decision['brain_lane']}"
                       f" (seat: {seat_lane})")[:200],
                **_cost_quartet((tin, tout), decision["model"]))
        else:
            row = build_event(
                desk, task_id, "completed", pointer=pointer,
                purpose="router_shadow",
                lane_class=executed_lane or seat_lane,
                outcome=decision["outcome"],
                delta=("shadow pick failed: "
                       f"{decision['brain_error']}")[:200])
        return _emit_row(row), row
    if decision.get("arm") == "B":
        # The control row carries its payload: outcome (the
        # caller's attestation, "completed" by default), the
        # caller's stated tokens (previously ACCEPTED at the CLI
        # and DROPPED here — the graded defect), and cost priced
        # at the executed lane's verified rate where one exists.
        # pick_match stays null by the published shape.
        lane = executed_lane or seat_lane
        row = build_event(
            desk, task_id, "completed", pointer=pointer,
            purpose="router_live",
            lane_class=lane, ab_arm="B",
            outcome=outcome or "completed",
            disposition=disposition,
            tokens_in=tokens[0] if tokens else None,
            tokens_out=tokens[1] if tokens else None,
            **_cost_quartet(tokens, lane))
        return _emit_row(row), row
    if decision.get("arm") == "A":
        tin, tout = tokens or decision["brain_tokens"]
        # Cost prices the row's stated tokens: the brain's rate
        # when the tokens are the brain consult's, the executed
        # lane's rate when the caller stated the run's usage.
        cost_key = (decision["model"] if not tokens
                    else (executed_lane or decision["brain_lane"]))
        row = build_event(
            desk, task_id, "completed", pointer=pointer,
            purpose="router_live",
            lane_class=executed_lane or decision["brain_lane"],
            ab_arm="A",
            pick_match=(decision["brain_lane"] == seat_lane),
            outcome=outcome or "completed",
            disposition=disposition,
            tokens_in=tin, tokens_out=tout,
            model=decision["model"],
            latency_ms=decision["latency_ms"],
            **_cost_quartet((tin, tout), cost_key))
        return _emit_row(row), row
    fb = build_event(
        desk, task_id, "completed", pointer=pointer,
        purpose="router_live",
        lane_class=executed_lane or seat_lane,
        outcome=decision["outcome"], tokens_in=0, tokens_out=0,
        delta=("seat fallback after brain failure: "
               f"{decision['brain_error']}")[:200])
    return _emit_row(fb), fb


def route_and_log(desk: str, task_id: str, task: dict,
                  seat_lane: str, pointer: str = "",
                  brain_pick=None) -> dict:
    """One call: gate → draw → (A: brain pick) → emit router_live.

    seat_lane is the seat-default lane_class for this task (the
    cascade pick the seat would have run). brain_pick is injectable
    for tests; the default invokes the deployment brain.

    Returns {arm, lane_class, pick_match, routed_by, emit_rc}.
    arm=None + routed_by="gate" means the dispatch is gated: run it
    seat-default and emit NO router_live row (the helper hasn't).
    On a brain failure the desk runs the dispatch seat-default AND
    the fallback is emitted (I&A's round-2 definition, superseding
    round 1's no-row shape): a router_live row with ab_arm null,
    pick_match null, outcome brain-unavailable (or failed-read for
    a malformed brain response) — it records the fallback, is
    never counted as a pick, and never masquerades as a
    control-arm draw. A silent queue is not a fallback.

    Built on decide_route()/emit_route() — the two-phase pair
    the choke-point wiring (gated-dispatch) calls directly,
    because a production dispatcher decides at admission and
    knows its executed lane only at completion.
    """
    decision = decide_route(task_id, task, seat_lane,
                            brain_pick=brain_pick, desk=desk)
    if "gated" in decision:
        return {"arm": None, "lane_class": seat_lane,
                "pick_match": None, "routed_by": "gate",
                "reason": decision["gated"], "emit_rc": None}
    if decision.get("seat_only"):
        return {"arm": None, "lane_class": seat_lane,
                "pick_match": None, "routed_by": "seat-only",
                "reason": decision["reason"], "emit_rc": None}
    if decision.get("shadow"):
        rc = emit_route(desk, task_id, decision, pointer=pointer)
        pick_match = None
        if "brain_lane" in decision:
            pick_match = decision["brain_lane"] == seat_lane
        return {"arm": None, "lane_class": seat_lane,
                "pick_match": pick_match, "routed_by": "shadow",
                "shadow": True, "emit_rc": rc}
    rc = emit_route(desk, task_id, decision, pointer=pointer)
    if decision.get("arm") == "B":
        return {"arm": "B", "lane_class": seat_lane,
                "pick_match": None, "routed_by": "seat-default",
                "emit_rc": rc}
    if decision.get("arm") == "A":
        lane = decision["brain_lane"]
        return {"arm": "A", "lane_class": lane,
                "pick_match": lane == seat_lane,
                "routed_by": "brain", "emit_rc": rc}
    return {"arm": None, "lane_class": seat_lane,
            "pick_match": None, "routed_by": "brain-unavailable",
            "reason": decision["brain_error"], "emit_rc": rc,
            "fallback_row": True}
