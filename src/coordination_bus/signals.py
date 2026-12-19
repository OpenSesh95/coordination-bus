"""Emission coverage for every signal class (his offload order,
2026-11-23): status · exception · meter · dispatch · probe ·
watermark. Each class is a thin, typed wrapper over the emitter —
desks call the class they mean instead of hand-shaping rows.

Mapping (no schema change; the classes ride the existing envelope):
  status    → state=note|completed, purpose=ops
  exception → state=blocked|failed, purpose=ops (wakes the owner)
  meter     → purpose=meter, tokens STATED (0 is meaningful)
  dispatch  → coordination_bus.dispatch.route_and_log (router_live)
  probe     → state=note, purpose=ops, task prefixed probe-
  watermark → state=note, purpose=ops; the delta carries the
              watermark the run advanced to, capped at 200 chars
"""
from __future__ import annotations

from .bus import emit as _cli_emit


def _emit(argv: list[str]) -> int:
    return _cli_emit(["emit"] + argv)


def status(desk: str, task: str, delta: str, pointer: str = "",
           state: str = "note") -> int:
    return _emit(["--desk", desk, "--task", task, "--state", state,
                  "--delta", delta[:200], "--pointer", pointer,
                  "--purpose", "ops"])


def exception(desk: str, task: str, delta: str, pointer: str = "",
              state: str = "blocked") -> int:
    return _emit(["--desk", desk, "--task", task, "--state", state,
                  "--delta", delta[:200], "--pointer", pointer,
                  "--purpose", "ops"])


def meter(desk: str, task: str, tokens_in: int, tokens_out: int,
          lane_class: str, model: str | None = None,
          pointer: str = "") -> int:
    argv = ["--desk", desk, "--task", task, "--state", "note",
            "--purpose", "meter", "--tokens-in", str(tokens_in),
            "--tokens-out", str(tokens_out),
            "--lane-class", lane_class, "--pointer", pointer]
    if model:
        argv += ["--model", model]
    return _emit(argv)


def probe(desk: str, name: str, delta: str, pointer: str = "") -> int:
    return _emit(["--desk", desk, "--task", f"probe-{name}",
                  "--state", "note", "--delta", delta[:200],
                  "--pointer", pointer, "--purpose", "ops"])


def watermark(desk: str, job: str, advanced_to: str,
              pointer: str = "") -> int:
    return _emit(["--desk", desk, "--task", f"watermark-{job}",
                  "--state", "note",
                  "--delta", f"watermark advanced to {advanced_to}"[:200],
                  "--pointer", pointer, "--purpose", "ops"])
