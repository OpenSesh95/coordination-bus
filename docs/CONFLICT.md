# Conflict resolution — coordination-bus

Two divergent claims never auto-merge and never overwrite each other.

1. Both claims land with provenance headers (schemas/provenance-header.schema.json).
2. A conflict-queue row opens (schemas/conflict-queue.schema.json).
3. Steward ruling closes it with a `ruling_ref`; loser is superseded, not deleted.
4. Decision-class closures require the ruling reference on the row itself.

## Worked example
Worked example — divergent facts. Input: two seats assert different values for the same fact. Correct behavior: neither overwrites; both land as claims with provenance, a conflict-queue row opens, steward ruling supersedes one by receipt id. History is never edited in place.
