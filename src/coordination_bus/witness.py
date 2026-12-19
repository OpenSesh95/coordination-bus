"""The Witness Spine, step 1 — the claim-vs-trace gate.

His order (2026-11-24, via CoS): every desk claim of
completion / liveness / shipment must cite its trace, and
the gate checks claim against trace MECHANICALLY — no
model in this layer, deterministic only. The provenance-
block discipline becomes code (the Halluci-Action finding:
a claim whose trace does not exist, or contradicts it, is
the failure this gate exists to catch).

A CLAIM is a bus row: purpose="ops", task="claim-<slug>",
state="completed", delta = the claim statement, and the
pointer carries the typed trace reference:
  bus:<event_id>            a row on this table
  git:<owner/repo>@<sha>   a commit in a repo
  receipt:<path>            a receipt file in the workspace
  provider:<name>:<ref>     a provider-side record

The gate reads claim rows, resolves each trace, and prints
one verdict per claim:
  MATCH        the trace exists and agrees with the claim
  NO-TRACE     the trace cannot be found (or no checker
               exists for its kind — stated, never faked)
  CONTRADICTED the trace exists and disagrees (e.g. the
               cited row's state is not the claimed one)

The gate's own run is metered on the bus like everything
else (a meter row: zero model tokens — the layer is
deterministic — plus its wall time as the latency).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request

from .bus import get_token, insert_event, spool, stamp_ingest, \
    _proxies
from .schema import build_event

CLAIM_PREFIX = "claim-"
TRACE_KINDS = ("bus", "git", "receipt", "provider")


def parse_trace(pointer: str) -> tuple[str, str] | None:
    """'bus:abc' -> ('bus', 'abc'). Anything else -> None."""
    if not pointer or ":" not in pointer:
        return None
    kind, ref = pointer.split(":", 1)
    if kind not in TRACE_KINDS or not ref:
        return None
    return kind, ref


def _bq(token: str, sql: str) -> list[dict]:
    url = ("https://bigquery.googleapis.com/bigquery/v2/"
           "projects/your-gcp-project/queries")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler(_proxies()))
    req = urllib.request.Request(
        url, data=json.dumps({"query": sql,
                              "useLegacySql": False}).encode(),
        headers={"Authorization": f"Bearer {token}",
                 "Content-Type": "application/json"})
    with opener.open(req, timeout=60) as r:
        resp = json.loads(r.read())
    fields = [f["name"] for f in resp["schema"]["fields"]]
    return [dict(zip(fields, [c.get("v") for c in row["f"]]))
            for row in resp.get("rows", [])]


def resolve_bus(token: str, event_id: str) -> dict | None:
    rows = _bq(token,
               "SELECT event_id, desk, task, state, "
               "CAST(ts AS STRING) AS ts FROM "
               "`your-gcp-project.coordination_bus.events` "
               f"WHERE event_id = '{event_id}' LIMIT 1")
    return rows[0] if rows else None


# Provider checker registry (I&A co-design, 2026-11-24):
# registration order Cloudflare -> notebook -> Plaid. Every
# entry names the claim classes it resolves, its read
# surface, and its failure print. An unbuilt checker prints
# NO-TRACE with its reason — never a guess.
def _cloudflare_zone(domain: str) -> str | None:
    """Zone state by domain, via the Cloudflare connector
    (deterministic API read). Returns the zone status,
    'absent', or None when the read itself failed."""
    import subprocess
    import tempfile
    cf = os.path.expanduser(
        "~/.config/coordination-bus/cloudflare/"
        "bin/cf.py")
    try:
        with tempfile.NamedTemporaryFile(
                "w", suffix=".json", delete=False) as f:
            f.write("{}")
            body = f.name
        out = subprocess.run(
            ["python3", cf, "call", "GET",
             f"/zones?name={domain}", body],
            capture_output=True, text=True, timeout=60)
        data = json.loads(out.stdout)
        zones = (data.get("payload") or {}).get("result") or []
        if not zones:
            return "absent"
        return zones[0].get("status")
    except Exception:
        return None


PROVIDER_CHECKERS = {
    "cloudflare": {
        "classes": "zone state by domain "
                   "(provider:cloudflare:zone:<domain>)",
        "surface": "Cloudflare API via the connector",
        "built": True,
    },
    "notebooklm": {
        "classes": "notebook source counts",
        "surface": "browser-shaped read (NotebookLM)",
        "built": False,
        "reason": "checker registered; its read path is "
                  "browser-shaped and unbuilt — a failed or "
                  "unbuilt read prints NO-TRACE, never a guess",
    },
    "plaid": {
        "classes": "balances / account states",
        "surface": "Plaid connector read",
        "built": False,
        "reason": "checker registered; classes land when "
                  "the checker builds (third in order)",
    },
}


def resolve_provider(name: str, ref: str) -> dict:
    """-> {verdict, detail} for a provider trace."""
    entry = PROVIDER_CHECKERS.get(name)
    if entry is None:
        return {"verdict": "NO-TRACE",
                "detail": f"no checker registered for "
                          f"provider '{name}' (stated, "
                          f"never faked)"}
    if not entry["built"]:
        return {"verdict": "NO-TRACE",
                "detail": entry["reason"]}
    if name == "cloudflare":
        if not ref.startswith("zone:"):
            return {"verdict": "NO-TRACE",
                    "detail": "cloudflare checker resolves "
                              "zone:<domain> refs only "
                              "(its registered class)"}
        status = _cloudflare_zone(ref[5:])
        if status is None:
            return {"verdict": "NO-TRACE",
                    "detail": "cloudflare read failed "
                              "(checker surface unreachable)"}
        if status == "absent":
            return {"verdict": "NO-TRACE",
                    "detail": f"no zone for {ref[5:]}"}
        if status == "active":
            return {"verdict": "MATCH",
                    "detail": f"zone {ref[5:]} is active"}
        return {"verdict": "CONTRADICTED",
                "detail": f"zone {ref[5:]} status is "
                          f"{status}, not active"}
    return {"verdict": "NO-TRACE",
            "detail": f"checker for '{name}' unbuilt"}


def resolve_git(ref: str) -> bool | None:
    """ref = owner/repo@sha. Uses the GitHub App helper when
    importable; None = no checker available in this env."""
    try:
        sys.path.insert(0, os.path.expanduser(
            "~/.config/coordination-bus/github-app/bin"))
        import github_app
        conf = github_app.load_conf()
        token, _ = github_app.installation_token(conf)
        repo, sha = ref.split("@", 1)
        status, _body = github_app.call(
            "GET", f"/repos/{repo}/commits/{sha}", token, None)
        return status == 200
    except Exception:
        return None


def resolve_receipt(ref: str) -> bool:
    path = os.path.expanduser(ref)
    return os.path.isfile(path) and os.path.getsize(path) > 0


STALE_WINDOW_S = 24 * 3600  # Claims rule 1, mechanical:
# a trace older than the claim by more than the window
# cannot support a present-state claim.


def _ts_seconds(ts: str | None) -> float | None:
    if not ts:
        return None
    from datetime import datetime, timezone
    s = str(ts).replace(" UTC", "+00:00").replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(s).timestamp()
    except Exception:
        return None


def check_claim(token: str, claim: dict,
                resolvers: dict | None = None) -> dict:
    """One claim row -> {verdict, trace_kind, detail}.
    Resolvers are injectable for tests. Verdict vocabulary
    (I&A, closed + severity-ordered): CONTRADICTED > STALE
    > NO-TRACE > MATCH."""
    parsed = parse_trace(claim.get("pointer") or "")
    if parsed is None:
        return {"verdict": "NO-TRACE", "trace_kind": None,
                "detail": "the claim cites no typed trace "
                          "(pointer must be bus:/git:/receipt:/"
                          "provider:)"}
    kind, ref = parsed
    r = resolvers or {}
    if kind == "bus":
        row = (r.get("bus") or (lambda t, e: resolve_bus(t, e)))(
            token, ref)
        if row is None:
            return {"verdict": "NO-TRACE", "trace_kind": kind,
                    "detail": f"no bus row with event_id {ref}"}
        if row["state"] != claim["state"]:
            return {"verdict": "CONTRADICTED",
                    "trace_kind": kind,
                    "detail": f"the cited row's state is "
                              f"{row['state']}, the claim "
                              f"states {claim['state']}"}
        claim_ts = _ts_seconds(claim.get("ts"))
        trace_ts = _ts_seconds(row.get("ts"))
        if claim_ts is not None and trace_ts is not None \
                and claim_ts - trace_ts > STALE_WINDOW_S:
            return {"verdict": "STALE", "trace_kind": kind,
                    "detail": f"the trace predates the claim "
                              f"by more than the 24h window "
                              f"— liveness expires (rule 1)"}
        return {"verdict": "MATCH", "trace_kind": kind,
                "detail": f"bus row {ref} agrees "
                          f"({row['desk']}/{row['task']})"}
    if kind == "git":
        ok = (r.get("git") or resolve_git)(ref)
        if ok is None:
            return {"verdict": "NO-TRACE", "trace_kind": kind,
                    "detail": "no git checker available in "
                              "this environment (stated, "
                              "never faked)"}
        return {"verdict": "MATCH" if ok else "NO-TRACE",
                "trace_kind": kind,
                "detail": f"commit {ref} "
                          f"{'exists' if ok else 'not found'}"}
    if kind == "receipt":
        ok = (r.get("receipt") or resolve_receipt)(ref)
        return {"verdict": "MATCH" if ok else "NO-TRACE",
                "trace_kind": kind,
                "detail": f"receipt {ref} "
                          f"{'present' if ok else 'absent'}"}
    name, _, pref = ref.partition(":")
    v = (r.get("provider") or resolve_provider)(name, pref)
    return {"verdict": v["verdict"], "trace_kind": kind,
            "detail": v["detail"]}


def fetch_claims(token: str, hours: int = 24) -> list[dict]:
    # purpose='claim' is the contract shape (I&A co-design);
    # the legacy task-prefix rows stay valid history and are
    # read alongside until they age out of the window.
    return _bq(token,
               "SELECT event_id, desk, task, state, delta, "
               "pointer, CAST(ts AS STRING) AS ts FROM "
               "`your-gcp-project.coordination_bus.events` "
               f"WHERE (purpose = 'claim' OR "
               f"task LIKE '{CLAIM_PREFIX}%') AND "
               f"ts >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), "
               f"INTERVAL {hours} HOUR) ORDER BY ts")


def run_gate(hours: int = 24, token: str | None = None,
             resolvers: dict | None = None,
             emit: bool = True) -> dict:
    started = time.monotonic()
    token = token or get_token()
    claims = fetch_claims(token, hours)
    verdicts = []
    for claim in claims:
        v = check_claim(token, claim, resolvers)
        verdicts.append({**v, "desk": claim["desk"],
                         "task": claim["task"],
                         "claim_event": claim["event_id"]})
    counts = {"MATCH": 0, "NO-TRACE": 0, "STALE": 0,
              "CONTRADICTED": 0}
    for v in verdicts:
        counts[v["verdict"]] += 1
    severity = {"CONTRADICTED": 0, "STALE": 1, "NO-TRACE": 2,
                "MATCH": 3}
    verdicts.sort(key=lambda v: severity[v["verdict"]])
    wall_ms = int((time.monotonic() - started) * 1000)
    if emit:
        row = build_event(
            "coordination-bus", "witness-gate-run", "completed",
            purpose="meter", tokens_in=0, tokens_out=0,
            latency_ms=wall_ms,
            delta=(f"witness gate: {len(verdicts)} claims · "
                   f"{counts['MATCH']} match · "
                   f"{counts['NO-TRACE']} no-trace · "
                   f"{counts['STALE']} stale · "
                   f"{counts['CONTRADICTED']} contradicted "
                   f"(deterministic layer, 0 model tokens)")[:200])
        try:
            insert_event(token, stamp_ingest(row))
        except Exception:
            spool(row)
    return {"claims": len(verdicts), "counts": counts,
            "verdicts": verdicts, "wall_ms": wall_ms}


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    hours = int(argv[argv.index("--hours") + 1]) \
        if "--hours" in argv else 24
    out = run_gate(hours=hours)
    for v in out["verdicts"]:
        print(f"{v['verdict']:<12} {v['desk']}/{v['task']} — "
              f"{v['detail']}")
    print(f"== witness gate: {out['claims']} claims · "
          f"{out['counts']['MATCH']} MATCH · "
          f"{out['counts']['NO-TRACE']} NO-TRACE · "
          f"{out['counts']['STALE']} STALE · "
          f"{out['counts']['CONTRADICTED']} CONTRADICTED · "
          f"{out['wall_ms']} ms ==")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
