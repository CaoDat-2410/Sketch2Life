"""Subject recognition and available staging directions."""

from __future__ import annotations

from typing import TYPE_CHECKING
import re

import learning_story as ls

if TYPE_CHECKING:
    from story_writer.plan import _Plan


_NONLIVING = re.compile(
    r"\b(?:ô tô|xe|tàu|thuyền|máy bay|robot|bóng|cốc|ly|bàn|ghế|đồng hồ|đèn|bút|sách|cặp|nhà|ô|dù)\b"
)


def _nonliving(subject: str) -> bool:
    return bool(_NONLIVING.search(ls._normal(subject)))


_AQUATIC = re.compile(r"\b(?:cá|tôm|sứa|fish|shrimp|jellyfish)\b")


_BIRD = re.compile(r"\b(?:chim|vịt|gà|cú mèo|vẹt|thiên nga|bird|duck|chicken|owl|parrot|swan)\b")


_VEHICLE = re.compile(r"\b(?:ô tô|xe|tàu|thuyền|máy bay|car|bus|bicycle|truck|train|tractor|boat|plane)\b")


_AIR_VEHICLE = re.compile(r"\b(?:máy bay|plane|airplane)\b")


_WATER_VEHICLE = re.compile(r"\b(?:thuyền|tàu thủy|tàu biển|boat|ship)\b")


_INSECT = re.compile(r"\b(?:ong|bướm|chuồn chuồn|kiến|bọ|châu chấu|ruồi|muỗi|bee|butterfly|dragonfly|ant|beetle|insect)\b")


_CRAWLER = re.compile(r"\b(?:kiến|ant|sâu|caterpillar)\b")


_PLANT = re.compile(r"\b(?:cây(?! cầu\b)|bông hoa|hoa hướng dương|flower|plant|tree)\b")


_WALKER = re.compile(
    r"\b(?:chó|mèo|ngựa|bò|trâu|lợn|heo|dê|cừu|voi|hươu|thỏ|"
    r"gấu|sư tử|hổ|rùa|dog|cat|horse|cow|pig|bear|rabbit|deer)\b"
)


def _subject_kind(subject: str) -> str:
    from story_writer.checks import _says

    subject = ls._normal(subject)
    for pattern, kind in (
        (_BIRD, "bird"), (_AQUATIC, "fish"), (_VEHICLE, "vehicle"), (_PLANT, "plant"),
        (_WALKER, "walker"), (_INSECT, "insect"), (_CRAWLER, "insect"),
    ):
        if pattern.search(subject):
            return kind
    words = set(ls._words(subject))
    if _says(subject, "bạn nhỏ") or words & (ls._PERSON_WORDS | {"girl", "boy", "person", "child", "human", "woman", "man"}):
        return "person"
    return "object"


_TRAVEL = ("enter", "cross", "go_to", "stay", "leave")


_FLIGHT = (*_TRAVEL, "rise", "descend")

# Stage action names come from the renderer contract. The parity test reads
# layer_stage.py and layer_rig.py because the worker image is standalone.
FAMILY_ACTIONS = {
    "walker4": (*_TRAVEL, "wag"),
    "walker2": (*_TRAVEL, "wave"),
    "flyer": (*_FLIGHT, "land_on"),
    "swimmer": _FLIGHT,
    "vehicle": _TRAVEL,
    "static": ("stay", "bob"),
}

KIND_FAMILIES = {
    "walker": "walker4", "person": "walker2", "bird": "flyer",
    "insect": "flyer", "crawler": "walker4", "fish": "swimmer",
    "vehicle": "vehicle", "plant": "static", "object": "static",
}

# Family spellings used at the backend adapter. A single rig can serve
# several story kinds, and some subjects use a whole drawing without a rig.
RENDERER_FAMILIES = {
    "walker4": "legs", "walker2": "person", "flyer": "wings",
    "swimmer": "swim", "vehicle": "wheels", "static": "static",
}


def motion_family(subject: str) -> str:
    kind = _subject_kind(subject)
    if kind == "insect" and _CRAWLER.search(ls._normal(subject)):
        kind = "crawler"
    return KIND_FAMILIES[kind]


_PLOT_DIRECTIONS = {
    "walker": (FAMILY_ACTIONS[KIND_FAMILIES["walker"]],
               "Walk, trot, stop, go around an object or wag the tail if present.",
               "Muốn sang bãi cỏ → lối vướng cành khô → đi vòng → tới bãi → thong thả dạo."),
    "bird": (FAMILY_ACTIONS[KIND_FAMILIES["bird"]],
             "Flap, fly across, rise, descend or land on a branch.",
             "Tìm chỗ nghỉ → cành thấp rung → bay lên tìm cành khác → đáp xuống → nghỉ yên."),
    "fish": (FAMILY_ACTIONS[KIND_FAMILIES["fish"]],
             "Wag the tail, swim across, rise or dive, and stop underwater.",
             "Tìm góc nước êm → dòng nước làm rong che lối → bơi vòng qua rong → tới gần đá → nghỉ ở đó."),
    "insect": (_FLIGHT, "Fly across, up or down, and stop near a flower. A crawler can walk or crawl and stop.",
               "Tìm một bông hoa → gió làm lệch đường bay → hạ thấp → đến gần hoa → nghỉ bên hoa."),
    "person": (FAMILY_ACTIONS[KIND_FAMILIES["person"]],
               "Step forward, walk, stop, stand beside an object or wave.",
               "Muốn ngắm hoa → lá rơi che lối → bước sang lối bên → đến khóm hoa → vẫy tay chào."),
    "vehicle": (FAMILY_ACTIONS[KIND_FAMILIES["vehicle"]],
                "A road vehicle rolls, moves slowly, turns and stops. A boat glides and a plane flies.",
                "Xe cần đến cuối đường → cành chắn lối → lăn bánh qua lối bên → tới nơi → đỗ yên."),
    "plant": (FAMILY_ACTIONS[KIND_FAMILIES["plant"]], "Stay put, lean or sway gently in the wind.",
              "Cây đón nắng → mây khuất nắng → cành đung đưa khi gió đưa mây đi → nắng về → cây thôi lay."),
    "object": (("stay",), "Stay still. Light, shadows and viewpoint may change around the object.",
               "Một món đồ cần hiện rõ → bóng che mất → nắng dịch tới → thấy rõ món đồ → ánh ấm còn đọng lại."),
}


_CRAWLER_DIRECTION = (
    _TRAVEL, "Crawl along the ground, go around a small object, then stop.",
    "Tìm một chỗ râm → lá chắn lối → bò vòng mép lá → tới bóng mát → nghỉ ở đó.",
)


def _plot_direction(plan: _Plan) -> tuple[tuple[str, ...], str, str]:
    kind = _subject_kind(plan.subject)
    if kind == "insect" and _CRAWLER.search(ls._normal(plan.subject)):
        return _CRAWLER_DIRECTION
    return _PLOT_DIRECTIONS[kind]


# go_to and land_on additionally need a target; the renderer may restrict travel.
TRAVEL_ACTIONS = frozenset({"enter", "cross", "leave", "go_to", "land_on", "rise", "descend"})
IN_PLACE_ACTIONS = frozenset({"stay", "bob", "wag", "wave"})
# Mirrored from the renderer; parity is checked without importing backend at runtime.
PACES = {'stroll': (0.07, 0.75), 'walk': (0.11, 0.6), 'run': (0.2, 0.4)}
ENGINE_TRAVEL_VERBS = {'đi dạo': 'stroll', 'dạo chơi': 'stroll', 'dạo quanh': 'stroll', 'bò đi': 'stroll', 'bơi chậm': 'stroll', 'bay chậm': 'stroll', 'lượn': 'stroll', 'đi bộ': 'walk', 'bước đi': 'walk', 'đi tới': 'walk', 'đi đến': 'walk', 'đi tiếp': 'walk', 'đi về phía': 'walk', 'đi qua': 'walk', 'đi ra': 'walk', 'đi vào': 'walk', 'đi tìm': 'walk', 'đi khắp': 'walk', 'tiến tới': 'walk', 'tiến đến': 'walk', 'lại gần': 'walk', 'đi thật': 'walk', 'đi cẩn thận': 'walk', 'đi chậm': 'walk', 'đi từ từ': 'walk', 'đi thong thả': 'walk', 'đi nhẹ nhàng': 'walk', 'đi chầm chậm': 'walk', 'đi lên': 'walk', 'đi xuống': 'walk', 'đi theo': 'walk', 'đi dọc': 'walk', 'đi quanh': 'walk', 'đi vòng': 'walk', 'đi sang': 'walk', 'đi trên': 'walk', 'đi thẳng': 'walk', 'đi mãi': 'walk', 'bước tới': 'walk', 'bước ra': 'walk', 'bước vào': 'walk', 'bước qua': 'walk', 'bước lên': 'walk', 'rảo bước': 'walk', 'tìm đến': 'walk', 'bơi': 'walk', 'bay': 'walk', 'lăn bánh': 'walk', 'chạy': 'run', 'phóng': 'run', 'đi nhanh': 'run', 'bơi nhanh': 'run', 'bay nhanh': 'run', 'bay lên': '-', 'máy bay': '-', 'bể bơi': '-', 'hồ bơi': '-', 'áo bơi': '-', 'đồ bơi': '-', 'strolls': 'stroll', 'wanders': 'stroll', 'crawls': 'stroll', 'glides': 'stroll', 'walks': 'walk', 'walk': 'walk', 'steps': 'walk', 'goes': 'walk', 'swims': 'walk', 'flies': 'walk', 'drives': 'walk', 'rolls': 'walk', 'runs': 'run', 'run': 'run', 'races': 'run', 'dashes': 'run', 'hurries': 'run', 'gallops': 'run', 'trots': 'run', 'zooms': 'run'}
IN_PLACE_VERBS = {'stay': ('đứng', 'đứng yên', 'dừng lại', 'ngồi', 'nhìn', 'ngắm', 'thấy', 'nghỉ', 'thở', 'stands', 'stops', 'looks', 'sees', 'rests', 'sits'), 'wag': ('vẫy đuôi', 'ngoe nguẩy', 'wags'), 'wave': ('vẫy tay', 'giơ tay chào', 'waves'), 'bob': ('nhún nhảy', 'lắc lư', 'gật gù', 'bobs', 'nods', 'sways'), 'play': ('chơi', 'đùa', 'lăn bóng', 'mổ', 'plays', 'pecks'), 'land_on': ('đậu', 'đáp xuống', 'lands', 'perches'), 'rise': ('bay lên', 'cất cánh', 'ngoi lên', 'rises', 'takes off')}
NOT_SHOWN = ('nhảy', 'leo', 'trèo', 'ăn', 'uống', 'ngủ', 'nằm', 'cười', 'khóc', 'hát', 'sủa', 'kêu', 'đào', 'cầm', 'ôm', 'ném', 'mở', 'đóng', 'quay đầu', 'jumps', 'climbs', 'eats', 'drinks', 'sleeps', 'lies down', 'sings', 'barks', 'digs', 'holds', 'throws', 'turns round')
ENGINE_VERBS = {
    "travel": tuple(verb for verb, pace in ENGINE_TRAVEL_VERBS.items() if pace in PACES),
    "in_place": tuple(verb for verbs in IN_PLACE_VERBS.values() for verb in verbs),
    "not_shown": NOT_SHOWN,
}
TRAVEL_VERBS = ENGINE_VERBS["travel"]


# Mirrored from the renderer (parity is tested): said with a travel verb, these mean the subject is not
# travelling now; a heard travel verb turns these stage actions into a way across the picture.
NOT_TRAVELLING = (
    "dừng", "đứng yên", "đứng lại", "ngừng", "không đi", "không chạy", "muốn", "thích", "sẽ",
    "đã đi", "đã chạy", "stops", "stopped", "wants to", "likes to", "will",
)
STANDING_ACTIONS = ("stay", "wag", "bob", "enter", "cross")
# Families whose subject can travel across the picture (legs, wheels, person, wings, swim).
TRAVELLING_FAMILIES = frozenset({"walker4", "walker2", "flyer", "swimmer", "vehicle"})
# Motion words the engine does not know: the subject would only rest while one is spoken.
UNLISTED_MOTION_STEMS = ("đi", "bước", "lội", "trườn", "băng", "phi", "lao", "bò", "di chuyển", "tiến", "rảo")
# Nouns that contain a motion stem but name no movement.
MOTION_NOUNS = ("lối đi", "đường đi", "chuyến đi", "bước chân", "bước đầu", "lối bò", "đường bay",
                "đi chơi")  # "đi chơi": the engine hears "chơi" and plays
_GOAL_PLACES = ("đường", "bãi cỏ", "đồng cỏ", "vườn", "rừng", "ao", "hồ", "bầu trời", "phòng", "nông trại")
_GOAL = re.compile(
    r"\b(?:đi|chạy|bơi|bay|lăn bánh|bước)\s+(?:ra|tới|đến|vào|sang|về)\s+(?:"
    + "|".join(map(re.escape, _GOAL_PLACES)) + r")\b"
)


def _spoken(text: str) -> str:
    return " ".join(ls._words(text))


def _says_any(spoken: str, phrases: tuple[str, ...]) -> bool:
    return any(f" {phrase} " in f" {spoken} " for phrase in phrases)


def goal_travel(text: str) -> str | None:
    """A travel phrase with a destination ("đi ra đường") that says the subject goes there now."""

    spoken = _spoken(text)
    if _says_any(spoken, NOT_TRAVELLING):
        return None
    match = _GOAL.search(spoken)
    return match[0] if match else None


def unlisted_motion(text: str, subjects: tuple[str, ...] = ()) -> str | None:
    """The first motion word right after the character that the engine neither travels nor shows.

    Only a motion word said of the character counts (preceded by its name or kind word, or opening
    the sentence): "bay đi", "đi ngủ" and "đi cùng" are not the character's own movement.
    """

    spoken = _spoken(text)
    if _says_any(spoken, NOT_TRAVELLING):
        return None
    padded = f" {spoken} "
    known = (*MOTION_NOUNS, *ENGINE_VERBS["travel"], *ENGINE_VERBS["in_place"], *ENGINE_VERBS["not_shown"],
             *(verb for verb, pace in ENGINE_TRAVEL_VERBS.items() if pace not in PACES))
    for phrase in sorted(known, key=len, reverse=True):
        padded = padded.replace(f" {phrase} ", "  ")
    owners = {word for subject in subjects for word in ls._words(subject)}
    for stem in UNLISTED_MOTION_STEMS:
        for match in re.finditer(f" {re.escape(stem)} ", padded):
            before = padded[:match.start()].split()
            if not before or before[-1] in owners:
                return stem
    return None


def unsupported_motion(text: str, action: str, family: str = "walker4") -> str | None:
    """Find travel words that the engine cannot show with this stage action.

    The engine turns a heard travel verb under stay, wag or bob into a way across the picture,
    but only for a subject that can travel; a wave or a plant does not move.
    """

    if action not in IN_PLACE_ACTIONS:
        return None
    if _says_any(_spoken(text), NOT_TRAVELLING):
        return None
    if action in STANDING_ACTIONS and family in TRAVELLING_FAMILIES:
        return None
    text = ls._normal(text)
    for verb in sorted(ENGINE_TRAVEL_VERBS, key=len, reverse=True):
        if re.search(r"\b" + re.escape(verb) + r"\b", text):
            if ENGINE_TRAVEL_VERBS[verb] in PACES:
                return verb
            text = re.sub(r"\b" + re.escape(verb) + r"\b", " ", text)
    return None


# The prop codes the owner approved (G3 decision): the only values of a template's Prop column.
APPROVED_PROPS = (
    "flower", "flower_bush", "puddle", "dry_branch", "white_pebble", "perch_branch", "seaweed",
    "fallen_leaves", "rainbow", "cloud", "raindrops", "market_stall", "ball",
)
_PROP_WORDS = (
    ("dry_branch", ("dry branch", "fallen branch", "dry twig")),
    ("perch_branch", ("tree branch", "branch", "perch", "bough")),
    ("flower_bush", ("flower bush", "bush", "shrub")),
    ("flower", ("yellow flower", "red flower", "flower", "blossom")),
    ("puddle", ("puddle", "pool of water")),
    ("white_pebble", ("white pebble", "pebble", "stone", "rock")),
    ("seaweed", ("seaweed", "weeds", "weed", "reeds", "reed")),
    ("fallen_leaves", ("fallen leaves", "fallen leaf", "leaves", "leaf")),
    ("rainbow", ("rainbow",)),
    ("cloud", ("clouds", "cloud")),
    ("raindrops", ("raindrops", "raindrop", "rain", "drops")),
    ("market_stall", ("market stalls", "market stall", "stalls", "stall")),
    ("ball", ("ball",)),
)


def approved_prop_code(name: str) -> str | None:
    """The approved prop code a free prop name stands for; ``None`` when no approved code fits."""

    words = " ".join(re.findall(r"[a-z]+", name.casefold().replace("_", " ")))
    if words.replace(" ", "_") in APPROVED_PROPS:
        return words.replace(" ", "_")
    for code, names in _PROP_WORDS:
        if any(f" {candidate} " in f" {words} " for candidate in names):
            return code
    return None
