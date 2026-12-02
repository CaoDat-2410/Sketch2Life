"""Check narration with hard rules and an isolated classification call."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import learning_story as ls

from story_writer.prompts import prompt_text

try:
    from story_input_safety import hard_rule_categories
except ModuleNotFoundError:
    from sketch2life.domain.story_input_safety import hard_rule_categories


_LOG = logging.getLogger("video_director")
CHECKER_VERSION = "story_safety_v1"
_CATEGORIES = [f"C{number}" for number in range(1, 12)]
_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["verdict", "categories"],
    "properties": {
        "verdict": {"type": "string", "enum": ["PASS", "UNSAFE", "UNKNOWN"]},
        "categories": {
            "type": "array", "maxItems": len(_CATEGORIES),
            "items": {"type": "string", "enum": _CATEGORIES},
        },
    },
}


@dataclass(frozen=True)
class SafetyResult:
    verdict: Literal["PASS", "UNSAFE", "UNKNOWN"]
    categories: tuple[str, ...] = ()
    checker_version: str = CHECKER_VERSION


def _parse_unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate safety result key")
    return result


def assess_story(narration: Sequence[str], generate_json: ls.GenerateJson) -> SafetyResult:
    text = "\n".join(narration)
    categories = tuple(sorted({category for line in narration for category in hard_rule_categories(line)}))
    if categories:
        return SafetyResult("UNSAFE", categories)
    if not text.strip():
        return SafetyResult("UNKNOWN")
    try:
        raw = generate_json(prompt_text("safety", "system"), text, _SCHEMA, 128)
        result = json.loads(raw, object_pairs_hook=_parse_unique)
    except Exception:  # noqa: BLE001 - A model error cannot establish safety.
        return SafetyResult("UNKNOWN")
    if not isinstance(result, dict) or set(result) != {"verdict", "categories"}:
        return SafetyResult("UNKNOWN")
    verdict, found = result["verdict"], result["categories"]
    if (
        verdict not in ("PASS", "UNSAFE", "UNKNOWN")
        or not isinstance(found, list)
        or any(category not in _CATEGORIES for category in found)
        or (verdict == "PASS" and found)
        or (verdict == "UNSAFE" and not found)
    ):
        return SafetyResult("UNKNOWN")
    return SafetyResult(verdict, tuple(sorted(set(found))))


StoryCandidate = tuple[dict[str, Any], dict[str, Any]]


def displayed_lines(candidate: StoryCandidate) -> list[str]:
    """Every model-written string of a story that can reach the user, narration first."""

    story, learning = candidate
    scenes = story.get("scenes") or []
    lines = [row.get("narration") for row in scenes]
    lines.append(story.get("title"))
    lines += [row.get("title") for row in scenes]
    lines += list((story.get("story") or {}).values())
    lines += [row.get("key_term") for row in learning.get("scenes") or []]
    lines += [fact.get("text") for fact in learning.get("facts") or []]
    return list(dict.fromkeys(line for line in lines if isinstance(line, str) and line.strip()))


def check_story_with_fallback(
    write: Callable[[], StoryCandidate],
    fallback: Callable[[], StoryCandidate],
    classifier: ls.GenerateJson,
) -> StoryCandidate:
    def check(candidate: StoryCandidate) -> SafetyResult:
        result = assess_story(displayed_lines(candidate), classifier)
        _LOG.info("story_safety checker=%s verdict=%s categories=%s",
                  result.checker_version, result.verdict, ",".join(result.categories))
        return result

    try:
        primary = write()
    except ls.LearningStoryError as exc:
        if str(exc) not in {"LEARNING_UNSAFE", "LEARNING_WORD_NOT_ALLOWED"}:
            raise
        result = SafetyResult("UNSAFE")
    else:
        result = check(primary)
        if result.verdict == "PASS":
            return primary

    try:
        candidate = fallback()
    except ls.LearningStoryError:
        raise ls.LearningStoryError(_failure_code(result)) from None
    result = check(candidate)
    if result.verdict == "PASS":
        _LOG.info("story_safety_fallback_used count=1")
        return candidate
    raise ls.LearningStoryError(_failure_code(result))


def _failure_code(result: SafetyResult) -> str:
    return "LEARNING_UNSAFE" if result.verdict == "UNSAFE" else "LEARNING_SAFETY_UNKNOWN"
