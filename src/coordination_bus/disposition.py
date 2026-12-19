"""Delivery disposition — the typed outcome vocabulary for dispatched work.

Pattern source: agent-desktop's actionability + disposition model
(shortlist item 3). A dispatched action's outcome is one of three
typed values, never a free-text claim:

- ``delivered`` — the action was performed AND its effect confirmed.
- ``not_delivered`` — the action was not performed (refused, gated,
  or failed before any effect).
- ``delivered_unverified`` — the action was performed but its effect
  could NOT be confirmed (a timeout after the write, a channel with
  no read-back).

The rule that makes non-idempotent writes safe: a
``delivered_unverified`` outcome NEVER triggers a blind retry. The
effect may already exist; retrying duplicates it. The only lawful
follow-ups are verification (read the effect back) or a human
decision. ``retry_permitted`` is that rule as a pure function —
dispatch consumers call it instead of re-deriving it.

Legacy rows carry no disposition (None): they predate the typing
and keep the caller's existing behavior — the typing governs only
rows that carry it.
"""
from __future__ import annotations

DISPOSITIONS = ("delivered", "not_delivered", "delivered_unverified")


def classify(attempted: bool, confirmed: bool) -> str:
    """Map an attempt's evidence to its disposition.

    attempted=False is ``not_delivered`` regardless of confirmation
    (there is nothing to confirm). attempted + confirmed is
    ``delivered``; attempted without confirmation is
    ``delivered_unverified`` — the dangerous middle, typed so it
    cannot be mistaken for either neighbour.
    """
    if not attempted:
        return "not_delivered"
    return "delivered" if confirmed else "delivered_unverified"


def retry_permitted(disposition: str | None) -> bool:
    """Whether an automatic retry may fire for this disposition.

    delivered → False (nothing to retry). delivered_unverified →
    False (NEVER blind-retry an unconfirmed effect). not_delivered
    → True. None (an untyped legacy row) → True, preserving the
    behavior callers had before the typing existed.
    """
    if disposition is None:
        return True
    if disposition not in DISPOSITIONS:
        raise ValueError(f"unknown disposition: {disposition!r}")
    return disposition == "not_delivered"
