# coordination-bus

🎯 **TL;DR** — a metadata-only event bus for agent fleets: typed events, a secret screen at the door, spool-and-replay delivery, and a witness layer that checks claims against receipts. BigQuery-backed, zero payloads.

> Extracted from a running personal agent-infrastructure system; scrubbed, fresh history where noted. Published Dec 2026.

## What it does

- **Typed events** — every row carries desk, task, status, purpose, and stated token counts for meter rows; invalid shapes are refused loudly, never stored.
- **Secret screen** — free-text fields are scanned for credentials and personal data before insert; a refused row is dropped, not quarantined.
- **Spool + replay** — when the backend is unreachable, events spool to disk and replay in order; failures stay spooled.
- **Dispatch** — deterministic A/B draw with gated authority classes that never route to a model pick.
- **Witness** — claim checking against bus rows, git commits, and provider receipts.
- **Export** — watermark-delta export so consumers see each row once.

## Quick start

```bash
cp .env.example .env   # set BUS_PROJECT / BUS_DATASET / BUS_TABLE
PYTHONPATH=src python -m pytest -q
```

Configuration is environment-driven (`BUS_PROJECT`, `BUS_DATASET`, `BUS_TABLE`, token broker URL); nothing is hardcoded to a specific deployment.

## Layout

- `src/coordination_bus/` — schema, bus, dispatch, witness, export, traces
- `scripts/` — dispatch CLI, aggregator, claim gate, emit wrapper
- `tests/` — offline test suite (72 tests, network stubbed)
- `SCHEMA.md` — event schema and refusal rules

## License

Apache-2.0. See `LICENSE`.
