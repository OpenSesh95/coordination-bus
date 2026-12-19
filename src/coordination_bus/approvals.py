"""Durable approvals — the approval as a checkpointed value.

The pattern (langgraph's checkpointer + interrupt, teardown
C §2b/§2c; RunState schema-versioning from the OpenAI Agents
teardown): a pending approval is not a chat message or a
runtime card — it is a VALUE IN CHECKPOINTED STATE. The run
suspends with the question attached; the checkpoint survives
process death; resuming records the decision on the same
checkpoint, so the question, the answer, and who answered
are one auditable record.

Construction:
- A saver PROTOCOL with pluggable backends (in-memory ·
  file) and one conformance shape both must pass.
- A versioned serde: every payload carries schema_version;
  known older versions migrate on load; an unknown version
  REFUSES loudly — never a best-effort parse.
- THE RATCHET IS REFUSED IN THE CONSTRUCTION: this module
  has no policy store and no code path that writes a
  decision anywhere except the thread's own checkpoint. A
  decision names its question by hash and applies to that
  one thread and that one question; it cannot be replayed
  onto another question, and nothing here can turn "yes,
  this time" into "yes, always". A standing widening is a
  separate, reviewable change at the gate — it is not an
  approval outcome this module can produce.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Protocol

SCHEMA_VERSION = "1.0"
_MIGRATIONS: dict[str, str] = {}  # from_version -> to_version, filled as the schema evolves


class ApprovalError(ValueError):
    pass


def _question_hash(question: str, options: list[str]) -> str:
    return hashlib.sha256(
        json.dumps({"q": question, "o": options}, sort_keys=True).encode()).hexdigest()[:16]


# ------------------------------------------------------------------ serde

def dumps_checkpoint(payload: dict) -> str:
    return json.dumps({"schema_version": SCHEMA_VERSION, "payload": payload},
                      sort_keys=True)


def loads_checkpoint(raw: str) -> dict:
    doc = json.loads(raw)
    version = doc.get("schema_version")
    if version == SCHEMA_VERSION:
        return doc["payload"]
    if version in _MIGRATIONS:
        raise ApprovalError(
            f"checkpoint schema {version} has a registered migration to "
            f"{_MIGRATIONS[version]} — run the migration, do not parse in place")
    raise ApprovalError(f"unknown checkpoint schema_version: {version!r} — refusing")


# ------------------------------------------------------------------ savers

class CheckpointSaver(Protocol):
    def put(self, thread_id: str, checkpoint: dict) -> None: ...
    def get(self, thread_id: str) -> dict | None: ...
    def list_threads(self) -> list[str]: ...


class InMemorySaver:
    def __init__(self):
        self._store: dict[str, str] = {}

    def put(self, thread_id: str, checkpoint: dict) -> None:
        self._store[thread_id] = dumps_checkpoint(checkpoint)

    def get(self, thread_id: str) -> dict | None:
        raw = self._store.get(thread_id)
        return loads_checkpoint(raw) if raw is not None else None

    def list_threads(self) -> list[str]:
        return sorted(self._store)


class FileSaver:
    """One JSON file per thread; writes are atomic replaces."""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, thread_id: str) -> Path:
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in thread_id)
        return self.root / f"{safe}.json"

    def put(self, thread_id: str, checkpoint: dict) -> None:
        path = self._path(thread_id)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(dumps_checkpoint(checkpoint))
        os.replace(tmp, path)

    def get(self, thread_id: str) -> dict | None:
        path = self._path(thread_id)
        return loads_checkpoint(path.read_text()) if path.exists() else None

    def list_threads(self) -> list[str]:
        return sorted(p.stem for p in self.root.glob("*.json"))


# ------------------------------------------------------------------ approvals

class ApprovalBook:
    """Suspend / resume over a saver. One pending approval per
    thread; a decision is final and single-use."""

    def __init__(self, saver: CheckpointSaver):
        self.saver = saver

    def request(self, thread_id: str, question: str, options: list[str],
                *, requested_by: str) -> dict:
        existing = self.saver.get(thread_id)
        if existing and existing.get("status") == "suspended":
            raise ApprovalError(f"thread {thread_id!r} already has a pending approval")
        checkpoint = {
            "thread_id": thread_id,
            "status": "suspended",
            "interrupt": {
                "kind": "approval",
                "question": question,
                "options": list(options),
                "question_hash": _question_hash(question, list(options)),
                "requested_by": requested_by,
                "requested_at": time.time(),
            },
            "decision": None,
        }
        self.saver.put(thread_id, checkpoint)
        return checkpoint

    def resume(self, thread_id: str, answer: str, *, answered_by: str,
               question_hash: str) -> dict:
        checkpoint = self.saver.get(thread_id)
        if checkpoint is None:
            raise ApprovalError(f"no checkpoint for thread {thread_id!r}")
        if checkpoint.get("status") != "suspended":
            raise ApprovalError(
                f"thread {thread_id!r} is {checkpoint.get('status')!r} — "
                "a decision is final and single-use")
        interrupt = checkpoint["interrupt"]
        if question_hash != interrupt["question_hash"]:
            raise ApprovalError(
                "the answer names a different question than the pending one — "
                "an approval cannot be replayed onto another question")
        if answer not in interrupt["options"]:
            raise ApprovalError(
                f"answer {answer!r} is not one of the pending options {interrupt['options']}")
        checkpoint["status"] = "decided"
        checkpoint["decision"] = {
            "answer": answer,
            "answered_by": answered_by,
            "answered_at": time.time(),
            "question_hash": question_hash,
            "scope": thread_id,  # the decision's whole scope: this thread, this question
        }
        self.saver.put(thread_id, checkpoint)
        return checkpoint

    def pending(self) -> list[dict]:
        out = []
        for thread_id in self.saver.list_threads():
            checkpoint = self.saver.get(thread_id)
            if checkpoint and checkpoint.get("status") == "suspended":
                out.append(checkpoint)
        return out
