"""The things a story names (FEAT-099 Rev 9): painted ones a person approved, or drawn here in
crayon-like shapes until then.

A drawn thing is the same for the same call. A painted one is a picture on plain paper, cut from it
when loaded; only entries marked ``APPROVED`` whose file is unchanged are used.
"""

from __future__ import annotations

import functools
import hashlib
import math
import random
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Final

from PIL import Image, ImageDraw

from sketch2life.domain.layer_stage import THINGS
from sketch2life.infrastructure.story_video.layers.art import cut_subject, paper_mask
from sketch2life.infrastructure.story_video.layers.backdrop import approved_entries, keep_draft

Colour = tuple[int, int, int]
_SCALE: Final = 2  # drawn larger and reduced, for a soft edge
# Hung in the air; the others stand on the ground.
HANGING: Final = ("hive", "branch")


class _Crayon:
    def __init__(self, width: int, height: int, seed: str) -> None:
        self.width, self.height = width, height
        self.image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        self.draw = ImageDraw.Draw(self.image)
        self.jitter = random.Random(seed)
        self.line = max(3, height // 45)

    def shape(self, points: list[tuple[float, float]], fill: Colour) -> None:
        """A filled, outlined shape given in shares of the picture, its edge a little uneven."""

        placed = [(x * self.width, y * self.height) for x, y in points]
        self.draw.polygon(placed, fill=(*fill, 255))
        edge = tuple(max(0, channel - 70) for channel in fill)
        for _pass in range(2):
            shaken = [
                (x + self.jitter.uniform(-2, 2), y + self.jitter.uniform(-2, 2))
                for x, y in [*placed, placed[0]]
            ]
            self.draw.line(shaken, fill=(*edge, 220), width=self.line, joint="curve")

    def blob(self, x: float, y: float, across: float, down: float, fill: Colour) -> None:
        self.shape(
            [
                (
                    x + across * math.cos(turn) * (1 + self.jitter.uniform(-0.06, 0.06)),
                    y + down * math.sin(turn) * (1 + self.jitter.uniform(-0.06, 0.06)),
                )
                for turn in (2 * math.pi * step / 22 for step in range(22))
            ],
            fill,
        )

    def stem(self, points: list[tuple[float, float]], colour: Colour, thick: float) -> None:
        self.draw.line(
            [(x * self.width, y * self.height) for x, y in points],
            fill=(*colour, 255), width=max(2, round(thick * self.height)), joint="curve",
        )


def _flower(pen: _Crayon) -> None:
    pen.stem([(0.5, 0.97), (0.47, 0.7), (0.5, 0.45)], (86, 140, 70), 0.04)
    pen.blob(0.34, 0.72, 0.16, 0.06, (112, 168, 82))
    pen.blob(0.66, 0.66, 0.16, 0.06, (112, 168, 82))
    for step in range(6):
        turn = 2 * math.pi * step / 6
        pen.blob(0.5 + 0.22 * math.cos(turn), 0.3 + 0.18 * math.sin(turn), 0.17, 0.13,
                 (238, 112, 150))
    pen.blob(0.5, 0.3, 0.14, 0.11, (250, 204, 72))


def _hive(pen: _Crayon) -> None:
    pen.stem([(0.98, 0.04), (0.55, 0.12), (0.5, 0.2)], (128, 90, 58), 0.07)
    for x, y in ((0.72, 0.08), (0.33, 0.12), (0.88, 0.17)):
        pen.blob(x, y, 0.15, 0.07, (104, 156, 80))
    for index, half in enumerate((0.2, 0.3, 0.34, 0.29, 0.18)):
        pen.blob(0.5, 0.28 + index * 0.14, half, 0.09, (226, 168, 66))
    pen.blob(0.5, 0.68, 0.09, 0.08, (84, 52, 24))


def _branch(pen: _Crayon) -> None:
    pen.stem([(0.99, 0.45), (0.55, 0.55), (0.06, 0.6)], (134, 96, 62), 0.12)
    pen.stem([(0.6, 0.55), (0.42, 0.28)], (134, 96, 62), 0.07)
    for x, y in ((0.4, 0.22), (0.2, 0.45), (0.7, 0.34), (0.5, 0.74), (0.82, 0.68), (0.12, 0.76)):
        pen.blob(x, y, 0.12, 0.13, (110, 166, 84))


def _tree(pen: _Crayon) -> None:
    pen.shape([(0.43, 0.98), (0.45, 0.55), (0.55, 0.55), (0.58, 0.98)], (140, 100, 66))
    for x, y, across in ((0.32, 0.42, 0.26), (0.68, 0.42, 0.26), (0.5, 0.24, 0.3),
                         (0.5, 0.46, 0.28)):
        pen.blob(x, y, across, 0.19, (96, 158, 82))


def _nest(pen: _Crayon) -> None:
    pen.shape([(0.04, 0.45), (0.96, 0.45), (0.82, 0.86), (0.5, 0.96), (0.18, 0.86)],
              (170, 122, 70))
    for _ in range(26):
        y = pen.jitter.uniform(0.46, 0.82)
        x = pen.jitter.uniform(0.12, 0.7)
        pen.stem([(x, y), (x + pen.jitter.uniform(0.1, 0.26), y + pen.jitter.uniform(-0.08, 0.08))],
                 (120, 82, 44), 0.018)
    for x in (0.36, 0.52, 0.66):
        pen.blob(x, 0.42, 0.08, 0.1, (228, 238, 240))


def _house(pen: _Crayon) -> None:
    pen.shape([(0.14, 0.97), (0.14, 0.46), (0.86, 0.46), (0.86, 0.97)], (240, 214, 170))
    pen.shape([(0.05, 0.48), (0.5, 0.08), (0.95, 0.48)], (206, 96, 78))
    pen.shape([(0.42, 0.97), (0.42, 0.68), (0.58, 0.68), (0.58, 0.97)], (150, 104, 70))
    for left in (0.21, 0.65):
        pen.shape([(left, 0.58), (left + 0.14, 0.58), (left + 0.14, 0.72), (left, 0.72)],
                  (164, 208, 238))


def _rock(pen: _Crayon) -> None:
    pen.shape([(0.04, 0.96), (0.1, 0.62), (0.3, 0.4), (0.62, 0.34), (0.86, 0.56), (0.97, 0.96)],
              (158, 156, 152))
    pen.stem([(0.34, 0.52), (0.45, 0.66), (0.42, 0.78)], (112, 110, 108), 0.02)


def _bush(pen: _Crayon) -> None:
    for x, y, across, down in ((0.24, 0.72, 0.22, 0.24), (0.74, 0.72, 0.23, 0.24),
                               (0.5, 0.52, 0.28, 0.34), (0.5, 0.76, 0.34, 0.22)):
        pen.blob(x, y, across, down, (100, 160, 84))
    for x, y in ((0.34, 0.5), (0.62, 0.44), (0.72, 0.68), (0.42, 0.72)):
        pen.blob(x, y, 0.035, 0.04, (230, 90, 100))


# name -> (drawer, width as a share of the height)
_DRAWN: Final = {
    "flower": (_flower, 0.75), "hive": (_hive, 0.95), "branch": (_branch, 1.5),
    "tree": (_tree, 0.85), "nest": (_nest, 1.45), "house": (_house, 1.05),
    "rock": (_rock, 1.4), "bush": (_bush, 1.35),
}


@functools.lru_cache(maxsize=64)
def _drawn(name: str, height: int) -> Image.Image:
    drawer, wide = _DRAWN[name]
    pen = _Crayon(round(height * wide) * _SCALE, height * _SCALE, f"thing/{name}")
    drawer(pen)
    return pen.image.resize((round(height * wide), height), Image.Resampling.LANCZOS)


def thing_picture(name: str, height: int) -> Image.Image:
    """The thing, ``height`` pixels tall (RGBA)."""

    return _drawn(name, height).copy()


def add_thing_draft(
    directory: Path, picture_id: str, thing: str, png: bytes, *, provenance: Mapping[str, object]
) -> None:
    """Keep a newly painted thing as a draft, which the engine does not use."""

    keep_draft(directory, picture_id, png, provenance, thing=thing)


def load_reviewed_things(directory: Path) -> dict[str, list[Image.Image]]:
    """The approved painted things of a set, cut from their paper; anything doubtful is left out."""

    found: dict[str, list[Image.Image]] = {}
    for entry, path in approved_entries(directory):
        thing = entry.get("thing")
        if thing not in THINGS:
            continue
        try:
            with Image.open(path) as opened:
                picture = opened.convert("RGB")
        except (OSError, ValueError):
            continue
        art = cut_subject(picture, paper_mask(picture))
        if not art.whole_card:  # nothing to cut out would cover the scene with paper
            found.setdefault(thing, []).append(art.image.convert("RGBA"))
    return found


def things_for(
    found: Mapping[str, Sequence[Image.Image]], key: str
) -> dict[str, Image.Image]:
    """One picture of each thing, the same one for the same ``key``."""

    chosen = {}
    for thing, pictures in found.items():
        if pictures:
            digest = hashlib.sha256(f"{key}/{thing}".encode()).digest()
            chosen[thing] = pictures[int.from_bytes(digest[:4], "big") % len(pictures)]
    return chosen


__all__ = [
    "HANGING", "add_thing_draft", "load_reviewed_things", "thing_picture", "things_for",
]
