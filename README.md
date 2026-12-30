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

## 🏗️ Architecture

Desks and scripts emit metadata-only events; every row passes the schema and secret screen before it reaches the BigQuery events table, and falls back to a local spool when the transport fails. Readers (aggregator, export, witness gate) work off that table.

```mermaid
flowchart LR
    subgraph emitters["Emitters"]
        CLI["scripts/emit.sh<br/>bus.emit()"]
        SIG["signals.py<br/>status · exception · meter · probe"]
        DR["scripts/dispatch_run.py<br/>dispatch.decide_route()"]
    end
    CLI --> SCH
    SIG --> CLI
    DR -->|"gate · draw_arm · brain pick"| ER["dispatch.emit_route()"]
    ER --> SCH
    SCH{"schema.build_event()<br/>validate + screen_text()"} -->|refused| X["dropped, exit 2"]
    SCH --> INS["bus.insert_event()<br/>token from get_token()"]
    INS -->|"insertAll"| BQ[("BigQuery<br/>BUS_PROJECT.BUS_DATASET.BUS_TABLE")]
    INS -->|transport fails| SP[("spool.jsonl<br/>BUS_SPOOL")]
    SP -->|"flush_spool() replay"| INS
    BQ --> AGG["aggregate.py<br/>scripts/aggregator_run.py"]
    AGG --> BOARD[("board-state.json<br/>board-state.txt")]
    BQ --> EXP["export.py<br/>watermark delta"]
    EXP --> EXF[("bus-export JSONL")]
    BQ --> WIT["witness.run_gate()<br/>scripts/claim_gate.py"]
    WIT -->|"resolve_bus · resolve_git<br/>resolve_provider · resolve_receipt"| VER["claim verdicts"]
    ER -.->|"optional, LANGFUSE_HOST"| TR["traces.span()<br/>OTLP/HTTP"]
```

- Emit path: `src/coordination_bus/bus.py`, `schema.py`, `signals.py`
- Dispatch: `src/coordination_bus/dispatch.py`, `scripts/dispatch_run.py`
- Readers: `src/coordination_bus/aggregate.py`, `export.py`, `witness.py`; wrappers in `scripts/`
- Optional tracing: `src/coordination_bus/traces.py`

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
