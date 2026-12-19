#!/bin/sh
# Emit one event. All arguments pass through to the emitter.
#
# Phase 1 wrapper (A2A bus-offload plan): pins the
# environment the bare passthrough left to the caller —
# PYTHONPATH to this repo's src, the bus venv when one
# is present ($BUS_PYTHON overrides; then /tmp/busvenv;
# then python3), and the spool path (BUS_SPOOL, default
# ~/.coordination-bus/spool.jsonl — pinned explicitly so
# a spooled row's home never drifts with the caller's
# environment). All validation remains the package's
# own (build_event); the wrapper adds no semantics.
# Exit codes are the CLI's: 0 emitted · 2 refused ·
# 3 spooled.
set -eu

BUS_SPOOL=${BUS_SPOOL:-"$HOME/.coordination-bus/spool.jsonl"}
export BUS_SPOOL

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ROOT=$(dirname -- "$HERE")

PY=${BUS_PYTHON:-}
if [ -z "$PY" ]; then
  if [ -x /tmp/busvenv/bin/python ]; then
    PY=/tmp/busvenv/bin/python
  else
    PY=$(command -v python3)
  fi
fi

PYTHONPATH="$ROOT/src" exec "$PY" -m coordination_bus.bus emit "$@"
