"""Run the story writing pipeline and assemble its results."""

from __future__ import annotations

import logging
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

import learning_story as ls

from story_writer.checks import (
    _code_problems,
    _collect_plot,
    _count,
    _fits_narration,
    _picture_action,
    _plot_actor,
    _plot_has_terms,
    _plot_lines,
    _plot_review,
    _review,
    _says,
)
from story_writer.fallback import (
    _fallback_fact,
    _neutral_beat,
    _plot_fallback,
    approved_rows,
    checked_fallback,
    checked_narration,
    log_fallback_usage,
)
from story_writer.plan import STORY_KEYS, _make_plot_plan, _Plan
from story_writer.review import _improve_plot
from story_writer.staging import _assemble, _own_words
from story_writer.write import _PLOT_FIXES, _read_plot, _write

_LOG = logging.getLogger("video_director")


_NON_PLOT_REWRITES = 2


def _direct_plot(plan: _Plan, generate_json: ls.GenerateJson) -> tuple[dict[str, Any], dict[str, Any]]:
    written = _read_plot(plan, generate_json, {}, {})
    defaults = _plot_fallback(plan)
    rows, fixes = _collect_plot(plan, written, defaults)
    unresolved = fixes
    review = _plot_review(plan, {n: row for n, row in rows.items() if _plot_lines(row)}, generate_json)
    for n, flags in review.items():
        rule = "FACT" if "new_claim" in flags else "AGE" if "age_unfit" in flags else ""
        if rule:
            fixes[n] = [{"field": key, "text": line, "rule": rule, "fix": _PLOT_FIXES[rule]}
                        for key in STORY_KEYS if (line := rows[n].get(key))]
    if fixes:
        for n, issues in fixes.items():
            _log_scene("story_plot_repair", n, [issue["rule"] for issue in issues])
        updated = _read_plot(plan, generate_json, fixes, rows)
        preserved = {n: {key: row[key] for key in STORY_KEYS if row.get(key)} for n, row in rows.items()}
        for n, revised in updated.items():
            replace = {issue["field"] for issue in fixes[n]}
            stable = {key: rows[n][key] for key in STORY_KEYS if key not in replace}
            preserved[n] = {key: line for key, line in stable.items() if line}
            has_good_line = bool(preserved[n])
            directions = ({key: rows[n][key] for key in ("stage", "background_en", "props")}
                          if has_good_line else {})
            rows[n] = {**rows[n], **revised, **stable, **directions}
        rows, unresolved = _collect_plot(plan, rows, defaults, preserve=preserved)
        rereviewed = _plot_review(plan, {n: rows[n] for n in updated if _plot_lines(rows[n])}, generate_json)
        for n, flags in rereviewed.items():
            if "unreviewed" in flags:
                flags += [flag for flag in review.get(n, ()) if flag in ("new_claim", "age_unfit")]
            review[n] = flags

    narrations = {}
    repaired = {}
    fallback_reasons: dict[int, set[str]] = {}
    for n, row in rows.items():
        lines = _plot_lines(row)
        line = " ".join(lines)
        earlier = [sentence for i, other in rows.items() if i != n for sentence in _plot_lines(other)]
        doubtful = {"new_claim", "age_unfit"}.intersection(review.get(n, ()))
        if not doubtful and len(lines) == 1 and _count(line) == ls.MIN_NARRATION_WORDS - 1:
            start = line if plan.name and line.startswith(plan.name + " ") else line[:1].lower() + line[1:]
            padded = f"Lúc ấy, {start}"
            if checked_narration(plan, n, [padded], row, earlier):
                row.update(story_1=padded, story_2="", story_3="")
                line = padded
                repaired[n] = row
                fallback_reasons[n] = {"SHORT"}
        if not doubtful and _count(line) >= ls.MIN_NARRATION_WORDS and not _plot_has_terms(plan, n, line):
            with_fact = _fallback_fact(plan, n, lines[-1], row["stage"]["move"])
            candidate = [*lines[:-1], with_fact]
            if with_fact.startswith(lines[-1].rstrip(".!")) and checked_narration(plan, n, candidate, row, earlier):
                row.update({**dict.fromkeys(STORY_KEYS, ""), **dict(zip(STORY_KEYS, candidate))})
                line = " ".join(candidate)
                repaired[n] = row
                fallback_reasons[n] = {"FACT"}
        if doubtful or _count(line) < ls.MIN_NARRATION_WORDS or not _plot_has_terms(plan, n, line):
            reasons = {issue["rule"] for issue in [*fixes.get(n, ()), *unresolved.get(n, ())]}
            reasons.update("FACT" if flag == "new_claim" else "AGE" for flag in doubtful)
            if _count(line) < ls.MIN_NARRATION_WORDS:
                reasons.add("MISSING")
            if not _plot_has_terms(plan, n, line):
                reasons.add("FACT")
            if not doubtful and 0 < len(lines) < len(STORY_KEYS):
                filler = _neutral_beat(plan, n)
                if "FACT" in reasons:
                    filler = _fallback_fact(plan, n, filler, row["stage"]["move"])
                candidate = [*lines, filler]
                if checked_narration(plan, n, candidate, row, earlier):
                    row.update({**dict.fromkeys(STORY_KEYS, ""), **dict(zip(STORY_KEYS, candidate))})
                    repaired[n] = row
                    fallback_reasons[n] = reasons
                    narrations[n] = " ".join(candidate)
                    continue
            row = rows[n] = checked_fallback(plan, n, defaults[n], earlier)
            line = row["story_1"]
            repaired[n] = row
            fallback_reasons[n] = reasons
        narrations[n] = line

    core = " ".join(word for word in ls._words(plan.subject) if word not in ls._CLASSIFIERS) or plan.subject
    named = sum(_says(line, core) for line in narrations.values())
    for n, line in narrations.items():
        if named >= 3:
            break
        if _says(line, core):
            continue
        explicitly_named = re.sub(rf"\b(?:bạn |bé )?{re.escape(plan.name)}\b",
                                  _plot_actor(plan), line, count=1, flags=re.IGNORECASE) if plan.name else line
        if explicitly_named != line and _fits_narration(plan, explicitly_named):
            narrations[n] = explicitly_named[:1].upper() + explicitly_named[1:]
        else:
            earlier = [sentence for i, row in rows.items() if i != n for sentence in _plot_lines(row)]
            rows[n] = checked_fallback(plan, n, defaults[n], earlier)
            narrations[n] = rows[n]["story_1"]
            fallback_reasons.setdefault(n, set()).add("NAME")
        rows[n].update(story_1=narrations[n], story_2="", story_3="")
        repaired[n] = rows[n]
        named += _says(narrations[n], core)
    log_fallback_usage(fallback_reasons)
    review.update(_plot_review(plan, repaired, generate_json))
    accepted = _assemble(plan, f"Chuyến đi của {plan.name or plan.subject}", rows, review, set(), list(narrations.values()))
    if all(n in review and not {"unreviewed", "new_claim", "age_unfit"}.intersection(review[n]) for n in plan.numbers):
        return _improve_plot(plan, rows, review, accepted, generate_json)
    return accepted


def _log_scene(action: str, number: int, problems: Sequence[str]) -> None:
    _LOG.warning("%s scene=%d codes=%s", action, number, ",".join(sorted(set(problems))))


def generate(
    data: Mapping[str, Any],
    facts: Sequence[Mapping[str, Any]],
    generate_json: ls.GenerateJson,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The story in the stored shape and its learning block with directions and review."""

    if "?" in str(data["confirmed_subject"]):
        raise ls.LearningStoryError("LEARNING_NARRATION_NOT_A_STATEMENT")
    if data["learning"].get("plot"):
        return _direct_plot(_make_plot_plan(data, facts), generate_json)

    if any("?" in str(fact["text"]) for fact in facts):
        raise ls.LearningStoryError("LEARNING_NARRATION_NOT_A_STATEMENT")
    unique = {}
    for fact in facts:
        signature = ls._fact_signature(fact["text"])
        unique.setdefault(signature, fact)
    return _direct(_Plan(data, list(unique.values())), generate_json)


def generate_reviewed_story(
    data: Mapping[str, Any], facts: Sequence[Mapping[str, Any]], model: ls.GenerateJson,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Write, check, and apply at most one quality edit to the five-scene story."""

    import json

    from story_writer.draft_adapter import (
        adapt_draft,
        character_call,
        drop_non_vietnamese,
        missing_fact_terms,
        read_draft,
        review_draft,
        writer_context,
    )
    from story_writer.checks import normalize_character_mentions
    from story_writer.safety import (
        CHECKER_VERSION,
        _failure_code,
        assess_story,
        hard_rule_categories,
    )

    plan = _make_plot_plan(data, facts, name_syllables=3)
    teacher = data.get("role") == "TEACHER"
    lesson_skipped = teacher and (
        bool(plan.data.get("_lesson_mismatch")) or not str(data.get("lesson_direction") or "").strip()
    )
    if teacher and plan.data.get("_lesson_mismatch"):
        plan.data = {**plan.data, **{field: data.get(field) for field in ("adult_confirmed_idea", "rewrite_instruction", "adult_rewrite_hint")}}
    context = writer_context(plan, teacher=teacher)
    faults: Counter[str] = Counter()
    verdict = "UNKNOWN"
    attempt = 0
    fallback_used = internal_fix = False
    fallback_reason: dict[str, Any] | None = None

    def check(draft: list[dict[str, Any]]) -> None:
        nonlocal verdict
        initial = [line for scene in draft for line in scene["narration"]]
        if any(hard_rule_categories(line) for line in initial):
            result = assess_story(initial, model)
        else:
            drop_non_vietnamese(plan, draft, faults)
            normalize_character_mentions(plan, draft, character_call(plan))
            result = assess_story([line for scene in draft for line in scene["narration"]], model)
        verdict = result.verdict
        if verdict != "PASS":
            raise ls.LearningStoryError(_failure_code(result))

    def adapt_and_log(draft: list[dict[str, Any]], phase: str) -> tuple[dict[int, dict[str, Any]], Counter[str]]:
        nonlocal attempt
        attempt += 1
        findings: dict[str, Counter[str]] = {}
        rows, remaining = adapt_draft(plan, draft, findings)
        # Exclude every input token, including partial names and feature text.
        def input_strings(value: Any) -> list[str]:
            if isinstance(value, str):
                return [value]
            if isinstance(value, Mapping):
                return [text for item in value.values() for text in input_strings(item)]
            if isinstance(value, (list, tuple)):
                return [text for item in value for text in input_strings(item)]
            return []

        protected = set(ls._words(" ".join(input_strings([data, facts])))) | set(ls._words(plan.name))
        safe: dict[str, dict[str, int]] = {}
        hidden: Counter[str] = Counter()
        from_input: Counter[str] = Counter()
        input_tokens = set(ls._words(" ".join(input_strings([
            data.get("adult_confirmed_idea"), data.get("adult_rewrite_hint"),
            data.get("rewrite_instruction"), facts,
        ]))))
        for code, words in findings.items():
            for raw, count in words.items():
                value = ls._normal(raw)
                tokens = ls._words(value)
                if protected.intersection(tokens):
                    hidden[code] += count
                    if code == "OBJECT_NOT_IN_SCENE" and input_tokens.intersection(tokens):
                        from_input[code] += count
                if (len(value) <= 24 and 1 <= len(tokens) <= 3
                        and re.fullmatch(r"[^\W\d_]+(?: [^\W\d_]+){0,2}", value)
                        and not protected.intersection(tokens)):
                    safe.setdefault(code, {})[value] = safe.setdefault(code, {}).get(value, 0) + count
        safe = {code: dict(list(words.items())[:20]) for code, words in safe.items()}
        if attempt <= 5:
            _LOG.warning("story_fault_words %s", json.dumps({
                "attempt": attempt, "phase": phase, "faults": safe,
                "fault_counts": dict(remaining),
                "hidden": dict(hidden), "from_input": dict(from_input),
            }, ensure_ascii=False, sort_keys=True))
        return rows, remaining

    try:
        try:
            draft = read_draft(plan, context, model)
            check(draft)
            rows, remaining = adapt_and_log(draft, "draft")
            faults.update(remaining)
            review = review_draft(draft, f"{context}\n{missing_fact_terms(plan, draft)}", model, remaining)
            if review == "fix":
                internal_fix = True
                check(draft)
                rows, remaining = adapt_and_log(draft, "fix")
                faults.update(remaining)
            if remaining and review != "fallback":
                feedback = json.dumps(dict(remaining), ensure_ascii=False, sort_keys=True)
                previous = json.dumps(draft, ensure_ascii=False)
                draft = read_draft(plan, f"{context}\nVALIDATOR_FAULTS: {feedback}\n"
                                   f"{missing_fact_terms(plan, draft)}\nPREVIOUS_DRAFT: {previous}\n"
                                   "Regenerate all scenes to correct every listed fault. "
                                   "UNKNOWN_PART: use ALLOWED_PARTS or null. "
                                   "PICTURE_ACTION: never sniff (ngửi), lick, sit, touch or hold. "
                                   "OBJECT_NOT_IN_SCENE: do not invent a house; use only objects shown in place or props. "
                                   "FACT: weave each assigned fact and its exact key terms into an action with the name; "
                                   "never use standalone fact lists. "
                                   "BACKGROUND: use an English place of 8-20 words, for example "
                                   "A sunny garden with a path and green grass. "
                                   "PICTURE_ENTITY: remove animals absent from the drawing. "
                                   "OUT_OF_FAMILY_ACTION: use ALLOWED_ACTIONS. "
                                   "UNLISTED_MOTION_VERB: write only travel or in-place verbs from ENGINE_VERBS (for example đi bộ, đi tới, đi qua, chạy, dừng lại). "
                                   "GOAL_WITHOUT_TRAVEL_ACTION: a scene that says the character goes to a place needs a travelling action (enter, cross, leave, go_to). "
                                   "TRAVEL_WITH_STATIONARY_ACTION: a travel verb needs a character that can travel and an action other than wave. "
                                   "UNKNOWN_PART words: use only ALLOWED_PART_WORDS. "
                                   "GOAL_PROP_BEFORE_REACHED: do not name or draw the goal object in place or props before the scene that goes to it. "
                                   "REPEAT: replace repeated sentences with new events. "
                                   "Use FIRST_MENTION once, then NAME alone. "
                                   "Keep the facts and drawing constraints.", model)
                internal_fix = True
                check(draft)
                rows, remaining = adapt_and_log(draft, "regeneration")
                faults.update(remaining)
                review = review_draft(draft, f"{context}\n{missing_fact_terms(plan, draft)}", model, remaining)
                if review == "fix":
                    check(draft)
                    rows, remaining = adapt_and_log(draft, "fix")
                    faults.update(remaining)
            if review == "fallback" or remaining:
                raise ls.LearningStoryError("LEARNING_SCRIPT_INVALID")
            narration = [" ".join(_plot_lines(row)) for row in rows.values()]
            return _assemble(
                plan, f"Chuyến đi của {plan.name or plan.subject}", rows, {}, set(), narration,
                character_name="",
            )
        except ls.LearningStoryError as original:
            fallback_used = True
            code = str(original)
            if not re.fullmatch(r"LEARNING_[A-Z_]+", code):
                code = "LEARNING_UNCLASSIFIED_ERROR"
            fallback_reason = {"code": code, "faults": dict(sorted(
                ((kind, count) for kind, count in faults.items() if count),
                key=lambda item: (-item[1], item[0]),
            )[:5])}
            try:
                candidate = safety_fallback(data, facts=facts)
            except ls.LearningStoryError as fallback_error:
                code = str(fallback_error)
                if not re.fullmatch(r"LEARNING_[A-Z_]+", code):
                    code = "LEARNING_UNCLASSIFIED_ERROR"
                _LOG.warning("story_fallback_failed reason_code=%s", code)
                if str(original) in {"LEARNING_UNSAFE", "LEARNING_SAFETY_UNKNOWN"}:
                    raise original from None
                raise ls.LearningStoryError("LEARNING_SCRIPT_INVALID") from None
            result = assess_story([scene["narration"] for scene in candidate[0]["scenes"]], model)
            verdict = result.verdict
            if verdict != "PASS":
                raise ls.LearningStoryError(_failure_code(result)) from None
            return candidate
    finally:
        _LOG.warning("story_run_report %s", json.dumps({
            "fallback_used": int(fallback_used), "fallback_reason": fallback_reason,
            "internal_fix_done": int(internal_fix),
            "safety_result": verdict, "checker_version": CHECKER_VERSION,
            "faults": {code: count for code, count in faults.items() if count},
            "warnings": {"LESSON_NOT_FOLLOWED": 1} if lesson_skipped else {},
        }, sort_keys=True))


def safety_fallback(
    data: Mapping[str, Any], *, facts: Sequence[Mapping[str, Any]] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    from story_writer.plan import _plot_input

    if "learning" not in data:
        data = {**data, "learning": {
            "plot": True, "scene_count": 5, "scene_seconds": 6, "max_words": 30,
            "fact_source": "OBSERVATION", "fact_count": 0, "facts": [],
        }}
    data = _plot_input(data)
    plan = _make_plot_plan(data, data["learning"]["facts"] if facts is None else facts, name_syllables=3)
    if not plan.name:
        from story_lint import NAMES

        plan.name = NAMES[0]
    rows = approved_rows(plan)
    narrations = [" ".join(_plot_lines(rows[number])) for number in plan.numbers]
    return _assemble(
        plan, f"Chuyến đi của {plan.name}", rows, {}, set(), narrations, character_name=plan.name,
    )


def _direct(plan: _Plan, generate_json: ls.GenerateJson) -> tuple[dict[str, Any], dict[str, Any]]:
    head, written = _write(plan, plan.numbers, generate_json, {}, titled=True)
    title = str(head.get("title") or "")
    own = _own_words(head)
    flags = _review(plan, written, plan.numbers, generate_json, own)
    for rewrite in range(_NON_PLOT_REWRITES + 1):
        problems = {
            n: found
            for n in plan.numbers
            if (found := [*flags[n], *_code_problems(plan, n, written[n], own)])
        }
        if not problems or rewrite == _NON_PLOT_REWRITES:
            break
        again = sorted(problems)
        for n in again:
            _log_scene("rewrite", n, problems[n])
        _head_again, redone = _write(plan, again, generate_json, problems, titled=False)
        written.update(redone)
        for n, found in _review(plan, written, again, generate_json, own).items():
            if "unreviewed" in found and "unsafe" in flags[n]:
                found = [*found, "unsafe"]
            flags[n] = found
    if any("unsafe" in found for found in problems.values()):
        raise ls.LearningStoryError("LEARNING_UNSAFE")
    if any({"mismatch", "unreviewed", "PICTURE_ENTITY"} & set(found) for found in problems.values()):
        raise ls.LearningStoryError("LEARNING_VISUAL_MISMATCH")
    if any("PICTURE_ACTION" in found and not plan.observation and any(
        _picture_action(fact, written[n], own) for fact in plan.facts_of(n)
    ) for n, found in problems.items()):
        raise ls.LearningStoryError("LEARNING_VISUAL_MISMATCH")
    return _assemble(plan, title, written, problems, own)
