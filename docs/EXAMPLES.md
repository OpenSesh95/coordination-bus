# Worked examples — coordination-bus

Real operating patterns (sanitized; no secrets, PII, or employer code).
Each example: input, correct behavior, receipt shape.

## 1. Category pattern
Worked example — bad night rollback. Input: a promotion at 02:00 breaks the morning run. Correct behavior: one rollback command by receipt id, golden evals re-run, counts printed, incident row appended. No hand-editing state to 'fix' it.

## 2. Proof-or-stall report
Input: a commissioned task finishes. Correct: report proof (counts, hashes,
read-back) or STALLED with blocker + age. A relay is not movement;
commissioning is not execution. Zeros are printed, not omitted.

## 3. Verifier-never-builder
Input: author asks to self-approve. Correct: refuse; route to a verifier that
did not build it. Verdict record names builder, verifier, evidence, date.

## 4. Nightly distillation write-back
Input: the day's raw output. Correct: bronze to the raw archive with provenance header;
silver only on verifier + freshness + conflict pass; gold owner-only.
Rollback = revert promotion by receipt id, re-run goldens, print counts.
