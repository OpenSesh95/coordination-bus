"""Declared subagents + fallback routing — as DATA
(shortlist item 12; gemini-cli's declaration shape,
teardown C §4).

A routing target DECLARES itself: its name, the
capabilities it claims, its cost class, and its fallback
chain — an ordered list of other declared targets. The
router reads declarations; it does not hardcode who
falls back to whom.

The declaration set validates as a whole at load:
- a fallback naming an undeclared target refuses the set;
- a cycle in the fallback graph refuses the set (a cycle
  is a routing loop wearing a declaration's clothes);
- duplicate names refuse the set.

Resolution is then mechanical: given a target and the
set of already-failed targets, the next live one in its
chain — or None when the chain is exhausted, which the
caller surfaces rather than improvising around.
"""
from __future__ import annotations


class DeclarationError(ValueError):
    pass


class Declarations:
    def __init__(self, targets: list[dict]):
        self._targets: dict[str, dict] = {}
        for t in targets:
            name = t.get("name")
            if not name:
                raise DeclarationError("every target declares a name")
            if name in self._targets:
                raise DeclarationError(f"duplicate target name {name!r}")
            self._targets[name] = {
                "name": name,
                "capabilities": list(t.get("capabilities", [])),
                "cost_class": t.get("cost_class", "unknown"),
                "fallback": list(t.get("fallback", [])),
            }
        for t in self._targets.values():
            for fb in t["fallback"]:
                if fb not in self._targets:
                    raise DeclarationError(
                        f"{t['name']}: fallback {fb!r} is not a declared target")
        self._check_cycles()

    def _check_cycles(self) -> None:
        visiting, done = set(), set()

        def walk(name: str, path: list[str]) -> None:
            if name in visiting:
                raise DeclarationError(
                    f"fallback cycle: {' -> '.join(path + [name])}")
            if name in done:
                return
            visiting.add(name)
            for fb in self._targets[name]["fallback"]:
                walk(fb, path + [name])
            visiting.discard(name)
            done.add(name)

        for name in self._targets:
            walk(name, [])

    def get(self, name: str) -> dict:
        if name not in self._targets:
            raise DeclarationError(f"no declared target {name!r}")
        return self._targets[name]

    def capable(self, capability: str) -> list[str]:
        return [n for n, t in self._targets.items() if capability in t["capabilities"]]

    def resolve(self, name: str, failed: set[str]) -> str | None:
        """The target itself if live, else the next live
        target in its declared fallback chain, else None."""
        target = self.get(name)
        if name not in failed:
            return name
        for fb in target["fallback"]:
            resolved = self.resolve(fb, failed)
            if resolved is not None:
                return resolved
        return None
