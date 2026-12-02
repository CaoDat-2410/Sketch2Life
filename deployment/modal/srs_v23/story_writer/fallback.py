"""Deterministic story beats when drafting leaves gaps."""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping, Sequence
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

import learning_story as ls
from story_lint import _THINGS

from story_writer.checks import (
    _EXTRA_PARTS,
    _FEELINGS,
    _PART_FUNCTION,
    _PART_START,
    _character_intro,
    _count,
    _fits_narration,
    _part_visible,
    _plot_actor,
    _plot_has_terms,
    _plot_line_issues,
    _says,
    _subject_core,
    visual_findings,
)
from story_writer.kinds import (
    _AIR_VEHICLE,
    _CRAWLER,
    _WATER_VEHICLE,
    APPROVED_PROPS,
    FAMILY_ACTIONS,
    _subject_kind,
    approved_prop_code,
    motion_family,
)
from story_writer.plan import STORY_KEYS, _idea_text
from story_writer.staging import (
    _PLOT_PROPS,
    PLACE_SCENERY,
    _head,
    _plot_directions,
    _shows,
)

if TYPE_CHECKING:
    from story_writer.plan import _Plan


_APPROVED_BEATS = ("wish", "obstacle", "try", "retry", "success")
_APPROVED_MAX_WORDS = 23
_APPROVED_SENTENCE_WORDS = 12
_ROAD_VEHICLE = re.compile(r"\b(?:ô tô|xe (?:hơi|tải|buýt|khách|con)|car|bus|truck)\b")
_FALLBACK_BACKGROUNDS = {
    "walker4": ("garden", "A small sunny garden with green grass and a dry path."),
    "walker2": ("garden", "A garden with a house, a leafy path and a patch of grass."),
    "flyer": ("sky", "A wide blue sky above rolling green hills and a faraway meadow."),
    "swimmer": ("water", "A clear lake with a sandy bottom and a sheltered underwater home."),
    "vehicle": ("road", "A quiet road with a green hill and round shade trees."),
    "static": ("garden", "A small sunny garden with soft green grass."),
}


@cache
def _approved_sections() -> dict[str, str]:
    source = Path(__file__).with_name("fallback_templates.md").read_text(encoding="utf-8")
    return {section.split()[1]: section.strip() for section in re.split(r"\n(?=## )", source)}


# The call word of an animal. Nothing in the request says whether the character is female (no
# gender field, the name and the adult idea are free text), so "chú" is the one default; "cô" is
# already an approved value and only this constant has to change when a source exists.
ANIMAL_CALL = "chú"


def _approved_call(plan: _Plan, family: str) -> str:
    subject = ls._normal(plan.subject)
    if family == "vehicle":
        return "chiếc" if _ROAD_VEHICLE.search(subject) else ""
    if family == "static":
        if _subject_kind(subject) == "plant":
            return "bông hoa" if _says(subject, "hoa") else "cây"
        return "ngôi nhà" if _says(subject, "nhà") else ""
    if family == "walker2":
        return "bé"
    return ANIMAL_CALL if not _CRAWLER.search(subject) else ""


def _approved_fact_line(plan: _Plan, number: int, move: str) -> str:
    fact = plan.facts_of(number)[0]
    _, have, feature = fact.rstrip(".!").partition(" có ")
    if not have or (not plan.observation and not _PART_START.match(ls._normal(feature))):
        return fact
    name = plan.name
    if plan.observation and _count(feature) + _count(name) + 5 > _APPROVED_SENTENCE_WORDS:
        terms = plan.assigned[number - 1][0]["key_terms"]
        feature = next(
            (visible for visible in plan.data["visible_features"]
             if _says(feature, visible) and all(_says(visible, term) for term in terms)),
            feature,
        )
    part = ls._normal(feature)
    family = motion_family(plan.subject)
    if family == "walker4":
        if _says(part, "tai"):
            return f"{name} khẽ động đôi {feature}."
        if _says(part, "mũi"):
            return f"{name} hướng chiếc {feature} về trước."
        if _says(part, "đuôi"):
            return f"{name} vẫy chiếc {feature}."
        if _says(part, "chân"):
            return f"{name} trụ bằng đôi {feature}."
    if family == "swimmer" and _says(part, "vây"):
        return f"{name} khẽ quạt {feature}."
    if family == "vehicle" and _says(part, "bánh xe") and move != "stay":
        return f"{name} lăn nhẹ trên {feature}."
    if part.startswith("màu "):
        return f"Nắng làm {feature} của {name} nổi bật."
    detail = f"{feature} của {name}"
    return (
        f"Nắng soi rõ {detail}.",
        f"Ánh sáng rọi xuống {detail}.",
        f"Nắng lướt qua {detail}.",
        f"Một vệt sáng soi {detail}.",
        f"Nắng làm rõ {detail}.",
    )[number - 1]


# The only call words the approved templates render, by family (see "Fixed values" in
# fallback_templates.md).
APPROVED_CALLS = {
    "walker4": ("chú", "cô"), "walker2": ("bé",), "flyer": ("chú",), "swimmer": ("chú",),
    "vehicle": ("chiếc",), "static": ("cây", "bông hoa", "ngôi nhà"),
}


# The only {subject} values the templates render, by family; {Subject} is the same word with a capital.
# Other drawn labels are written in these words ("ô tô" and "xe buýt" as "xe", "bông hoa" as "hoa").
APPROVED_SUBJECTS = {
    "walker4": ("chó", "mèo"), "walker2": ("bé",), "flyer": ("chim",), "swimmer": ("cá",),
    "vehicle": ("xe",), "static": ("hoa", "cây", "nhà"),
}


def approved_subject(plan: _Plan, family: str) -> str:
    """The approved word for the drawn subject, or an empty string when the family has none for it."""

    spoken = ls._normal(plan.subject)
    if family == "walker2":
        return "bé"
    if family == "vehicle":
        return "xe"
    if family == "static":
        return next((word for word in ("hoa", "cây", "nhà") if _says(spoken, word)), "")
    return next((word for word in APPROVED_SUBJECTS.get(family, ()) if _says(spoken, word)), "")


def approved_values(plan: _Plan, family: str, call: str, intro: str) -> dict[str, str]:
    """The values filled into {name}, {intro}, {subject} and {Subject}; any other value is refused."""

    label = plan.subject.lower()
    core = _subject_core(plan)
    forms = {label, call, f"{call} {core}"}
    subject = approved_subject(plan, family)
    if (
        call not in APPROVED_CALLS.get(family, ())
        or subject not in APPROVED_SUBJECTS.get(family, ())
        or intro not in {f"{form.capitalize()} {plan.name}" for form in forms}
    ):
        raise ls.LearningStoryError("LEARNING_FALLBACK_UNAVAILABLE")
    return {"name": plan.name, "intro": intro, "call": call, "subject": subject, "Subject": subject.capitalize()}


def _declared_props(cell: str) -> list[str]:
    """The approved prop codes of a template's Prop column; any other name is refused."""

    codes = [] if cell == "–" else [part.strip() for part in cell.split(",")]
    if any(code not in APPROVED_PROPS for code in codes):
        raise ls.LearningStoryError("LEARNING_FALLBACK_UNAVAILABLE")
    return codes


def approved_rows(plan: _Plan) -> dict[int, dict[str, Any]]:
    """Fill approved beats and include any assigned, verified scene fact."""

    family = motion_family(plan.subject)
    call = _approved_call(plan, family)
    if not call or not plan.name or len(plan.numbers) != len(_APPROVED_BEATS):
        raise ls.LearningStoryError("LEARNING_FALLBACK_UNAVAILABLE")

    section = _approved_sections()[family]
    replacements = re.findall(r'"([^"]+)"', " ".join(section.split("No part:", 1)[1].split())) if "No part:" in section else []
    no_part = {
        "walker4": {3: (1, 0)}, "walker2": {3: (1, 0), 5: (1, 1)},
        "flyer": {3: (0, 0)}, "vehicle": {3: (1, 0)},
    }.get(family, {})
    evidence = " ".join(plan.data["visible_features"])
    place, background = _FALLBACK_BACKGROUNDS[family]
    rows = {}
    earlier: list[str] = []
    intro = _character_intro(plan, call)
    values = approved_values(plan, family, call, intro)

    for number, beat in enumerate(_APPROVED_BEATS, 1):
        source = next(line for line in section.splitlines() if line.startswith(f"| {beat} | "))
        narration, move, prop, part = source.split(" | ")[1:5]
        part = part.removesuffix(" |")
        lines = re.split(r"(?<=\.) ", narration)
        if " / " in move:
            plant, obj = move.split(" / ")
            move = plant if _subject_kind(plan.subject) == "plant" else obj
        if part != "–" and not _part_visible(part, evidence) and not any(
            _says(evidence, alias) for alias in _EXTRA_PARTS.get(part, ())
        ):
            line_index, replacement_index = no_part[number]
            lines[line_index] = replacements[replacement_index]
            part = "–"
            if move == "wave":
                move = "stay"
        lines = [line.format(**values) for line in lines]
        if move not in FAMILY_ACTIONS[family]:
            raise ls.LearningStoryError("LEARNING_SCRIPT_INVALID")
        scene_background = background
        scene_place = place
        if family == "walker4" and number >= 4:
            # The meadow's own flowers are the goal: it is painted only from the beat that reaches them.
            scene_place = "meadow"
            scene_background = PLACE_SCENERY[scene_place]
        row = {
            **dict(zip(STORY_KEYS, [*lines, *([""] * (len(STORY_KEYS) - len(lines)))], strict=True)),
            "title": f"Cảnh {number}",
            "key_term": plan.subject,
            "part": None if part == "–" else part,
            "background_en": scene_background,
            "props": [{"name_en": code, "side": "right", "size": "medium"} for code in _declared_props(prop)],
            "stage": {"place": scene_place, "move": move, "view": "medium", "light": "day"},
        }
        if move == "land_on":
            row["stage"]["things"] = ["branch"]
        if plan.assigned[number - 1] and not _plot_has_terms(plan, number, " ".join(lines)):
            fact_line = _approved_fact_line(plan, number, move)
            candidates = ([*lines[:2], fact_line], [lines[0], fact_line], [lines[1], fact_line],
                          *([[lines[0], lines[2], fact_line], [lines[2], fact_line]] if len(lines) > 2 else []))
        else:
            candidates = (lines, lines[:2])
        for candidate in candidates:
            if family == "walker4" and number in (2, 4) and _says(" ".join(lines), _subject_core(plan)) and not _says(
                " ".join(candidate), _subject_core(plan)
            ):
                continue
            reason = narration_failure_reason(plan, number, candidate, row, earlier, approved=True)
            if not reason:
                break
        else:
            logging.getLogger("video_director").warning("story_fallback_failed scene=%s reason_code=%s", number, reason)
            raise ls.LearningStoryError("LEARNING_FALLBACK_TOO_LONG" if reason == "LENGTH" else "LEARNING_SCRIPT_INVALID")
        row.update(dict.fromkeys(STORY_KEYS, ""))
        row.update(zip(STORY_KEYS, candidate))
        earlier.extend(candidate)
        rows[number] = row
    names = (_subject_core(plan), approved_subject(plan, family))
    if sum(
        any(_says(" ".join(row[key] for key in STORY_KEYS), name) for name in names) for row in rows.values()
    ) < 3:
        raise ls.LearningStoryError("LEARNING_SUBJECT_NOT_REPEATED")
    return rows


_FALLBACK_BEATS = {
    "walker": ("meadow", ("enter", "stay", "cross", "cross", "stay"), (
        "{who} muốn tìm một lối sang bãi cỏ để đi dạo.",
        "Một cành khô chắn ngang lối, nên {who} dừng chân.",
        "Thấy lối bên còn thoáng, {who} men theo mép cỏ.",
        "Qua khỏi cành khô, {who} đã tới bãi cỏ.",
        "Đến chỗ cỏ êm, {who} dừng chân nghỉ.",
    )),
    "bird": ("garden", ("cross", "cross", "rise", "land_on", "land_on"), (
        "{who} bay quanh vườn để tìm cành cây nghỉ chân.",
        "Cành thấp rung trong gió, nên {who} bay vòng qua.",
        "Bay cao thêm một chút, {who} tìm thấy một cành khuất gió.",
        "Gió nhẹ hơn rồi, {who} đáp xuống cành cây.",
        "Trên cành cây êm, {who} đậu yên nghỉ chân.",
    )),
    "fish": ("water", ("enter", "stay", "cross", "descend", "stay"), (
        "{who} bơi đi tìm một góc nước êm để nghỉ.",
        "Rong nghiêng ngang lối, khiến {who} phải dừng lại.",
        "Theo khoảng nước trống, {who} lướt vòng qua rong xanh.",
        "Qua khỏi đám rong, {who} bơi xuống chỗ nước êm.",
        "Bên hòn đá, {who} nghỉ trong làn nước yên.",
    )),
    "insect": ("meadow", ("enter", "stay", "descend", "go_to", "stay"), (
        "{who} bay tìm một bông hoa để nghỉ bên cạnh.",
        "Gió thổi ngang lối, nên {who} dừng để chờ.",
        "Đợi gió ngớt, {who} hạ thấp xuống gần ngọn cỏ.",
        "Từ lối thấp, {who} bay tới bên bông hoa.",
        "Đến nơi rồi, {who} nghỉ bên bông hoa.",
    )),
    "person": ("garden", ("enter", "stay", "cross", "go_to", "wave"), (
        "{who} muốn ra vườn ngắm một bông hoa.",
        "Chiếc lá rơi ngang lối, nên {who} dừng chân.",
        "Thấy lối bên còn trống, {who} đi sang đó.",
        "Đi tới hết lối nhỏ, {who} đã đến bên bông hoa.",
        "Bên bông hoa, {who} vẫy tay chào.",
    )),
    "vehicle": ("road", ("enter", "stay", "cross", "cross", "stay"), (
        "{who} lăn bánh tới chỗ đỗ cuối đường.",
        "Một cành khô chắn lối, nên {who} dừng lại.",
        "Theo lối bên còn thoáng, {who} lăn bánh chậm.",
        "Qua đoạn vướng cành khô, {who} tới chỗ đỗ.",
        "Cuối đường, {who} đỗ yên dưới nắng ấm.",
    )),
    "plant": ("garden", ("stay", "stay", "bob", "bob", "stay"), (
        "{who} đứng đón nắng đầu ngày trong vườn.",
        "Mây che nắng, nên {who} tạm đứng trong bóng râm.",
        "Gió đưa mây đi, làm {who} đung đưa nhẹ.",
        "Từ sau đám mây, nắng lại chiếu lên {who}.",
        "Gió dịu rồi, {who} đứng yên trong nắng ấm.",
    )),
    "object": ("room", ("stay",) * 5, (
        "{who} ở yên bên cửa sổ để đón nắng.",
        "Mây che mất nắng, để {who} khuất trong bóng.",
        "Khi mây trôi qua, nắng dịch dần tới {who}.",
        "Vệt nắng chạm tới, làm {who} hiện rõ.",
        "Giờ đây, {who} ở yên trong ánh nắng ấm.",
    )),
}


_CRAWLER_BEATS = ("meadow", ("enter", "stay", "cross", "go_to", "stay"), (
    "{who} bò đi chậm tới một chỗ râm để nghỉ.",
    "Chiếc lá rơi chắn ngang, nên {who} phải dừng.",
    "Theo mép lá, {who} bò đi sang bên kia.",
    "Qua khỏi chiếc lá, {who} đã tới bóng mát.",
    "Trong bóng mát, {who} dừng lại nghỉ.",
))


_PLACE_CUES = {
    "garden": ("vườn",), "forest": ("rừng",), "meadow": ("bãi cỏ", "đồng cỏ"),
    "farm": ("sân", "trang trại"), "pond": ("ao", "hồ"), "water": ("dưới nước", "biển"),
    "road": ("con đường", "đường phố"), "room": ("trong phòng", "trong nhà"),
    "sky": ("bầu trời", "trên trời"),
}


_LIGHT_CUES = {
    "night": ("buổi tối", "ban đêm", "đêm"),
    "evening": ("buổi chiều", "hoàng hôn", "chiều"),
    "day": ("buổi sáng", "sáng sớm", "buổi trưa", "ban ngày"),
}


_TARGETS = {
    "walker": {"ball", "flower", "rock", "tree", "gate", "house"},
    "bird": {"ball", "flower"},
    "fish": {"rock", "lily pad", "weed"},
    "insect": {"flower", "tree"},
    "person": {"ball", "flower", "rock", "tree", "gate", "house"},
}


def _fallback_beats(plan: _Plan, kind: str, idea: str) -> tuple[str, Sequence[str], Sequence[str], str]:
    place, moves, lines = _FALLBACK_BEATS[kind]
    target = ""
    if kind == "insect" and _CRAWLER.search(ls._normal(plan.subject)):
        place, moves, lines = _CRAWLER_BEATS
    if kind == "vehicle" and _AIR_VEHICLE.search(ls._normal(plan.subject)):
        return "sky", ("enter", "cross", "cross", "cross", "leave"), (
            "{who} cất cánh để bay sang bên kia đồi.",
            "Một đám mây che mất lối qua đồi của {who}.",
            "Qua khoảng trời quang, {who} bay vòng mép mây.",
            "Bên kia đám mây, {who} đã bay qua đồi.",
            "Trong nắng ấm, {who} bay tiếp về nơi đến.",
        ), target
    if kind == "vehicle" and _WATER_VEHICLE.search(ls._normal(plan.subject)):
        return "water", _FALLBACK_BEATS["vehicle"][1], (
            "{who} lướt trên nước để tới bờ bên kia.",
            "Nhánh cây nổi chắn lối, nên {who} dừng lại.",
            "Theo làn nước trống, {who} lướt vòng qua.",
            "Qua khỏi nhánh cây, {who} đã tới gần bờ.",
            "Bên bờ yên, {who} dừng trong nắng ấm.",
        ), target
    if kind in ("plant", "object"):
        for word, target in _PLOT_PROPS.items():
            if target in ("fence", "window", "table") and _says(idea, word):
                lines = (lines[0].replace("trong vườn", f"bên {word}").replace("cửa sổ", word),
                         *lines[1:4], lines[4].replace("trong ánh nắng", f"bên {word} trong ánh nắng")
                         if kind == "object" else lines[4].replace("trong nắng", f"bên {word} trong nắng"))
                return place, moves, lines, target
    if kind == "person" and _says(idea, "trồng") and _says(idea, "hoa"):
        return place, ("go_to", "stay", "cross", "go_to", "wave"), (
            "{who} muốn tìm một chỗ trồng hoa có nắng.",
            "Bóng cây phủ kín lối quen, nên {who} dừng chân.",
            "Thấy lối bên có nắng, {who} đi sang đó.",
            "Đến cuối lối, {who} đã chọn được chỗ trồng hoa.",
            "Bên chỗ trồng hoa mới, {who} vẫy tay chào.",
        ), ""
    if kind == "vehicle" and _says(idea, "chở quà"):
        target = "house" if _says(idea, "nhà bà") else ""
        end = "nhà bà" if target else "nơi nhận quà"
        return place, moves, (
            "{who} lăn bánh trên đường để chở quà đến nơi.",
            lines[1], lines[2],
            "Qua khỏi cành khô, {who} chở quà đến " + end + ".",
            "Quà đã đến nơi khi {who} dừng bên " + end + ".",
        ), target
    if kind == "walker" and any(_says(idea, cue) for cue in ("thăm ao", "đến ao", "bờ ao")):
        return "pond", moves, (
            "{who} muốn đi thăm ao một vòng.",
            lines[1], lines[2],
            "Men hết lối cỏ, {who} tới bờ ao.",
            "Bên bờ ao, {who} đứng yên ngắm mặt nước.",
        ), target
    if kind == "walker" and _says(idea, "mưa") and not _says(idea, "quả bóng"):
        return place, moves, (
            "{who} ra ngoài đi chơi một vòng dưới mưa.",
            "Mưa đọng thành vũng lớn, nên {who} dừng chân.",
            "Theo mép cỏ còn khô, {who} đi vòng qua vũng.",
            "Qua vũng rồi, {who} tiếp tục chuyến đi chơi.",
            "Mưa đã tạnh, {who} dừng chân nghỉ trên cỏ.",
        ), target
    for word, english in _THINGS.items():
        if not (_says(idea, word) and english in _TARGETS.get(kind, ())):
            continue
        colors = {"đỏ": "red", "vàng": "yellow", "xanh": "green", "hồng": "pink", "trắng": "white", "tím": "purple"}
        color = next((color for color in colors if _says(idea, f"{word} {color}")), "")
        obj = f"{word} {color}".strip()
        target = f"{colors.get(color, '')} {english}".strip()
        travel = {"bird": "bay", "insect": "bay", "fish": "bơi", "person": "đi bộ", "walker": "đi bộ"}[kind]
        if kind == "insect" and moves == _CRAWLER_BEATS[1]:
            travel = "bò đi"
        verb = "chơi bên" if english == "ball" else "ngắm"
        approach = travel
        goal_moves = ("go_to", "stay", "cross", "go_to", "stay")
        return place, goal_moves, (
            "{who} " + approach + f" để {verb} {obj}.",
            f"Lối đến {obj} vướng một chiếc lá, nên " + "{who} dừng lại.",
            "Thấy một lối khác, {who} " + travel + f" vòng về phía {obj}.",
            "Qua khỏi chiếc lá, {who} đến bên " + obj + ".",
            f"Cuối cùng, bên {obj}, " + "{who} dừng lại để " + verb + ".",
        ), target
    return place, moves, lines, target


def _plot_fallback(plan: _Plan) -> dict[int, dict[str, Any]]:
    idea = _idea_text(plan)
    kind = _subject_kind(plan.subject)
    default_place, moves, beats, target = _fallback_beats(plan, kind, idea)
    allowed_places = {
        "fish": ("water", "pond"), "vehicle": (default_place,), "object": ("room",),
        "plant": ("garden", "meadow", "farm"), "walker": ("garden", "farm", "meadow", "forest", "pond"),
    }.get(kind, tuple(_PLACE_CUES))
    place = next((place for place in allowed_places
                  if any(_says(idea, cue) for cue in _PLACE_CUES[place])), default_place)
    # A generic mention of the garden cannot move an explicitly selected pond visit.
    if default_place == "pond":
        place = "pond"
    light = next((light for light, cues in _LIGHT_CUES.items() if any(_says(idea, cue) for cue in cues)), "day")
    called = _plot_actor(plan)
    rows = {}
    for n, (move, beat) in enumerate(zip(moves, beats, strict=True), 1):
        line = beat.format(who=called)
        if n == 1 and any(_says(idea, cue) for cue in ("buổi sáng", "sáng sớm")):
            line = "Buổi sáng, " + line
        if place != "garden":
            line = line.replace("quanh vườn", "một vòng").replace("ra vườn", "đi")
        line = line[:1].upper() + line[1:]
        background = PLACE_SCENERY[place]
        if _head(target) == "flower" and _shows(background, target):
            background = "An open garden with a low wooden fence and a winding path."
        if kind == "plant":
            background = (
                "A garden in soft morning sunshine.", "A shady garden under a thick cloud.",
                "A garden with patches of shadow and leaves bent by the breeze.",
                "A garden with sunlight breaking through the clouds.", "A quiet garden in warm sunshine.",
            )[n - 1]
        elif kind == "object":
            background = (
                "A room with early sunlight at the window.", "An open room in cloud shadow.",
                "A room with a strip of sunlight spreading from the window.",
                "A room with warm sunlight on the wooden floor.", "A quiet room in soft golden light.",
            )[n - 1]
        if kind == "fish":
            background = "Clear water with green weeds, smooth stones and an open sandy bottom."
        if _says(idea, "mưa") and n < 5 and place not in ("room", "water"):
            background = "Rain falling lightly. " + background
        props = [target] if target else []
        if target and kind == "vehicle" and n < 4:
            props = []
        if kind == "vehicle" and _says(idea, "chở quà"):
            props.append("gift")
        if move == "land_on" and kind == "bird":
            props.insert(0, "tree branch")
        for word, english in _PLOT_PROPS.items():
            if english in ("fallen branch", "fallen leaf", "tree branch", "flower", "rock") and _says(line, word):
                props.append(english)
        rows[n] = {
            "story_1": line, "title": f"Cảnh {n}", "key_term": plan.subject,
            "background_en": background,
            "props": [{"name_en": prop, "side": "right" if n != 2 else "left", "size": "medium"}
                      for prop in dict.fromkeys(approved_prop_code(name) or name for name in props)],
            "stage": {"place": place, "move": move, "view": ("wide", "medium", "wide", "medium", "close")[n - 1],
                      "light": light, **({"things": ["branch"]} if move == "land_on" else {})},
        }
    return rows


def _fallback_fact(plan: _Plan, n: int, line: str, move: str, *, sentence_limit: int | None = None) -> str:
    facts = plan.facts_of(n)
    if not facts:
        return line
    fact = facts[0].rstrip(".!")
    _, have, part = fact.partition(" có ")
    visible_part = _PART_START.match(ls._normal(part)) if have and not _PART_FUNCTION.search(ls._normal(fact)) else None
    action = line.rstrip(".!")
    if _subject_kind(plan.subject) == "bird" and visible_part and visible_part["part"] == "chân" and move == "land_on":
        tied = f"{action}, bám chắc bằng {part}."
    elif visible_part:
        tied = f"{action}, để lộ {part}."
    else:
        tied = f"{action}, và {fact[:1].lower() + fact[1:]}."
    if _fits_narration(plan, tied) and (sentence_limit is None or _count(tied) <= sentence_limit):
        return tied
    actor = _plot_actor(plan)
    kind = _subject_kind(plan.subject)
    verb = {
        "bird": "bay chậm", "fish": "bơi chậm", "insect": "bò chậm" if _CRAWLER.search(plan.subject) else "bay thấp",
        "walker": "đi chậm", "vehicle": "đi chậm", "person": "bước chậm",
        "object": "ở yên", "plant": "đung đưa",
    }[kind]
    if move in ("stay", "land_on"):
        verb = "đậu lại" if move == "land_on" else "ở yên" if kind in ("object", "plant") else "dừng lại"
    short = f"{actor.capitalize()} {verb}"
    if visible_part:
        compact = f"{short} với {part}."
    else:
        compact = f"{short}, và {fact[:1].lower() + fact[1:]}."
    if _fits_narration(plan, compact) and (sentence_limit is None or _count(compact) <= sentence_limit):
        return compact
    brief = plan.name or ("vật ấy" if kind == "object" else "nó")
    return f"Khi {brief} {verb}, {fact[:1].lower() + fact[1:]}."


def narration_failure_reason(
    plan: _Plan, n: int, lines: Sequence[str], scene: Mapping[str, Any], earlier: Sequence[str],
    *, approved: bool = False,
) -> str:
    text = " ".join(lines)
    if approved and (_count(text) > _APPROVED_MAX_WORDS
                     or any(_count(line) > _APPROVED_SENTENCE_WORDS for line in lines)):
        return "LENGTH"
    if _count(text) < ls.MIN_NARRATION_WORDS or not _fits_narration(plan, text):
        return "LENGTH"
    if approved:
        from story_writer.safety import hard_rule_categories
        if hard_rule_categories(text):
            return "SAFETY"
    if not _plot_has_terms(plan, n, text):
        return "FACT"
    if len(_FEELINGS.findall(ls._normal(text))) > 1:
        return "FEELINGS"
    for i, line in enumerate(lines):
        if issue := _plot_line_issues(plan, n, line):
            return issue[0]
        if findings := visual_findings(plan, n, line, scene, [*earlier, *lines[:i]]):
            return findings[0][0]
    return ""


def checked_narration(
    plan: _Plan, n: int, lines: Sequence[str], scene: Mapping[str, Any], earlier: Sequence[str],
    *, approved: bool = False,
) -> bool:
    return not narration_failure_reason(plan, n, lines, scene, earlier, approved=approved)


# A neutral beat is useful when the drawing evidence cannot support a more
# specific fallback action. Its scene still uses the existing staging fields.
_NEUTRAL_BEATS = (
    "{who} hiện rõ trong ánh sáng đầu ngày.",
    "Một khoảng tối dần phủ quanh {who}.",
    "Ánh sáng dịch dần về phía {who}.",
    "Vệt sáng vừa tới chỗ của {who}.",
    "Cuối cùng, {who} ở trong ánh sáng dịu.",
)


def _neutral_beat(plan: _Plan, n: int) -> str:
    line = _NEUTRAL_BEATS[n - 1].format(who=_plot_actor(plan))
    return line[:1].upper() + line[1:]


def checked_fallback(
    plan: _Plan, n: int, default: Mapping[str, Any], earlier: Sequence[str],
) -> dict[str, Any]:
    for beat in (default["story_1"], _neutral_beat(plan, n)):
        line = _fallback_fact(plan, n, beat, default["stage"]["move"])
        candidate = _plot_directions(plan, n, {
            **default, **dict.fromkeys(STORY_KEYS, ""), "story_1": line,
        }, default)
        if checked_narration(plan, n, [line], candidate, earlier):
            return candidate
    raise ls.LearningStoryError("LEARNING_SCRIPT_INVALID")


def log_fallback_usage(reasons: Mapping[int, set[str]]) -> None:
    if reasons:
        logging.getLogger("video_director").warning(
            "story_fallback_used scenes=%s codes=%s",
            ",".join(map(str, sorted(reasons))),
            ",".join(sorted(set().union(*reasons.values()))),
        )
