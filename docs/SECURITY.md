# Security — coordination-bus

## 🎯 TL;DR

The schema is the security boundary: events are metadata only, the delta is length-capped, and there is no payload field for detail to leak through.

## 🛡️ Rules

- **No credentials in this repo.** Access tokens are fetched at call time from a local broker and are never stored here.
- **Content screening.** Event text is screened before writing; text shaped like a secret or private identifier is refused, not redacted after the fact.
- **Append-only.** Event ids are UUIDs and double as insert ids, so retries dedupe and history cannot be quietly rewritten.
- **Pointers, not payloads.** An event names where detail lives; the detail itself stays in its own home with its own access controls.
