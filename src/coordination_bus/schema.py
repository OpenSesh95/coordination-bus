"""Coordination Bus schema v1.1 — the single home for the field contract.

Metadata only: no payloads, no private content. Validation here is
the boundary's first enforcement — a malformed or oversized event is
refused before it can reach the log.

Two layers: the BigQuery table keeps every v1.1 column NULLABLE (BQ
cannot add REQUIRED columns to a table with rows), so the requirements
live here, in the emitter contract:
- purpose=meter rows MUST carry stated tokens_in/tokens_out (0 is valid
  and meaningful: a deterministic run). A meter row without them is
  refused. On non-meter rows, NULL tokens mean "not a meter row",
  never "unknown tokens".
- data_class is written on every row (default metadata_only).
- ingest_ts is NOT set here — the emitter stamps it at insert time, so
  a spooled row honestly carries none until it is ingested.
"""
from __future__ import annotations

SCHEMA_VERSION = "1.1"

import re
import uuid
from datetime import datetime, timezone

STATES = ("started", "completed", "blocked", "failed", "note")
PURPOSES = ("ops", "build", "meter", "report", "research", "other",
            "router_shadow", "router_replay", "router_live",
            "claim")
# The I&A three-axis form: purpose is the work type; event_function is
# what the event DOES on the bus; origin is who emitted it.
EVENT_FUNCTIONS = ("notify", "dispatch", "record", "escalate", "heartbeat")
ORIGINS = ("desk", "program")
DATA_CLASSES = ("metadata_only", "content_ref")
COST_BASES = ("list", "billed", "shadow")
# Delivery disposition (shortlist item 3): the typed outcome of a
# dispatched action — see disposition.py for the vocabulary and the
# retry rule that consumes it. An optional field: rows that predate
# the typing carry none and keep their existing behavior.
DISPOSITIONS = ("delivered", "not_delivered", "delivered_unverified")
DELTA_MAX = 200
POINTER_MAX = 512
_SLUG = re.compile(r"^[a-z0-9][a-z0-9\-]{0,63}$")

# Optional v1.1 string fields (consumer + attribution extensions).
OPTIONAL_STRINGS = (
    "run_id", "job_id", "worker_agent_id", "lane_class", "model",
    "parent_event_id", "outcome", "cost_currency", "cost_basis",
    "cost_source", "bank_ref", "receipt_ref", "placement", "provisioning",
    "quality_category", "ab_arm", "disposition",
)


class EventError(ValueError):
    pass


class ScreenError(EventError):
    """A never-class content refusal at the emitter edge (RC-1,
    panel-ruled 2026-11-24). Carries the field + pattern class —
    never the value. The caller emits a content-free counter row
    (desk · field · class) so refusals are visible without storing
    anything about the refused content."""

    def __init__(self, field: str, pattern_class: str):
        super().__init__(
            f"content screen refusal: field={field} "
            f"class={pattern_class}")
        self.field = field
        self.pattern_class = pattern_class


# The RC-1 screen: narrow, deterministic pattern classes over the
# free-text fields (delta · pointer). Hard refuse — no quarantine,
# because a quarantined row still stores the secret. The screen
# runs inside build_event, which every emit path (CLI · library ·
# spool) passes through BEFORE any write, so a refused payload is
# never persisted anywhere, spool included.
import re as _re

_SCREEN_PATTERNS = (
    ("private-key-block",
     _re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("vendor-token",
     _re.compile(r"\b(sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|"
                 r"gho_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
                 r"AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{10,}|"
                 r"AIza[A-Za-z0-9_-]{30,})\b")),
    ("credential-assignment",
     _re.compile(r"(?i)\b(password|passwd|api[_-]?key|secret|"
                 r"access[_-]?token|auth[_-]?token)\s*[:=]\s*\S+")),
    ("connection-string",
     _re.compile(r"[a-z][a-z0-9+.-]*://[^\s:/@]+:[^\s/@]+@")),
    ("bearer-token",
     _re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{16,}")),
)


_B64_SHAPE = re.compile(r"[A-Za-z0-9+/]{24,}={0,2}")
_HEX_SHAPE = re.compile(r"(?:[0-9a-fA-F]{2}){16,}")
_CF = re.compile("[​-‏‪-‮⁠﻿]")


def _screen_decoded(field: str, value: str) -> None:
    """RC2-1 panel slice (round-2 closing panel): decode-then-
    screen for the ACCIDENTAL encoding class — base64/hex
    substrings long enough to carry a secret are decoded and
    the decoded text screened. Adversarial encodings and
    cross-field splits stay outside the guarantee: the panel's
    floor is accept + document, and the screen is not a DLP
    boundary (SCHEMA.md says so)."""
    import base64
    import binascii
    candidates = []
    for m in _B64_SHAPE.finditer(value):
        try:
            candidates.append(base64.b64decode(
                m.group(0), validate=False).decode("utf-8",
                                                   "ignore"))
        except (binascii.Error, ValueError):
            continue
    for m in _HEX_SHAPE.finditer(value):
        try:
            candidates.append(bytes.fromhex(
                m.group(0)).decode("utf-8", "ignore"))
        except ValueError:
            continue
    for text in candidates:
        for pattern_class, rx in _SCREEN_PATTERNS:
            if rx.search(text):
                raise ScreenError(field, pattern_class)


def screen_text(field: str, value: str) -> None:
    """Raise ScreenError on the first never-class pattern hit.
    Invisibles (Cf / zero-width) are stripped before screening
    — the panel's normalization slice: accidental pastes carry
    invisible formatting, and an obfuscated assignment must
    become visible to the screen."""
    value = _CF.sub("", value or "")
    for pattern_class, rx in _SCREEN_PATTERNS:
        if rx.search(value):
            raise ScreenError(field, pattern_class)
    _screen_decoded(field, value)


_SEAT_CLASSES = ("seat_interactive", "seat_job", "seat_browser",
                 "seat_subagent", "seat_builder")


def derive_cost_class(lane_class: str | None) -> str | None:
    """cost_class is DERIVED from lane_class, never stored (the I&A
    convergence; mapping verbatim from I&A's bus research note
    2026-11-23, this function is its single home). Total over the
    documented lane_class value set. An unmapped value is a schema
    defect: this raises, and reads must flag it — never silently
    bucket it."""
    if lane_class is None:
        return None
    if lane_class in _SEAT_CLASSES:
        return "seat"
    if lane_class == "local":
        return "local"
    if lane_class == "deterministic":
        return "deterministic"
    if lane_class.startswith("batch_api:"):
        return "batch"
    if lane_class.startswith("realtime_api:"):
        return "api"
    if lane_class.startswith("router_"):
        # router_<leg>:<lane> derives from its suffix
        suffix = lane_class.split(":", 1)[1] if ":" in lane_class else ""
        if suffix == "local":
            return "local"
        if suffix == "seat":
            return "seat"
        if suffix.startswith("api:"):
            return "api"
        if suffix.startswith("batch:"):
            return "batch"
    raise EventError(
        f"lane_class {lane_class!r} has no cost_class derivation — "
        "schema defect, flag it")


def build_event(desk: str, task: str, state: str, delta: str = "",
                pointer: str = "", tokens_in: int | None = None,
                tokens_out: int | None = None, purpose: str = "ops",
                event_function: str = "record", origin: str = "desk",
                data_class: str = "metadata_only",
                cost_amount: float | None = None,
                pick_match: bool | None = None,
                latency_ms: int | None = None,
                ts: datetime | None = None,
                scheduled_for: datetime | None = None,
                finished_at: datetime | None = None, **optional) -> dict:
    """Build one validated event row. Raises EventError on any violation."""
    if not _SLUG.match(desk or ""):
        raise EventError(f"desk must be a slug, got {desk!r}")
    if not _SLUG.match(task or ""):
        raise EventError(f"task must be a slug, got {task!r}")
    if state not in STATES:
        raise EventError(f"state must be one of {STATES}, got {state!r}")
    if purpose not in PURPOSES:
        raise EventError(f"purpose must be one of {PURPOSES}, got {purpose!r}")
    if event_function not in EVENT_FUNCTIONS:
        raise EventError(
            f"event_function must be one of {EVENT_FUNCTIONS}")
    if origin not in ORIGINS:
        raise EventError(f"origin must be one of {ORIGINS}")
    if data_class not in DATA_CLASSES:
        raise EventError(f"data_class must be one of {DATA_CLASSES}")
    if len(delta) > DELTA_MAX:
        raise EventError(f"delta is {len(delta)} chars, max {DELTA_MAX}")
    screen_text("delta", delta)
    screen_text("pointer", pointer)
    # RC3-2 (round 3): desk + task join the screen — a secret
    # placed in the task slug was stored unscreened, a sibling
    # of the RC-1 class the first two rounds missed because
    # they only probed the text fields.
    screen_text("task", task)
    screen_text("desk", desk)
    if len(pointer) > POINTER_MAX:
        # RC2-2 (round 2): a pointer is a path or an id — the
        # delta cap's sibling. An unbounded free-text field by
        # another name is still a free-text field.
        raise EventError(
            f"pointer is {len(pointer)} chars, max {POINTER_MAX}")
    for name, val in (("tokens_in", tokens_in), ("tokens_out", tokens_out)):
        if val is not None and (not isinstance(val, int) or val < 0):
            raise EventError(f"{name} must be a non-negative int or None")
    if purpose == "meter" and (tokens_in is None or tokens_out is None):
        raise EventError(
            "meter rows must carry stated tokens_in and tokens_out "
            "(0 is valid: a deterministic run); a missing value would "
            "strand attribution")
    unknown = set(optional) - set(OPTIONAL_STRINGS)
    if unknown:
        raise EventError(f"unknown event fields: {sorted(unknown)}")
    if "cost_basis" in optional and optional["cost_basis"] not in COST_BASES:
        raise EventError(f"cost_basis must be one of {COST_BASES}")
    if cost_amount is not None and cost_amount < 0:
        raise EventError("cost_amount must be non-negative or None")
    _cost_parts = [cost_amount, optional.get("cost_currency"),
                   optional.get("cost_basis"), optional.get("cost_source")]
    if any(p is not None for p in _cost_parts) and \
            not all(p is not None for p in _cost_parts):
        raise EventError(
            "cost is stored as amount + currency + basis + source "
            "together, or not at all")
    if pick_match is not None and not isinstance(pick_match, bool):
        raise EventError("pick_match must be a bool or None")
    if latency_ms is not None and (
            not isinstance(latency_ms, int) or latency_ms < 0):
        raise EventError("latency_ms must be a non-negative int or None")
    if optional.get("ab_arm") is not None and \
            optional["ab_arm"] not in ("A", "B"):
        raise EventError("ab_arm must be 'A', 'B', or None")
    if optional.get("disposition") is not None and \
            optional["disposition"] not in DISPOSITIONS:
        raise EventError(f"disposition must be one of {DISPOSITIONS}")
    if ts is not None and not isinstance(ts, datetime):
        # Round-2 fix: a string ts used to die later with an
        # AttributeError; a malformed timestamp is a contract
        # violation and refuses as one.
        raise EventError(
            f"ts must be a datetime, got {type(ts).__name__}")
    when = ts or datetime.now(timezone.utc)
    row = {
        "event_id": str(uuid.uuid4()),
        "ts": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "desk": desk,
        "task": task,
        "state": state,
        "delta": delta,
        "pointer": pointer,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "purpose": purpose,
        "event_function": event_function,
        "origin": origin,
        "data_class": data_class,
        "cost_amount": cost_amount,
        "pick_match": pick_match,
        "latency_ms": latency_ms,
    }
    for name in OPTIONAL_STRINGS:
        row[name] = optional.get(name)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    row["scheduled_for"] = (scheduled_for.strftime(fmt)
                            if scheduled_for else None)
    row["finished_at"] = (finished_at.strftime(fmt)
                          if finished_at else None)
    return row
