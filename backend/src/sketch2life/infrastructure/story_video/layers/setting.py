"""One scene's surroundings, made ready to draw: the picture behind (its view and light) and the
things of the story with the places they stand (FEAT-099 Rev 9).

The ground line stays where it is in every view, so feet and shadows agree with the picture.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Final

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

from sketch2life.domain.layer_stage import Stage
from sketch2life.infrastructure.story_video.layers.backdrop import (
    Backdrop,
    Picture,
    backdrop_for,
    painted_backdrop,
)
from sketch2life.infrastructure.story_video.layers.painted import PaintedProp, ScenePictures
from sketch2life.infrastructure.story_video.layers.things import HANGING, thing_picture

VIEW_SIZE: Final = {"wide": 0.62, "medium": 1.0, "close": 1.35}  # of the subject's usual size
_ZOOM: Final = {"wide": 1.0, "medium": 1.18, "close": 1.7}  # into the picture behind
_TRAVEL_ZOOM: Final = 1.18  # room to move the picture along while crossing
_SOFT: Final = 3.0  # blur behind a close subject, at 720 lines
_LOOKS: Final = (0.38, 0.62, 0.5)  # which part of the picture a scene shows
_PAN: Final = (0.3, 0.7)
# A night picture exists for open ground; other places are darkened.
_NIGHT_PICTURE_FOR: Final = ("meadow",)
_GRADE: Final = {"evening": ((255, 128, 60), 0.26, 0.92), "night": ((22, 32, 86), 0.5, 0.74)}
_HEIGHT: Final = {  # of the frame, in a medium view
    "flower": 0.27, "hive": 0.38, "branch": 0.26, "tree": 0.6, "nest": 0.17, "house": 0.42,
    "rock": 0.16, "bush": 0.24,
}
_THING_VIEW: Final = {"wide": 0.85, "medium": 1.0, "close": 1.2}
_SIDES: Final = (0.82, 0.16)  # the first thing ahead of the subject, a second one behind
_HUNG_AT: Final = 0.30
# FEAT-101: where painted props stand, and how tall they are in a medium view.
_PROP_HEIGHT: Final = {"small": 0.18, "medium": 0.30, "large": 0.45}
_PROP_AT: Final = {"left": 0.16, "right": 0.82, "middle": 0.68}
_PAINTED_GROUND: Final = 0.79
# No drawn thing stands in on a painting: a movement to a missing prop becomes one needing none.
_WITHOUT_GOAL: Final = {"go_to": "cross", "land_on": "enter"}
_NO_STRIP: Final = ("water", "sky")  # nothing grows in front of the feet there


@dataclass(frozen=True)
class Placed:
    name: str
    picture: Image.Image  # RGBA
    corner: tuple[int, int]


@dataclass
class Setting:
    stage: Stage
    backdrop: Backdrop
    size: tuple[int, int]
    zoom: float
    pan: tuple[float, float]  # the middle of the shown part, at the start and the end
    blur: float
    subject_size: float
    mirrored: bool  # the subject looks left, so the story runs to the left
    things: tuple[Placed, ...] = ()
    goal: tuple[float, float] | None = None  # shares of the frame, for a subject looking right
    painted: bool = False  # the picture behind was painted for this scene
    _kept: dict = field(default_factory=dict, repr=False)

    def _window(self, progress: float) -> tuple[float, float, float, float]:
        width, height = self.size
        start, end = self.pan
        middle = start + (end - start) * min(max(progress, 0.0), 1.0)
        left = min(max(middle - 0.5 / self.zoom, 0.0), 1.0 - 1.0 / self.zoom)
        ground = self.backdrop.ground_y
        top = ground - ground / self.zoom  # the ground line does not move
        return (
            left * width, top * height,
            (left + 1 / self.zoom) * width, (top + 1 / self.zoom) * height,
        )

    def _viewed(self, picture: Image.Image, progress: float) -> Image.Image:
        if self.zoom <= 1.0001:
            return picture
        return picture.resize(self.size, Image.Resampling.BILINEAR, box=self._window(progress))

    def behind(self, seconds: float, progress: float) -> Image.Image:
        """The picture behind the subject at one instant (a new image each time)."""

        still = all(layer.drift == 0 for layer in self.backdrop.layers) or self.blur > 0
        key = None
        if still and self.pan[0] == self.pan[1]:
            key = "behind"
            if key in self._kept:
                return self._kept[key].copy()
        picture = self._viewed(self.backdrop.at(0.0 if self.blur else seconds), progress)
        if self.blur > 0:
            picture = picture.filter(ImageFilter.GaussianBlur(self.blur))
        if key:
            self._kept[key] = picture
            return picture.copy()
        return picture

    def front(self, progress: float) -> Image.Image | None:
        """The strip of ground in front of the feet, seen the same way (not in a close view)."""

        if self.backdrop.front is None or self.stage.view == "close":
            return None
        return self._viewed(self.backdrop.front, progress)

    def shift(self, progress: float) -> int:
        """How far, in pixels, the things have moved with the picture behind them."""

        return round((self._window(0.0)[0] - self._window(progress)[0]) * self.zoom)


def _graded(picture: Image.Image, light: str) -> Image.Image:
    colour, share, brightness = _GRADE[light]
    shown = picture.convert("RGBA")
    alpha = shown.getchannel("A")
    flat = shown.convert("RGB")
    flat = Image.blend(flat, Image.new("RGB", flat.size, colour), share)
    result = ImageEnhance.Brightness(flat).enhance(brightness).convert("RGBA")
    result.putalpha(alpha)
    return result


def _lit(backdrop: Backdrop, light: str) -> Backdrop:
    layers = tuple(
        type(layer)(_graded(layer.image, light), layer.drift, layer.period)
        for layer in backdrop.layers
    )
    front = None if backdrop.front is None else _graded(backdrop.front, light)
    return Backdrop(backdrop.place, backdrop.ground_y, backdrop.size, layers, front)


def _standing(
    props: Sequence[PaintedProp], stage: Stage, size: tuple[int, int], ground: float,
    mirrored: bool,
) -> tuple[tuple[Placed, ...], tuple[float, float] | None]:
    """Painted props on the ground, each at a side of its own, and what the story goes to."""

    width, height = size
    placed: list[Placed] = []
    targets: dict[str, tuple[float, float]] = {}
    free = ["right", "left", "middle"]
    for index, prop in enumerate(props[: len(free)]):
        side = "right" if index == 0 else (prop.side if prop.side in free else free[0])
        free.remove(side)
        tall = max(8, round(height * _PROP_HEIGHT[prop.size] * _THING_VIEW[stage.view]))
        wide = max(1, round(prop.picture.width * tall / prop.picture.height))
        if wide > width * 0.4:
            tall, wide = max(8, round(tall * width * 0.4 / wide)), round(width * 0.4)
        picture = prop.picture.resize((wide, tall), Image.Resampling.LANCZOS)
        if stage.light != "day":
            picture = _graded(picture, stage.light)
        across = _PROP_AT[side]
        top = round(height * (ground + 0.012)) - tall
        left = min(max(round(width * across - wide / 2), 0), width - wide)
        if mirrored:
            picture = ImageOps.mirror(picture)
            left = width - left - wide
        placed.append(Placed(prop.name, picture, (left, top)))
        targets[side] = (across, (top + 0.2 * tall) / height)
    goal = next((targets[side] for side in ("right", "middle", "left") if side in targets), None)
    return tuple(placed), goal if stage.goal is not None else None


def setting_for(
    stage: Stage,
    scene_index: int,
    size: tuple[int, int],
    *,
    key: str,
    facing: str | None = None,
    pictures: Mapping[str, Sequence[Picture]] | None = None,
    painted_things: Mapping[str, Image.Image] | None = None,
    painted: ScenePictures | None = None,
) -> Setting:
    """The surroundings of one scene. ``key`` keeps one video's pictures the same from scene to
    scene; approved paintings (``pictures``, ``painted_things``) take the place of drawn ones.
    What was painted for this scene (``painted``) comes first: its background was painted in the
    scene's light, and its props stand in the place of the drawn things.
    """

    painting = painted is not None and painted.background is not None
    props = () if painted is None else painted.props
    if painting and stage.action in _WITHOUT_GOAL and (not props or stage.goal is None):
        stage = replace(stage, action=_WITHOUT_GOAL[stage.action], goal=None)
    if painting:
        backdrop = painted_backdrop(painted.background, _PAINTED_GROUND, size, stage.place)
        if stage.place in _NO_STRIP:
            backdrop = replace(backdrop, front=None)
    else:
        night_picture = stage.light == "night" and stage.place in _NIGHT_PICTURE_FOR
        backdrop = backdrop_for("night" if night_picture else stage.place, size, key, pictures)
        if stage.light != "day" and not night_picture:
            backdrop = _lit(backdrop, stage.light)
    mirrored = facing == "left"
    # A painting enlarged far looks soft, and it is the scene: never blurred away.
    zoom = _ZOOM[stage.view] if not painting else min(_ZOOM[stage.view], _ZOOM["medium"])
    if stage.action == "cross":
        zoom = max(zoom, _TRAVEL_ZOOM)
        pan = _PAN[::-1] if mirrored else _PAN
    else:
        look = _LOOKS[scene_index % len(_LOOKS)]
        pan = (look, look)
    width, height = size
    placed: list[Placed] = []
    goal = None
    props = () if painted is None else painted.props
    if props:
        standing, goal = _standing(props, stage, size, backdrop.ground_y, mirrored)
        placed.extend(standing)
    for number, name in enumerate(() if props or painting else stage.things[: len(_SIDES)]):
        tall = max(8, round(height * _HEIGHT[name] * _THING_VIEW[stage.view]))
        painted = (painted_things or {}).get(name)
        if painted is None:
            picture = thing_picture(name, tall)
        else:
            wide = max(1, round(painted.width * tall / painted.height))
            picture = painted.convert("RGBA").resize((wide, tall), Image.Resampling.LANCZOS)
        if stage.light != "day":
            picture = _graded(picture, stage.light)
        across = _SIDES[number]
        if name in HANGING:
            top = round(height * _HUNG_AT - tall / 2)
            target = (across, _HUNG_AT + 0.12 * tall / height)
        else:
            top = round(height * (backdrop.ground_y + 0.012)) - tall
            target = (across, (top + 0.2 * tall) / height)
        left = round(width * across - picture.width / 2)
        left = min(max(left, 0), width - picture.width)
        if mirrored:
            picture = ImageOps.mirror(picture)
            left = width - left - picture.width
        placed.append(Placed(name, picture, (left, top)))
        if name == stage.goal:
            goal = target
    return Setting(
        stage=stage,
        backdrop=backdrop,
        size=size,
        zoom=zoom,
        pan=pan,
        blur=_SOFT * height / 720 if stage.view == "close" and not painting else 0.0,
        subject_size=VIEW_SIZE[stage.view],
        mirrored=mirrored,
        things=tuple(placed),
        goal=goal,
        painted=painting,
    )


__all__ = ["Placed", "Setting", "VIEW_SIZE", "setting_for"]
