"""Does collection search find the dish a customer names? Scored against a fixed query set.

Two kinds of query, as in the app:
  present  the dish is in the collection. A hit is an expected title among the top k results.
           We also count "accepted": a top-k result that passes the app's own title test
           (`title_fits`), which is what decides whether the app would use it.
  absent   the dish is not in the collection. Any result the app would accept is a false accept:
           it would show a customer a different dish than the one they asked for.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from pantry_agent.core.ports import CollectionRecipe
from pantry_agent.core.recipe_writer import title_fits

Search = Callable[[str, int], "Sequence[CollectionRecipe] | None"]
KS = (1, 3, 5)


@dataclass(frozen=True)
class Query:
    query: str
    kind: str  # "exact", "reworded", "misspelt" (all present) or "absent"
    expect: tuple[str, ...] = ()  # titles that are right answers; empty for absent


@dataclass
class Scores:
    present: int = 0
    absent: int = 0
    found: dict[int, int] = field(default_factory=dict)  # k -> queries with an expected title
    accepted: dict[int, int] = field(default_factory=dict)  # k -> queries the app would answer
    reciprocal_rank: float = 0.0
    false_accepts: int = 0
    failed: int = 0  # searches that returned None (unavailable)
    by_kind: dict[str, tuple[int, int]] = field(default_factory=dict)  # kind -> (hit@3, total)
    misses: list[str] = field(default_factory=list)


def load(rows: Sequence[dict]) -> list[Query]:
    return [Query(r["query"], r["kind"], tuple(r.get("expect", ()))) for r in rows]


def score(search: Search, queries: Sequence[Query], k: int = max(KS)) -> Scores:
    out = Scores(found=dict.fromkeys(KS, 0), accepted=dict.fromkeys(KS, 0))
    for item in queries:
        results = search(item.query, k)
        if results is None:
            out.failed += 1
            results = []
        titles = [r.title for r in results]
        usable = [bool(title_fits(item.query, t)) for t in titles]
        if item.kind == "absent":
            out.absent += 1
            if any(usable):
                out.false_accepts += 1
                out.misses.append(f"FALSE ACCEPT {item.query!r} -> {titles[usable.index(True)]!r}")
            continue
        out.present += 1
        wanted = set(item.expect)
        rank = next((i + 1 for i, t in enumerate(titles) if t in wanted), None)
        for n in KS:
            out.found[n] += rank is not None and rank <= n
            out.accepted[n] += any(usable[:n])
        out.reciprocal_rank += 1 / rank if rank else 0.0
        hit, total = out.by_kind.get(item.kind, (0, 0))
        out.by_kind[item.kind] = (hit + (rank is not None and rank <= 3), total + 1)
        if rank is None or rank > 3:
            out.misses.append(f"MISS {item.query!r} (got {titles[:3]})")
    return out


def report(s: Scores) -> str:
    def pct(n: int, d: int) -> str:
        return f"{n / d:.0%}" if d else "n/a"

    lines = [f"present dishes: {s.present}, absent dishes: {s.absent}, search failures: {s.failed}"]
    for n in KS:
        lines.append(
            f"  top {n}: expected title found {pct(s.found[n], s.present)}, "
            f"app would accept a result {pct(s.accepted[n], s.present)}"
        )
    lines.append(
        f"  mean reciprocal rank: {s.reciprocal_rank / s.present:.2f}" if s.present else ""
    )
    lines.append(f"  false accepts on absent dishes: {s.false_accepts} of {s.absent}")
    for kind, (hit, total) in sorted(s.by_kind.items()):
        lines.append(f"  {kind}: top-3 found {hit} of {total}")
    return "\n".join([x for x in lines if x] + s.misses)
