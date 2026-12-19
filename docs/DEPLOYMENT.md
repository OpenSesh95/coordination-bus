# Deployment — coordination-bus

## 🎯 TL;DR

Nothing here is a hosted service. The package installs with `pip install -e .` and runs where it is invoked.

## 🧩 Placement

- **Emitter** — runs inside or beside each tool that records events.
- **Aggregator** — runs on a schedule on an always-on worker; the same command runs on demand anywhere with log access. The output directory is its single argument.
- **Event log** — a BigQuery dataset and table provisioned outside this repo. The bus never creates its own store.

## ⚙️ Configuration

Environment variables only; `.env.example` lists every variable the code reads, with defaults.
