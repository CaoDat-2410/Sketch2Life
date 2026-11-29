"""The world behind the drawing in layers, with a ground line (FEAT-099 P4).

Two sources. A place can be drawn here, repeatably and without a model: the far layers drift slowly
while the ground holds still. Or it can be a painted picture from a set in which every picture has
been looked at: only entries marked ``APPROVED`` whose file is unchanged are used. A strip of ground
can lie in front of the feet.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from PIL import Image, ImageDraw, ImageOps

from sketch2life.domain.layer_places import PLACES

GROUND_LOWEST: Final = 0.82  # captions are burned below this line
GROUND_HIGHEST: Final = 0.62
_GROUND: Final = 0.79
MANIFEST: Final = "manifest.json"

Colour = tuple[int, int, int]


@dataclass(frozen=True)
class Layer:
    image: Image.Image  # RGBA, at least as wide as the frame plus twice the drift
    drift: float = 0.0  # pixels each way
    period: float = 24.0  # seconds


@dataclass(frozen=True)
class Backdrop:
    place: str
    ground_y: float  # where feet stand, as a share of the height
    size: tuple[int, int]
    layers: tuple[Layer, ...]  # far to near
    front: Image.Image | None = None  # RGBA, the frame's size, laid over the feet

    def at(self, seconds: float) -> Image.Image:
        picture = Image.new("RGB", self.size, (255, 255, 255))
        for layer in self.layers:
            spare = (layer.image.width - self.size[0]) // 2
            shift = round(layer.drift * math.sin(2 * math.pi * seconds / layer.period))
            picture.paste(layer.image, (shift - spare, 0), layer.image)
        return picture


# ----------------------------------------------------------------- drawn places
def _gradient(size: tuple[int, int], top: Colour, bottom: Colour) -> Image.Image:
    fade = Image.linear_gradient("L").resize(size)
    return Image.composite(
        Image.new("RGB", size, bottom), Image.new("RGB", size, top), fade
    ).convert("RGBA")


class _Painter:
    """Crayon-like shapes on one transparent layer."""

    def __init__(self, size: tuple[int, int], seed: str) -> None:
        self.width, self.height = size
        self.image = Image.new("RGBA", size, (0, 0, 0, 0))
        self.draw = ImageDraw.Draw(self.image)
        self.jitter = random.Random(seed)
        self.line = max(2, size[1] // 180)

    def shape(self, points: Sequence[tuple[float, float]], fill: Colour) -> None:
        """A filled outline in shares of the frame, waxy at its edge."""

        placed = [(x * self.width, y * self.height) for x, y in points]
        self.draw.polygon(placed, fill=(*fill, 255))
        edge = tuple(max(0, channel - 34) for channel in fill)
        for _pass in range(2):
            shaken = [
                (x + self.jitter.uniform(-1.5, 1.5), y + self.jitter.uniform(-1.5, 1.5))
                for x, y in [*placed, placed[0]]
            ]
            self.draw.line(shaken, fill=(*edge, 200), width=self.line, joint="curve")

    def blob(self, x: float, y: float, across: float, down: float, fill: Colour) -> None:
        around = [
            (
                x + across * math.cos(turn) * (1 + self.jitter.uniform(-0.07, 0.07)),
                y + down * math.sin(turn) * (1 + self.jitter.uniform(-0.07, 0.07)),
            )
            for turn in (2 * math.pi * step / 24 for step in range(24))
        ]
        self.shape(around, fill)

    def strokes(self, top: float, bottom: float, colour: Colour, count: int, reach: float) -> None:
        for _ in range(count):
            x = self.jitter.uniform(0, self.width)
            y = self.jitter.uniform(top * self.height, bottom * self.height)
            length = self.jitter.uniform(0.4, 1.0) * reach * self.height
            self.draw.line(
                (x, y, x + self.jitter.uniform(-0.4, 0.4) * length, y - length),
                fill=(*colour, 220),
                width=self.line,
            )


def _band(top: float, bottom: float, wave: float, jitter: random.Random) -> list[tuple]:
    """A strip across the whole layer with an uneven upper edge."""

    upper = [(step / 12 * 1.08 - 0.04, top + jitter.uniform(-wave, wave)) for step in range(13)]
    return [*upper, (1.04, bottom), (-0.04, bottom)]


def drawn_backdrop(place: str, size: tuple[int, int], seed: int = 7) -> Backdrop:
    """A place drawn on the CPU; the same call gives the same picture."""

    place = place if place in PLACES else "meadow"
    width, height = size
    spare = max(16, width // 40)
    wide = (width + 2 * spare, height)
    key = f"{place}/{seed}"
    jitter = random.Random(key)
    sky = {
        "water": ((92, 176, 222), (38, 108, 170)),
        "night": ((24, 32, 78), (66, 76, 130)),
        "room": ((250, 226, 192), (246, 214, 178)),
        "sky": ((130, 192, 242), (226, 244, 255)),
    }.get(place, ((176, 216, 246), (250, 247, 232)))
    layers = [Layer(_gradient(wide, *sky))]
    far, ground = _Painter(wide, key + "/far"), _Painter(wide, key + "/ground")
    front = _Painter(size, key + "/front")
    drift, period = spare * 0.35, 29.0
    horizon = _GROUND - 0.07
    if place in ("meadow", "garden", "road", "sky", "farm", "pond"):
        clouds = _Painter(wide, key + "/clouds")
        for x, y in ((0.12, 0.12), (0.52, 0.2), (0.86, 0.09)):
            for dx, dy, reach in ((-0.035, 0.012, 0.04), (0.0, -0.012, 0.055), (0.04, 0.01, 0.042)):
                clouds.blob(x + dx, y + dy, reach, reach * 1.1, (255, 255, 255))
        layers.append(Layer(clouds.image, spare * (0.9 if place == "sky" else 0.6), 23.0))
    if place == "meadow":
        far.shape(_band(horizon - 0.1, 1.02, 0.045, jitter), (160, 205, 150))
        ground.shape(_band(horizon, 1.02, 0.008, jitter), (150, 196, 96))
        ground.strokes(horizon + 0.04, 1.0, (112, 160, 72), 140, 0.025)
        front.strokes(_GROUND + 0.004, _GROUND + 0.018, (104, 152, 64), 70, 0.024)
    elif place == "garden":
        for index in range(9):
            far.blob(index / 8, horizon, 0.075, 0.09, (118, 178, 108))
        for _ in range(40):
            far.blob(jitter.random(), horizon + jitter.uniform(-0.05, 0.02), 0.008, 0.012,
                     jitter.choice([(240, 120, 150), (250, 200, 70), (170, 130, 220)]))
        ground.shape(_band(horizon + 0.03, 1.02, 0.006, jitter), (156, 200, 108))
        ground.strokes(horizon + 0.06, 1.0, (110, 160, 74), 110, 0.025)
        front.strokes(_GROUND + 0.004, _GROUND + 0.018, (104, 152, 64), 60, 0.022)
    elif place == "road":
        for index in range(7):
            left, tall = index / 7 + 0.02, jitter.uniform(0.1, 0.22)
            colour = jitter.choice([(238, 190, 150), (196, 208, 236), (232, 216, 150)])
            far.shape([(left, horizon), (left, horizon - tall), (left + 0.09, horizon - tall),
                       (left + 0.09, horizon)], colour)
        ground.shape(_band(horizon - 0.01, 1.02, 0.003, jitter), (168, 196, 120))
        ground.shape(_band(_GROUND - 0.035, _GROUND + 0.075, 0.003, jitter), (150, 150, 158))
        for index in range(10):
            left = index / 10
            ground.shape([(left, _GROUND + 0.032), (left + 0.045, _GROUND + 0.032),
                          (left + 0.045, _GROUND + 0.042), (left, _GROUND + 0.042)],
                         (250, 244, 210))
        front.strokes(_GROUND + 0.002, _GROUND + 0.01, (112, 112, 122), 40, 0.008)
    elif place == "water":
        for index in range(6):
            left = index / 6 + jitter.uniform(0.0, 0.08)
            far.draw.polygon(
                [(left * wide[0], 0), ((left + 0.04) * wide[0], 0),
                 ((left - 0.05) * wide[0], height), ((left - 0.12) * wide[0], height)],
                fill=(255, 255, 255, 26),
            )
        ground.shape(_band(0.9, 1.02, 0.014, jitter), (222, 200, 140))
        for index in range(14):
            ground.strokes(0.92, 0.93, (56, 130, 90), 2, 0.09 + 0.05 * (index % 3))
        drift, period = spare * 0.8, 11.0
    elif place == "sky":
        for x, y in ((0.3, 0.72), (0.74, 0.62)):
            for dx, reach in ((-0.05, 0.05), (0.0, 0.07), (0.055, 0.05)):
                far.blob(x + dx, y, reach, reach * 0.8, (246, 250, 255))
        drift, period = spare * 0.9, 19.0
    elif place == "night":
        for _ in range(60):
            x, y = jitter.random(), jitter.uniform(0.03, horizon - 0.08)
            far.blob(x, y, 0.0028, 0.005, (255, 240, 170))
        far.blob(0.84, 0.16, 0.05, 0.085, (250, 244, 200))
        ground.shape(_band(horizon, 1.02, 0.01, jitter), (62, 104, 90))
        ground.strokes(horizon + 0.04, 1.0, (46, 80, 72), 90, 0.022)
        front.strokes(_GROUND + 0.004, _GROUND + 0.016, (44, 78, 70), 50, 0.02)
        drift = spare * 0.15
    elif place == "forest":
        far.shape(_band(horizon - 0.24, 1.02, 0.07, jitter), (92, 140, 96))
        for index in range(11):
            x = index / 10 + jitter.uniform(-0.025, 0.025)
            thick = jitter.uniform(0.014, 0.024)
            far.shape([(x, horizon + 0.04), (x + 0.004, 0.0), (x + thick, 0.0),
                       (x + thick + 0.006, horizon + 0.04)], (126, 96, 70))
        for index in range(12):
            far.blob(index / 11, jitter.uniform(0.0, 0.14), 0.08, 0.13,
                     jitter.choice([(66, 124, 72), (84, 146, 80), (58, 108, 70)]))
        ground.shape(_band(horizon + 0.02, 1.02, 0.01, jitter), (132, 150, 84))
        ground.strokes(horizon + 0.05, 1.0, (92, 112, 58), 110, 0.028)
        front.strokes(_GROUND + 0.004, _GROUND + 0.02, (86, 106, 52), 70, 0.026)
        drift = spare * 0.2
    elif place == "farm":
        far.shape(_band(horizon - 0.07, 1.02, 0.03, jitter), (190, 210, 128))
        far.shape([(0.62, horizon), (0.62, horizon - 0.2), (0.71, horizon - 0.31),
                   (0.8, horizon - 0.2), (0.8, horizon)], (202, 78, 66))
        far.shape([(0.68, horizon), (0.68, horizon - 0.11), (0.74, horizon - 0.11),
                   (0.74, horizon)], (246, 232, 210))
        ground.shape(_band(horizon, 1.02, 0.004, jitter), (212, 180, 110))
        for index in range(11):
            x = index / 10
            ground.shape([(x, horizon + 0.02), (x, horizon - 0.07), (x + 0.012, horizon - 0.07),
                          (x + 0.012, horizon + 0.02)], (164, 122, 82))
        for rail in (0.05, 0.015):
            ground.shape([(-0.02, horizon - rail), (1.02, horizon - rail),
                          (1.02, horizon - rail + 0.012), (-0.02, horizon - rail + 0.012)],
                         (180, 138, 96))
        ground.strokes(horizon + 0.05, 1.0, (170, 138, 76), 120, 0.022)
        front.strokes(_GROUND + 0.004, _GROUND + 0.016, (164, 132, 70), 55, 0.02)
    elif place == "pond":
        far.shape(_band(0.47, 1.02, 0.02, jitter), (142, 190, 122))
        for _ in range(60):
            x = jitter.random()
            far.draw.line((x * wide[0], 0.53 * height, x * wide[0] + jitter.uniform(-5, 5),
                           jitter.uniform(0.4, 0.5) * height), fill=(100, 142, 76, 255),
                          width=far.line)
        ground.shape(_band(0.52, 1.02, 0.004, jitter), (108, 176, 214))
        for _ in range(26):
            x, y = jitter.random(), jitter.uniform(0.56, 0.73)
            ground.draw.line((x * wide[0], y * height, (x + 0.06) * wide[0], y * height),
                             fill=(196, 230, 244, 255), width=ground.line)
        for x, y in ((0.1, 0.62), (0.2, 0.7), (0.84, 0.66), (0.93, 0.58)):
            ground.blob(x, y, 0.045, 0.018, (96, 164, 92))
        ground.shape(_band(horizon + 0.04, 1.02, 0.008, jitter), (148, 188, 94))
        ground.strokes(horizon + 0.08, 1.0, (108, 150, 68), 70, 0.025)
        front.strokes(_GROUND + 0.004, _GROUND + 0.018, (104, 148, 64), 60, 0.022)
    else:  # room
        far.shape([(0.1, 0.16), (0.34, 0.16), (0.34, 0.46), (0.1, 0.46)], (176, 218, 246))
        far.shape([(0.215, 0.16), (0.225, 0.16), (0.225, 0.46), (0.215, 0.46)], (180, 130, 90))
        ground.shape(_band(horizon, 1.02, 0.001, jitter), (206, 160, 112))
        for index in range(1, 6):
            y = horizon + index * 0.048
            ground.draw.line((0, y * height, wide[0], y * height), fill=(176, 130, 88, 255),
                             width=ground.line)
        front.strokes(_GROUND + 0.002, _GROUND + 0.006, (176, 130, 88), 24, 0.006)
        drift = 0.0
    layers.append(Layer(far.image, drift, period))
    layers.append(Layer(ground.image))
    shown = front.image if front.image.getchannel("A").getbbox() else None
    return Backdrop(place, _GROUND, size, tuple(layers), shown)


# ----------------------------------------------------------------- painted pictures
def painted_backdrop(
    plate: Image.Image, ground_y: float, size: tuple[int, int], place: str = "meadow"
) -> Backdrop:
    """A painted picture, with its own ground drawn once more over the soles of the feet."""

    whole = ImageOps.fit(plate.convert("RGB"), size, Image.Resampling.LANCZOS).convert("RGBA")
    level = round(ground_y * size[1])
    top, bottom = max(0, level - 2), min(size[1], level + max(4, size[1] // 60))
    cover = Image.new("L", size, 0)
    for row in range(top, bottom):
        cover.paste(round(255 * min(1.0, (row - top + 1) / 4)), (0, row, size[0], row + 1))
    front = whole.copy()
    front.putalpha(cover)
    return Backdrop(place, ground_y, size, (Layer(whole),), front)


@dataclass(frozen=True, slots=True)
class Picture:
    picture_id: str
    place: str
    path: Path
    ground_y: float

    def backdrop(self, size: tuple[int, int]) -> Backdrop:
        with Image.open(self.path) as opened:
            return painted_backdrop(opened.convert("RGB"), self.ground_y, size, self.place)


def approved_entries(directory: Path) -> Iterator[tuple[dict, Path]]:
    """The entries of a set that a person approved and whose file is unchanged since."""

    try:
        entries = json.loads((directory / MANIFEST).read_text(encoding="utf-8"))["pictures"]
    except (OSError, ValueError, KeyError, TypeError):
        return
    root = directory.resolve()
    for entry in entries if isinstance(entries, list) else []:
        try:
            path = (root / entry["file"]).resolve()
            if (
                entry["status"] == "APPROVED"
                and path.is_relative_to(root)
                and hashlib.sha256(path.read_bytes()).hexdigest() == entry["sha256"]
            ):
                yield entry, path
        except (OSError, KeyError, TypeError, ValueError):
            continue


def load_reviewed(directory: Path) -> dict[str, list[Picture]]:
    """The approved pictures of a set by place; anything doubtful is left out."""

    found: dict[str, list[Picture]] = {}
    for entry, path in approved_entries(directory):
        try:
            place, ground = entry["place"], float(entry["ground_y"])
            if place not in PLACES or not GROUND_HIGHEST <= ground <= GROUND_LOWEST:
                continue
            found.setdefault(place, []).append(Picture(str(entry["id"]), place, path, ground))
        except (KeyError, TypeError, ValueError):
            continue
    return found


def _entries(directory: Path) -> list[dict]:
    path = directory / MANIFEST
    if not path.is_file():
        return []
    return json.loads(path.read_text(encoding="utf-8"))["pictures"]


def _write(directory: Path, entries: list[dict]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / MANIFEST).write_text(
        json.dumps({"pictures": entries}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def add_draft(
    directory: Path,
    picture_id: str,
    place: str,
    png: bytes,
    *,
    ground_y: float,
    provenance: Mapping[str, object],
) -> None:
    """Keep a newly painted picture as a draft, which the engine does not use."""

    keep_draft(directory, picture_id, png, provenance, place=place, ground_y=ground_y)


def keep_draft(
    directory: Path,
    picture_id: str,
    png: bytes,
    provenance: Mapping[str, object],
    **about: object,
) -> None:
    """A picture kept with its hash and origin, waiting for a person; ``about`` says what it is."""

    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{picture_id}.png").write_bytes(png)
    entry = {
        "id": picture_id, **about, "file": f"{picture_id}.png", "status": "DRAFT",
        "sha256": hashlib.sha256(png).hexdigest(), "provenance": dict(provenance),
    }
    _write(directory, [e for e in _entries(directory) if e["id"] != picture_id] + [entry])


def approve(
    generated: Path, product: Path, ids: Sequence[str], *, approved_by: str, on: str
) -> None:
    """Copy the named drafts into the product set, recorded as approved. Only a person decides."""

    drafts = {entry["id"]: entry for entry in _entries(generated)}
    kept = {entry["id"]: entry for entry in _entries(product)}
    chosen = [drafts[picture_id] for picture_id in ids]
    product.mkdir(parents=True, exist_ok=True)
    for entry in chosen:
        (product / entry["file"]).write_bytes((generated / entry["file"]).read_bytes())
        kept[entry["id"]] = {
            **entry, "status": "APPROVED", "approval": {"by": approved_by, "on": on}
        }
    _write(product, list(kept.values()))


def backdrop_for(
    place: str,
    size: tuple[int, int],
    key: str,
    pictures: Mapping[str, Sequence[Picture]] | None = None,
) -> Backdrop:
    """An approved picture of the place, the same one for the same ``key``; else a drawn one."""

    choices = (pictures or {}).get(place)
    if choices:
        number = int.from_bytes(hashlib.sha256(key.encode("utf-8")).digest()[:4], "big")
        return choices[number % len(choices)].backdrop(size)
    return drawn_backdrop(place, size)


__all__ = [
    "GROUND_HIGHEST", "GROUND_LOWEST", "Backdrop", "Layer", "Picture", "add_draft", "approve",
    "approved_entries", "backdrop_for", "drawn_backdrop", "keep_draft", "load_reviewed",
    "painted_backdrop",
]
