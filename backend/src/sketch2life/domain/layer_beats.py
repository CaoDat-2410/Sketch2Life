"""The spoken sentences of one scene as beats, each knowing the fact it tells (FEAT-099 P5).

Pure code.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping, Sequence
from typing import Any

from sketch2life.domain.layer_scene import Beat


def _normal(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())


def scene_facts(learning: Mapping[str, Any], scene_index: int) -> list[Mapping[str, Any]]:
    """The facts a scene of a stored learning script teaches: its first and, if any, its second."""

    entry = next(
        (item for item in learning.get("scenes", ()) if item.get("scene_index") == scene_index), {}
    )
    told = (entry.get("fact_id"), entry.get("also_fact_id"))
    return [fact for fact in learning.get("facts", ()) if fact.get("id") in told]


def scene_beats(
    clauses: Sequence[tuple[str, int, int]], facts: Sequence[Mapping[str, Any]]
) -> tuple[Beat, ...]:
    """``clauses`` are ``(text, start_ms, end_ms)``; each fact goes to the one that says the most of
    its key terms (the first of equals). A sentence telling no fact is a beat without one.
    """

    if not clauses:
        return ()
    texts = [_normal(text) for text, _start, _end in clauses]
    told: dict[int, list[Mapping[str, Any]]] = {}
    for fact in facts:
        terms = [_normal(term) for term in fact.get("key_terms", ())]
        said = [sum(term in text for term in terms) for text in texts]
        told.setdefault(said.index(max(said)), []).append(fact)
    beats: list[Beat] = []
    for number, (text, start, end) in enumerate(clauses):
        if number not in told:
            beats.append(Beat(text, start, end))
        beats += [
            Beat(text, start, end, fact.get("kind"), fact.get("part"))
            for fact in told.get(number, ())
        ]
    return tuple(beats)


__all__ = ["scene_beats", "scene_facts"]
