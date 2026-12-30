# Freshness — coordination-bus

Liveness expires. A claim without a dated reading is UNMEASURED, not true.

| Surface | TTL | Stale behavior |
|---|---|---|
| Live signal (urgent/action-changing) | 5 min | label UNVERIFIED/STALE + last-read time; do not alarm |
| Provider/account liveness | 24 h | re-read or label UNMEASURED |
| Price/config tables | 7 d | flag drift; verify exact ids, exclude tail matches |
| Prompt pins | per change | manifest pin mismatch fails bootstrap |

## Worked example
Worked example — bad night rollback. Input: a promotion at 02:00 breaks the morning run. Correct behavior: one rollback command by receipt id, golden evals re-run, counts printed, incident row appended. No hand-editing state to 'fix' it.

Rule of record: a handoff, monitor note, memory entry, or earlier estimate is
never sufficient evidence for an urgent alert. Fresh source + timestamp, printed.
