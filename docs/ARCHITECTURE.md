# Architecture — coordination-bus

## 🎯 TL;DR

Three parts, one direction of flow: an emitter validates and appends events, an append-only log stores them, and an aggregator computes board state from the log. Later modules (dispatch, approvals, disposition, traces, witness) all read or write the same event shape.

## 🧩 Parts

- **`schema.py`** — the boundary. Builds and validates events: slugs, a closed set of states and purposes, a capped delta, non-negative usage fields, and a content screen that refuses text shaped like a secret.
- **`bus.py`** — the emitter. Appends one event with the event id as the insert id, so a retry cannot double-write. On transport failure the event spools locally and the exit code says so.
- **`aggregate.py`** — reads a recent window and computes the board: latest state per source, counts, exceptions, staleness, blocked items. The math is a pure function, testable without the cloud.
- **`dispatch.py` / `approvals.py` / `disposition.py`** — routing decisions, durable approval checkpoints, and typed delivery outcomes, recorded as events.
- **`traces.py` / `witness.py` / `export.py`** — optional trace emission, claim-versus-trace checking, and log export.

## 🔁 Flow

Tool runs → event validated → appended to the log → aggregator queries → board state (JSON + text) → readers consume the board, not the raw log.
