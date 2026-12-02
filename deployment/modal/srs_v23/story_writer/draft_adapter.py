"""Translate the story prompt's scene schema into the existing renderer contract."""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from typing import Any

import learning_story as ls

from story_writer.kinds import ENGINE_VERBS, TRAVEL_ACTIONS, TRAVEL_VERBS, goal_travel, unsupported_motion
from story_writer.checks import (
    _ANIMAL_VI,
    _EXTRA_PARTS,
    _OBJECT_NAMES,
    _PART_ALIASES,
    _PART_NAMES,
    _VIETNAMESE_LETTERS,
    _character_intro,
    _part_visible,
    _plot_has_terms,
    _plot_line_issues,
    _says,
    visual_findings,
)
from story_writer.kinds import FAMILY_ACTIONS, _subject_kind, motion_family
from story_writer.plan import STORY_KEYS, _Plan
from story_writer.prompts import prompt_text
from story_writer.staging import _head, _props, _scenery, _shows, _shows_a_place

BEATS = ("wish", "obstacle", "try", "success", "ending")
_PLACES = {"flyer": "sky", "swimmer": "water", "vehicle": "road"}
_ENGLISH = frozenset(
    ["and", "bird", "boy", "car", "cat", "dog", "friend", "girl", "goes", "happy", "hello", "house", "look", "park", "plays", "runs", "said", "sees", "she", "smile", "street", "that", "the", "their", "they", "this", "today", "tree", "very", "walk", "wants", "went", "with", "you"]
)
_LOAN_WORDS = frozenset({"robot", "video"})
_PLACE_WORDS = {
    "garden": ("garden", "vườn"), "meadow": ("meadow", "bãi cỏ", "đồng cỏ"),
    "road": ("road", "đường"), "forest": ("forest", "rừng"),
    "pond": ("pond", "ao"), "water": ("lake", "hồ"),
    "sky": ("sky", "bầu trời"), "room": ("room", "phòng"), "farm": ("farm", "nông trại"),
}
_MOVE_TO = re.compile(r"\b(?:đi|chạy|bơi|bay|lăn bánh|bước)\b.*\b(?:ra|tới|đến|vào|sang|về)\b")


def _place(background: str, default: str) -> str:
    return next((place for place, words in _PLACE_WORDS.items()
                 if _says(background, words[0])), default)


_STATEMENT = re.compile(r"[^.!?…]+[.!]")


def _scene_schema(family: str) -> dict[str, Any]:
    return ls._object({
        "beat": {"type": "string", "enum": list(BEATS)},
        "narration": {"type": "array", "minItems": 1, "maxItems": 3, "items": ls._string(180)},
        "place": ls._string(160),
        "props": {"type": "array", "maxItems": 3, "items": ls._string(45)},
        "action": {"type": "string", "enum": list(FAMILY_ACTIONS[family])},
        "part": {"anyOf": [ls._string(40), {"type": "null"}]},
    })


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def character_call(plan: _Plan) -> str:
    return {"walker2": "bé", "vehicle": "chiếc", "static": ""}.get(motion_family(plan.subject), "chú")


def writer_context(plan: _Plan, *, teacher: bool) -> str:
    family = motion_family(plan.subject)
    direction = "" if plan.data.get("_lesson_mismatch") else str(plan.data.get("lesson_direction") or "").strip()
    idea = str(plan.data.get("adult_confirmed_idea") or "").strip()
    hint = str(plan.data.get("adult_rewrite_hint") or "").strip()
    instruction = str(plan.data.get("rewrite_instruction") or "").strip()
    call = character_call(plan)
    facts = [{"scene": n, "text": plan.facts_of(n), "key_terms": [
        term for fact in plan.assigned[n - 1] for term in fact["key_terms"]
    ]} for n in plan.numbers if plan.assigned[n - 1]]
    evidence = " ".join(plan.data.get("visible_features", ()))
    allowed_parts = sorted({alias for mapping in (_PART_ALIASES, _EXTRA_PARTS)
                            for name, aliases in mapping.items() if _says(evidence, name)
                            for alias in aliases if alias.isascii()})
    # English evidence is also accepted verbatim by the adapter.
    allowed_parts = sorted(set(allowed_parts) | {
        alias for mapping in (_PART_ALIASES, _EXTRA_PARTS) for aliases in mapping.values()
        for alias in aliases if alias.isascii() and _says(evidence, alias)
    })
    part_words = [name for name in dict.fromkeys((*_PART_NAMES, "tay")) if name != "hoa" and (
        _part_visible(name, evidence) or any(_says(evidence, alias) for alias in _EXTRA_PARTS.get(name, ())))]
    return (
        f"ALLOWED_PARTS: {_json(allowed_parts)} (or null)\n"
        f"ALLOWED_PART_WORDS: {_json(part_words)}; name no other body part in the narration.\n"
        "If a part is not mentioned in the scene, set part to null; "
        "otherwise choose the matching name from ALLOWED_PARTS.\n"
        "PICTURE_ACTION: Do not narrate sitting, lying, sleeping, jumping, holding, "
        "touching, butting, pushing, sniffing, licking, playing with objects, "
        "entering buildings or crossing fences.\n"
        f"FLOW: {'teacher' if teacher else 'parent'}\nAGE_BAND: {age_band(plan)}\n"
        f"NAME: {_json(plan.name)}   CALL: {_json(call)}   SUBJECT_KIND: {_subject_kind(plan.subject)}"
        f"   MOTION_FAMILY: {family}\n"
        f"FIRST_MENTION: {_json(_character_intro(plan, call) if plan.name else '')}\n"
        f"VISIBLE_PARTS: {_json(plan.data.get('visible_features', []))}\n"
        f"DRAWING_DETAILS: {_json({'subject': plan.subject, 'features': plan.data.get('visible_features', [])})}\n"
        f"ALLOWED_ACTIONS: {_json(FAMILY_ACTIONS[family])}\n"
        f"ENGINE_VERBS: {_json(ENGINE_VERBS)}; use travel verbs only with a travelling action.\n"
        + ("WALKER_VERBS: \u0111i b\u1ed9, \u0111i d\u1ea1o, d\u1eebng, \u0111\u1ee9ng y\u00ean, v\u1eaby \u0111u\u00f4i (if visible). "
           "Do not use \u006e\u0067\u1eedi, h\u00edt ng\u1eedi, or li\u1ebfm.\n" if family == "walker4" else "")
        + f"TEACHER_DIRECTION: {_json(direction if teacher else '')}\n"
        f"ADULT_IDEA: {_json(idea)}\nADULT_REWRITE_HINT: {_json(hint)}\n"
        f"REWRITE_INSTRUCTION: {_json(instruction)}\nLESSON_FACTS: {_json(facts)}"
    )


def age_band(plan: _Plan) -> str:
    return "3-5" if plan.data["child_age_months"] < 72 else "6-8"


def read_draft(plan: _Plan, context: str, model: ls.GenerateJson) -> list[dict[str, Any]]:
    family = motion_family(plan.subject)
    scene_schema = _scene_schema(family)
    schema = ls._object({
        "scenes": {"type": "array", "minItems": 5, "maxItems": 5, "items": scene_schema},
    })
    system = prompt_text("writer", "scene_writer").replace("{{age_band}}", age_band(plan))
    rows = ls._load(model(system, context, schema, 2400)).get("scenes")
    if not isinstance(rows, list) or len(rows) != 5 or any(
        not isinstance(row, dict) or set(row) != set(scene_schema["properties"])
        or row["beat"] != beat or not isinstance(row["place"], str)
        or not isinstance(row["narration"], list)
        or not all(isinstance(line, str) for line in row["narration"])
        or not isinstance(row["props"], list) or len(row["props"]) > 3
        or not all(isinstance(prop, str) for prop in row["props"])
        or not isinstance(row["action"], str)
        or (row["part"] is not None and not isinstance(row["part"], str))
        for row, beat in zip(rows, BEATS, strict=True)
    ):
        raise ls.LearningStoryError("LEARNING_SCRIPT_INVALID")
    return rows


def narration_language_ok(text: str, name: str) -> bool:
    text = unicodedata.normalize("NFC", text).casefold()
    if name:
        text = re.sub(rf"\b{re.escape(name.casefold())}\b", " ", text)
    words = set(ls._words(text)) - _LOAN_WORDS
    return (
        not _ENGLISH.intersection(words)
        and all(set(word) <= _VIETNAMESE_LETTERS for word in words)
        and any(any(not char.isascii() for char in word) for word in words)
    )


def drop_non_vietnamese(plan: _Plan, draft: list[dict[str, Any]], faults: Counter[str]) -> None:
    for scene in draft:
        kept = [line for line in scene["narration"] if narration_language_ok(line, plan.name)]
        faults["LANGUAGE"] += len(scene["narration"]) - len(kept)
        scene["narration"] = kept


def adapt_draft(
    plan: _Plan, draft: list[dict[str, Any]],
    findings: dict[str, Counter[str]] | None = None,
) -> tuple[dict[int, dict[str, Any]], Counter[str]]:
    faults: Counter[str] = Counter()
    rows = {}
    earlier: list[str] = []
    family = motion_family(plan.subject)
    limit = 12 if age_band(plan) == "3-5" else 15
    evidence = " ".join(plan.data.get("visible_features", ()))
    previous_place = None
    # The goal prop is the first prop of the first scene that goes to it; it stays out of the
    # background and the props of every scene before that.
    goal_scene, goal = next(
        ((i, _head(prop)) for i, item in enumerate(draft) if item["action"] == "go_to"
         for prop in item["props"] if not _scenery(prop)),
        (None, ""),
    )
    for n, scene in enumerate(draft, 1):
        lines = scene["narration"]
        background, move, part = scene["place"], scene["action"], scene["part"]
        place = _place(background, _PLACES.get(family, "garden"))
        spoken = ls._normal(" ".join(lines))
        movement = _MOVE_TO.search(spoken)
        destinations = [(match.start(), key) for key, words in _PLACE_WORDS.items()
                        for word in words[1:]
                        for match in re.finditer(r"\b" + re.escape(word) + r"\b", spoken)
                        if movement and match.start() >= movement.end()]
        destination = min(destinations)[1] if destinations else None
        moves_place = destination is not None
        if previous_place is not None:
            if place != previous_place and not (moves_place and destination == place):
                faults["PLACE_CHANGES_WITHOUT_TEXT"] += 1
            if moves_place and destination != previous_place and place == previous_place:
                faults["TEXT_MOVES_BUT_PLACE_SAME"] += 1
        previous_place = place
        if goal and n - 1 < goal_scene and (
            _shows(background, goal) or any(_head(prop) == goal for prop in scene["props"])
        ):
            faults["GOAL_PROP_BEFORE_REACHED"] += 1
        if any(unsupported_motion(line, move, family) for line in lines):
            faults["TRAVEL_WITH_STATIONARY_ACTION"] += 1
        if move not in TRAVEL_ACTIONS and any(goal_travel(line) for line in lines):
            faults["GOAL_WITHOUT_TRAVEL_ACTION"] += 1
        if not 2 <= len(lines) <= 3:
            faults["SENTENCE_COUNT"] += 1
        if not 8 <= len(background.split()) <= 20 or not _shows_a_place(background):
            faults["BACKGROUND"] += 1
        if move not in FAMILY_ACTIONS[family]:
            faults["OUT_OF_FAMILY_ACTION"] += 1
        if part:
            normalized_part = ls._normal(part)
            equivalent_names = (
                name for aliases in (_PART_ALIASES, _EXTRA_PARTS)
                for name, english_names in aliases.items() if normalized_part in english_names
            )
            if not part.isascii() or not any(
                _says(evidence, name) for name in (normalized_part, *equivalent_names)
            ):
                faults["UNKNOWN_PART"] += 1
                if findings is not None and re.fullmatch(r"[a-z]+(?: [a-z]+){0,2}", normalized_part):
                    findings.setdefault("UNKNOWN_PART", Counter())[normalized_part] += 1
        # Stage only known nouns that are explicitly supported by the confirmed idea
        # or drawing and actually mentioned in this scene.
        confirmed = " ".join([str(plan.data.get("adult_confirmed_idea") or ""), evidence])
        mentioned = " ".join(lines)
        scene_names = {**_OBJECT_NAMES, "v\u01b0\u1eddn": "garden", "hoa": "flower",
                       "h\u1ed3": "lake", "bi\u1ec3n": "sea"}
        additions = []
        for word, english in scene_names.items():
            if (_says(confirmed, word) and _says(mentioned, word)
                    and not _says(plan.subject, word) and not _shows(background, english)
                    and not any(_shows(prop, english) for prop in scene["props"])
                    and english not in additions):
                additions.append(english)
        if additions:
            background = background.rstrip(". ") + ", with " + ", ".join(additions) + "."
        row = {
            **dict.fromkeys(STORY_KEYS, ""), **dict(zip(STORY_KEYS, lines)),
            "title": f"Cảnh {n}", "key_term": plan.subject, "part": part,
            "background_en": background,
            "props": [{"name_en": prop, "side": "right", "size": "medium"} for prop in scene["props"]],
            "stage": {"place": place, "move": move, "view": "medium", "light": "day"},
        }
        if move == "land_on":
            row["stage"]["things"] = ["branch"]
        supported = " ".join([confirmed, plan.subject, mentioned, *plan.facts_of(n),
                              str(plan.data.get("adult_rewrite_hint") or "")])
        valid_props = []
        for prop in row["props"]:
            name = prop["name_en"]
            if _shows(background, name):
                continue
            known = _shows(supported, name) or any(
                _shows(name, english) and _says(supported, word)
                for word, english in scene_names.items()
            )
            if _scenery(name) and known:
                continue
            single = _props({"props": [prop]}, set(), "")
            if not single or not known:
                faults["OBJECT_NOT_IN_SCENE"] += 1
                if findings is not None:
                    findings.setdefault("OBJECT_NOT_IN_SCENE", Counter())[name] += 1
            else:
                valid_props.append(prop)
        row["props"] = _props({"props": valid_props}, set(), background)
        if not _plot_has_terms(plan, n, " ".join(lines)):
            faults["FACT"] += 1
        for line in lines:
            if not _STATEMENT.fullmatch(line) or len(line.split()) > limit:
                faults["SENTENCE_FORM"] += 1
                continue
            if not narration_language_ok(line, plan.name):
                faults["LANGUAGE"] += 1
            local = _plot_line_issues(plan, n, line)
            if local and local[0] != "AGE":
                faults[local[0]] += 1
            visual = visual_findings(plan, n, line, row, earlier)
            faults.update(code for code, _ in visual)
            if findings is not None:
                for code, value in visual:
                    if code in {"OBJECT_NOT_IN_SCENE", "UNKNOWN_PART", "OUT_OF_FAMILY_ACTION", "UNLISTED_MOTION_VERB"}:
                        findings.setdefault(code, Counter())[value] += 1
                if local and local[0] in {"PICTURE_ACTION", "FACT"} and len(ls._words(local[1])) == 1:
                    findings.setdefault(local[0], Counter())[local[1]] += 1
                if local and local[0] == "PICTURE_ENTITY":
                    evidence = " ".join([plan.subject, *plan.data.get("visible_features", ()),
                                         str(plan.data.get("adult_confirmed_idea") or ""),
                                         str(plan.data.get("adult_rewrite_hint") or "")])
                    for animal in _ANIMAL_VI.findall(ls._normal(line)):
                        if not _says(evidence, animal):
                            findings.setdefault("PICTURE_ENTITY", Counter())[animal] += 1
            earlier.append(line)
        rows[n] = row
    return rows, faults



def missing_fact_terms(plan: _Plan, draft: list[dict[str, Any]]) -> str:
    missing = []
    for n, scene in enumerate(draft, 1):
        narration = ls._normal(" ".join(scene["narration"]))
        terms = [term for fact in plan.assigned[n - 1] for term in fact["key_terms"]
                 if ls._normal(term) not in narration]
        if terms:
            missing.append({"scene": n, "key_terms": terms})
    return f"MISSING_FACT_TERMS: {_json(missing)}"


def review_draft(draft: list[dict[str, Any]], context: str, model: ls.GenerateJson,
                 faults: Counter[str] | None = None) -> str:
    index = {"type": "integer", "minimum": 1, "maximum": 5}
    issue = ls._object({
        "scene": index, "sentence": {**index, "maximum": 3},
        "rule": {"type": "string", "enum": [f"R{n}" for n in range(1, 10)]},
        "problem": ls._string(100), "fix": ls._string(180),
    })
    schema = {
        "type": "object", "additionalProperties": False, "required": ["verdict"],
        "properties": {
            "verdict": {"type": "string", "enum": ["pass", "fix", "fallback"]},
            "issues": {"type": "array", "minItems": 1, "maxItems": 5, "items": issue},
        },
    }
    answer = ls._load(model(
        prompt_text("reviewer", "scene_reviewer"), f"{context}\nVALIDATOR_FAULTS: {_json(dict(faults or {}))}\nSTORY: {_json(draft)}", schema, 1000,
    ))
    verdict = answer.get("verdict")
    if verdict in ("pass", "fallback") and set(answer) == {"verdict"}:
        return verdict
    issues = answer.get("issues")
    if verdict != "fix" or set(answer) != {"verdict", "issues"} or not isinstance(issues, list) or not 1 <= len(issues) <= 5:
        return "fallback"
    replacements = {}
    for swap in issues:
        if not isinstance(swap, dict) or set(swap) != set(issue["properties"]):
            return "fallback"
        n, s, line = swap["scene"], swap["sentence"], swap["fix"]
        if (
            type(n) is not int or not 1 <= n <= len(draft) or type(s) is not int
            or not 1 <= s <= len(draft[n - 1]["narration"]) or (n, s) in replacements
            or not isinstance(line, str) or not line.strip()
            or swap["rule"] not in issue["properties"]["rule"]["enum"]
        ):
            return "fallback"
        replacements[n, s] = line.strip()
    for (n, s), line in replacements.items():
        draft[n - 1]["narration"][s - 1] = line
    return "fix"
