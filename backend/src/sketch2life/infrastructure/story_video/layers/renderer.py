"""Draws a planned scene: background, effects, the child's subject, then what explains the fact.

The subject is only placed, scaled, turned and revealed, and the parts that pass their check are
turned where they join; nothing repaints it. Highlights go behind it and labels beside what is
taught. With a scene's setting, the camera's distance, the light, the things named and the way the
subject goes come from it. The same input gives the same frames.
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Final

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from sketch2life.application.video_pipeline.ports import VideoPipelineError
from sketch2life.domain.layer_moves import SETS_OFF, move_at
from sketch2life.domain.layer_places import grounded
from sketch2life.domain.layer_rig import Walk, plan_walk
from sketch2life.domain.layer_scene import INVITATION_TEXT, Box, Event, LayerScene, stacked
from sketch2life.infrastructure.story_video.layers.art import SubjectArt
from sketch2life.infrastructure.story_video.layers.backdrop import Backdrop
from sketch2life.infrastructure.story_video.layers.bend import build_bending_rig
from sketch2life.infrastructure.story_video.layers.parts import PartMask
from sketch2life.infrastructure.story_video.layers.rig import build_rig
from sketch2life.infrastructure.story_video.layers.setting import Setting
from sketch2life.infrastructure.story_video.layers.stage import default_background, draw_effect

_FONTS: Final = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
)
_RAMP_MS: Final = 300
_REVEAL_MS: Final = 1_500
_ZOOM: Final = 0.3
_RING_MS: Final = 2_000  # a ring points the eye, then goes
_ABOVE: Final = 0.45  # pieces higher than this share of the subject are numbered above it
_SIDE: Final = 0.35  # stacked pieces this near a side of the subject are numbered beside it
_MAX_WIDTH: Final = 0.52  # the subject's largest share of the frame
_MAX_HEIGHT: Final = 0.60
_GROUND: Final = 0.80  # the feet stand above the captions
_LABEL_FLOOR: Final = 0.82  # captions are burned below this line
_FADE_MS: Final = 350  # one scene turns into the next
_AIR: Final = 0.07  # a flyer or swimmer rests this far over the ground line
_NEARER: Final = (0.025, 0.06)  # a close subject sits this much lower: on the ground, in the air
# Effects that only decorate; a painted picture needs none.
_DECORATION: Final = ("sparkles", "stars", "clouds", "leaves")
_SPOT_SAMPLES: Final = 60  # moments looked at when a label's places are chosen
_BESIDE: Final = (0, 1, 2, 11, 3, 4, 5)  # the places next to what a label names
_HEADROOM: Final = 0.03
_BOB: Final = {"float": 56, "hop": 82, "travel": 8}  # how high a motion lifts, at 1280 wide
_TAUGHT: Final = ("part", "count")
_SET_OFF_AT: Final = 0.5  # share of a scene that teaches before the subject goes away
_BEFORE_LEAVING_MS: Final = 900  # the last thing taught has at least this long
_WITH_PICTURE: Final = ("use", "change", "compare")
_YELLOW: Final = (255, 188, 0)
_INK: Final = (35, 35, 55)
_ORANGE: Final = (214, 100, 0)

Rect = tuple[float, float, float, float]


@dataclass
class RenderReport:
    frames: int = 0
    outside_frame: int = 0
    subject_boxes: list[tuple[int, int, int, int]] = field(default_factory=list)
    labels: int = 0
    label_over_taught: int = 0
    label_over_subject: int = 0
    taught_under_captions: int = 0  # frames where the explained part reached the caption area
    rings: int = 0  # rings drawn, one per frame and ringed event
    numbers_shown: list[int] = field(default_factory=list)
    number_places: dict[int, tuple[float, float]] = field(default_factory=dict)  # on screen, last
    number_points: dict[int, tuple[float, float]] = field(default_factory=dict)  # where lines end
    number_radius: float = 0.0
    numbers_over_subject: int = 0  # numbers that had to be drawn over the drawing
    zoom: float = 1.0  # the nearest the camera came
    cut_by_camera: int = 0  # frames where moving in left part of the subject outside
    texts: set[str] = field(default_factory=set)
    label_spots: list[int] = field(default_factory=list)  # which place each drawn label took
    motion_scale: float = 1.0  # below 1: movement was made smaller to keep the subject in the frame
    rig: str = "NO_FAMILY"  # "ok" when parts move on their own, else why they stay still
    walked_px: float = 0.0


def _best_move(
    covered: Sequence[Sequence[float]], totals: Sequence[float], group: Sequence[int]
) -> tuple[float, int, int, int]:
    """The least cover with one move between two places of ``group``: the cover, the moment of the
    move, and the places before and after it. A move never comes right at the start or the end.
    """

    moves = []
    for split in range(_SPOT_SAMPLES // 6, _SPOT_SAMPLES - _SPOT_SAMPLES // 6):
        before = {place: sum(covered[place][:split]) for place in group}
        first = min(group, key=before.__getitem__)
        second = min(group, key=lambda place: totals[place] - before[place])
        moves.append((before[first] + totals[second] - before[second], split, first, second))
    least = min(move[0] for move in moves)
    tied = [move for move in moves if move[0] <= least]
    return tied[len(tied) // 2]  # the middle of the moments that serve as well


def _ease(value: float) -> float:
    value = min(max(value, 0.0), 1.0)
    return value * value * (3 - 2 * value)


def _window(ms: float, start: int, end: int, ramp: int = _RAMP_MS) -> float:
    """0 outside a time window, 1 inside it, eased over ``ramp`` at both ends."""

    return _ease((ms - start + ramp) / ramp) * _ease((end + ramp - ms) / ramp)


def _overlaps(a: Rect, b: Rect) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


class LayerRenderer:
    def __init__(
        self,
        art: SubjectArt,
        *,
        background: Image.Image | None = None,
        backdrop: Backdrop | None = None,
        pictures: Mapping[str, Image.Image] | None = None,
        family: str | None = None,
        parts: Mapping[str, Sequence[Box]] | None = None,
        masks: Sequence[PartMask] | None = None,
        facing: str | None = None,
        size: tuple[int, int] = (1280, 720),
        fps: int = 24,
        font_path: str | None = None,
    ) -> None:
        self.size = size
        self.fps = fps
        width, height = size
        scale = min(width * _MAX_WIDTH / art.image.width, height * _MAX_HEIGHT / art.image.height)
        self._subject = art.image.resize(
            (max(1, round(art.image.width * scale)), max(1, round(art.image.height * scale))),
            Image.Resampling.LANCZOS,
        )
        self._backdrop = backdrop
        ground = _GROUND if backdrop is None else backdrop.ground_y
        self._home = (
            (width - self._subject.width) // 2,
            round(height * ground) - self._subject.height,
        )
        if background is None:
            self._background = default_background(size)
        else:
            self._background = _cover(background.convert("RGB"), size)
        self._pictures = {}
        for role, picture in (pictures or {}).items():
            shown = picture.convert("RGBA")
            shown.thumbnail((round(width * 0.24), round(height * 0.36)), Image.Resampling.LANCZOS)
            self._pictures[role] = shown
        path = font_path or next((item for item in _FONTS if Path(item).is_file()), None)
        if path is None:
            raise VideoPipelineError("LAYER_FONT_UNAVAILABLE")
        self._font = ImageFont.truetype(path, max(14, round(height * 0.052)))
        self._number_font = ImageFont.truetype(path, max(14, round(height * 0.056)))
        self._glows: dict[Box, tuple[Image.Image, int]] = {}
        # Found masks (over the subject's own box) bend; boxes alone turn rigid pieces.
        if masks is None:
            self._rig, self._rig_status = build_rig(self._subject, family, parts or {})
        else:
            self._rig, self._rig_status = build_bending_rig(
                self._subject, family, masks, art.paper, facing
            )
        self._walks: list[tuple[int, float, Walk]] = []  # start ms, walked before, walk
        self._lift = 0  # pixels the subject stands higher, to leave room for a row of numbers
        self._setting: Setting | None = None
        self._view = 1.0  # the subject's size in this scene's view
        self._after = 0.0  # share of the scene before the subject sets off
        self._stage_walk: tuple[float, Walk] | None = None  # start ms and the walk of the way
        self._size_now: tuple[float, float] = self._subject.size  # as shown in the last pose
        self._feet_now = 0.0  # the ground under the subject in the last pose
        self.report = RenderReport(rig=self._rig_status)

    def rest_layer(self) -> tuple[Image.Image, tuple[int, int]]:
        """The subject as it stands when nothing moves it, and where."""

        return self._subject, self._home

    # ------------------------------------------------------------- movement
    def _pose(
        self, scene: LayerScene, ms: float, limit: float, *, held_in: bool = True
    ) -> tuple[Image.Image, int, int, tuple[int, int]]:
        """The subject layer of one instant, the corner it is pasted at and the corner of the
        drawing inside it.
        """

        moving = next(
            (e for e in scene.events if e.template == "move" and e.start_ms <= ms < e.end_ms), None
        )
        if moving is not None:
            motion, amount = moving.motion, _ease((ms - moving.start_ms) / _RAMP_MS)
        else:
            held = max(
                (_window(ms, e.start_ms, e.end_ms) for e in scene.events if e.template != "move"),
                default=0.0,
            )
            motion, amount = scene.motion, 1.0 - held
        rig = self._rig
        setting = self._setting
        way = None if setting is None else self._way(scene, ms)
        size = 1.0 if way is None else self._view * way[2]
        if rig is not None and rig.family == "legs" and motion == "travel":
            if moving is None or setting is not None:
                motion = "rest"  # feet on the ground do not drift
            elif any(start == moving.start_ms for start, _before, _walk in self._walks):
                motion = "walk"
        amount *= limit
        seconds, unit = ms / 1000, self.size[0] / 1280
        dx = dy = angle = 0.0
        stretch = 1.0
        if motion == "travel":
            dx = 120 * unit * amount * math.sin(2 * math.pi * seconds / 6)
            dy = -8 * unit * amount * abs(math.sin(2 * math.pi * 1.5 * seconds))
        elif motion == "float":
            dx = 50 * unit * amount * math.sin(2 * math.pi * seconds / 7)
            dy = unit * amount * (-30 + 24 * math.sin(2 * math.pi * seconds / 3))
        elif motion == "hop":
            phase = (seconds / 1.2) % 1.0
            if phase < 0.7:
                rise = phase / 0.7
                dy = -80 * unit * amount * 4 * rise * (1 - rise)  # constant gravity
            else:
                stretch = 1 - 0.05 * amount * math.sin(math.pi * (phase - 0.7) / 0.3)
        elif motion == "sway":
            angle = 4 * amount * math.sin(2 * math.pi * seconds / 2.5)
        elif motion == "spin":
            angle = -360 * seconds / 6 * amount
        if motion == "rest" or amount < 0.1:
            # Move the intact drawing gently even while an explanation holds the pose.
            dy -= 2 * unit * (1 - math.cos(2 * math.pi * seconds / 3))
        if setting is not None:
            if motion == "travel":
                dx = 0.0  # the way through the scene is the movement over the ground
            dx, dy = dx * size, dy * size
        aside = max(
            (
                _window(ms, e.start_ms + _RAMP_MS, e.end_ms - _RAMP_MS)
                for e in scene.events
                if e.template in _WITH_PICTURE
            ),
            default=0.0,
        )
        dx -= 0.14 * self.size[0] * aside  # make room for the picture
        walking: tuple[Walk, float] | None = None
        gone = 0.0
        for start, before, walk in self._walks:
            if ms >= start:
                walking = walk, (ms - start) / 1000
                gone = before + walk.body((ms - start) / 1000)
        if rig is not None and rig.facing == "left":
            gone = -gone
        dx += gone
        if way is None:
            centre_x = self._home[0] + self._subject.width / 2 + dx
            feet = self._home[1] - self._lift + self._subject.height
            rolled = dx
        else:
            if self._stage_walk is not None and ms >= self._stage_walk[0]:
                walking = self._stage_walk[1], (ms - self._stage_walk[0]) / 1000
            centre_x = way[0] * self.size[0] + dx
            feet = way[1] * self.size[1] - self._lift
            rolled = ((way[0] - self._way(scene, 0)[0]) * self.size[0] + dx) / size
        stage_action = None if setting is None else setting.stage.action
        travelling = walking is not None and 0 < walking[1] < walking[0].moving_seconds
        if way is not None and not travelling and stage_action in ("enter", "cross", "go_to"):
            before = self._way(scene, max(0, ms - 30))[0]
            after = self._way(scene, min(scene.duration_ms, ms + 30))[0]
            travelling = abs(after - before) > 1e-5
        if travelling or stage_action in ("bob", "wag"):
            dy -= 8 * unit * amount * abs(math.sin(2 * math.pi * seconds / 1.1))
        layer = self._parts(walking, motion, amount, seconds, rolled)
        wide, tall = self._subject.width * size, self._subject.height * size
        height = max(1, round(tall * stretch))
        if abs(size - 1) > 1e-4 or abs(stretch - 1) > 1e-4:
            layer = layer.resize(
                (max(1, round(layer.width * size)), max(1, round(layer.height * size * stretch))),
                Image.Resampling.BICUBIC,
            )
        base_y = feet + dy
        centre_y = base_y - height / 2
        if abs(angle) > 1e-3:
            if motion == "sway":  # turn about the foot
                radians = math.radians(angle)
                centre_x -= math.sin(radians) * height / 2
                centre_y = base_y - math.cos(radians) * height / 2
            layer = layer.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
        corner = (round(centre_x - wide / 2), round(centre_y - height / 2))
        x, y = round(centre_x - layer.width / 2), round(centre_y - layer.height / 2)
        if way is not None:  # a way near an edge never takes the subject out of the picture
            box = layer.getchannel("A").getbbox() or (0, 0, layer.width, layer.height)
            across = max(-(x + box[0]), 0) + min(self.size[0] - (x + box[2]), 0)
            down = max(-(y + box[1]), 0) + min(self.size[1] - (y + box[3]), 0) if held_in else 0
            x, y = x + across, y + down
            corner = (corner[0] + across, corner[1] + down)
        self._size_now = (wide, tall)
        self._feet_now = feet
        return layer, x, y, corner

    # ------------------------------------------------------------- the stage
    def _level(self) -> tuple[float, float]:
        """Where the subject of this scene rests, as a share of the height, and how much lower than
        usual a close view puts it.
        """

        setting = self._setting
        ground = setting.backdrop.ground_y
        standing = self._on_ground
        nearer = _NEARER[0 if standing else 1] if setting.stage.view == "close" else 0.0
        return (ground if standing else ground - _AIR), nearer

    def _way(self, scene: LayerScene, ms: float) -> tuple[float, float, float]:
        """Middle, feet and size of the subject at one instant of a staged scene."""

        setting = self._setting
        x, base, depth = move_at(
            setting.stage.action,
            ms / scene.duration_ms,
            grounded=self._on_ground,
            ground=setting.backdrop.ground_y,
            goal=setting.goal,
            after=self._after,
            near=setting.painted,
        )
        base += self._level()[1] * min(max((depth - 0.3) / 0.7, 0.0), 1.0)
        tall = self._subject.height * self._view * depth + self._bob(scene) * depth + self._lift
        base = max(base, tall / self.size[1] + _HEADROOM)  # its way never takes it over the top
        return (1 - x if setting.mirrored else x), base, depth

    def _bob(self, scene: LayerScene) -> float:
        """The room above the subject that its own movement uses."""

        return _BOB.get(scene.motion, 4) * self.size[0] / 1280

    def _taught_first(self, scene: LayerScene) -> LayerScene:
        """In a scene that takes the subject away, what is taught comes before it sets off."""

        taught = [event for event in scene.events if event.template in _TAUGHT]
        if not taught or self._setting.stage.action not in SETS_OFF:
            return scene
        self._after = _SET_OFF_AT
        leaves = round(_SET_OFF_AT * scene.duration_ms)
        latest = max(event.start_ms for event in taught)
        room = max(leaves - _BEFORE_LEAVING_MS, 0)
        closer = min(1.0, room / latest) if latest else 1.0
        events = [
            replace(event, start_ms=round(event.start_ms * closer))
            if event.template in _TAUGHT else event
            for event in scene.events
        ]
        events.sort(key=lambda event: event.start_ms)
        ends = [following.start_ms for following in events[1:]] + [scene.duration_ms]
        return replace(
            scene,
            events=tuple(
                replace(event, end_ms=min(end, leaves) if event.template in _TAUGHT else end)
                for event, end in zip(events, ends, strict=True)
            ),
        )

    def _largest(self, scene: LayerScene) -> float:
        """The view's size of the subject, made smaller if it or its numbers would not fit."""

        radius, gap = self._number_sizes()
        row = 2 * (radius + gap)
        height = self.size[1]
        level, nearer = self._level()
        base = (level + nearer) * height
        margin = _HEADROOM * height
        bob = self._bob(scene)
        rooms = [base - margin - bob]
        for event in scene.events:
            if event.template == "count" and event.boxes and self._side_of(event.boxes) is None:
                below = self._numbers_below(event.boxes)
                rooms.append((height * _LABEL_FLOOR if below else base) - row - margin - bob)
        return min(
            self._setting.subject_size,
            min(rooms) / self._subject.height,
            0.9 * self.size[0] / self._subject.width,
        )

    def _plan_stage_walk(self, scene: LayerScene) -> tuple[float, Walk] | None:
        """Steps for the part of the scene in which a subject with legs goes across."""

        rig = self._rig
        if rig is None or rig.family != "legs":
            return None
        steps = 40
        ways = [self._way(scene, scene.duration_ms * i / steps) for i in range(steps + 1)]
        moving = [i for i in range(steps) if abs(ways[i + 1][0] - ways[i][0]) > 0.002]
        if not moving:
            return None
        first, last = moving[0], moving[-1] + 1
        size = self._view * sum(way[2] for way in ways[first : last + 1]) / (last + 1 - first)
        walk = plan_walk(
            distance=abs(ways[last][0] - ways[first][0]) * self.size[0] / size,
            duration=scene.duration_ms * (last - first) / steps / 1000,
            legs=rig.leg_count,
            leg_length=rig.leg_length,
        )
        return None if walk is None else (scene.duration_ms * first / steps, walk)

    def _parts(
        self,
        walking: tuple[Walk, float] | None,
        motion: str,
        amount: float,
        seconds: float,
        dx: float,
    ) -> Image.Image:
        """The subject with its moving parts as they are at this instant."""

        rig = self._rig
        if rig is None:
            return self._subject
        if rig.family == "legs":
            if walking:
                return rig.walking(*walking)
            if self._setting is not None and self._setting.stage.action == "wag" and hasattr(rig, "wagging"):
                return rig.wagging(seconds, amount)
            return rig.walking(None, 0.0)
        if rig.family == "wheels":
            return rig.rolling(dx)
        return rig.waving(seconds, amount if motion == "float" else 0.0)

    def _plan_walks(self, scene: LayerScene) -> list[tuple[int, float, Walk]]:
        """A walk for each movement over the ground, as far as there is room ahead."""

        rig = self._rig
        if rig is None or rig.family != "legs":
            return []
        left = self._home[0]
        room = left if rig.facing == "left" else self.size[0] - left - self._subject.width
        room -= self.size[0] * 0.02
        walks: list[tuple[int, float, Walk]] = []
        walked = 0.0
        for event in scene.events:
            if event.template != "move" or event.motion != "travel":
                continue
            walk = plan_walk(
                distance=room - walked,
                duration=(event.end_ms - event.start_ms) / 1000,
                legs=rig.leg_count,
                leg_length=rig.leg_length,
            )
            if walk is not None:
                walks.append((event.start_ms, walked, walk))
                walked += walk.distance
        return walks

    def _inside(
        self, layer: Image.Image, x: int, y: int, _corner: tuple[int, int] | None = None
    ) -> bool:
        box = layer.getchannel("A").getbbox() or (0, 0, 0, 0)
        return (
            x + box[0] >= 0
            and y + box[1] >= 0
            and x + box[2] <= self.size[0]
            and y + box[3] <= self.size[1]
        )

    def _motion_limit(self, scene: LayerScene, count: int) -> float:
        """The largest share of the planned movement that keeps the subject in the frame at every
        instant.
        """

        for limit in (1.0, 0.5, 0.25):
            if all(
                self._inside(*self._pose(scene, index * 1000 / self.fps, limit, held_in=False))
                for index in range(0, count, 2)
            ):
                return limit
        return 0.0

    # ------------------------------------------------------------- frames
    def _stage(self, scene: LayerScene, setting: Setting | None) -> LayerScene:
        """Make ready for a scene, with its setting or as a plain one; the scene as it is drawn."""

        self._setting, self._after, self._lift = setting, 0.0, 0
        self._spots: dict[tuple[int, str], tuple[int, float, int]] = {}  # a label's places
        self._on_ground = self._standing(scene)
        if setting is not None:
            scene = self._taught_first(scene)
        self._view = 1.0 if setting is None else self._largest(scene)
        self._size_now = self._subject.size
        self._lift = self._room_for_numbers(scene)
        return scene

    def frames(
        self,
        scene: LayerScene,
        setting: Setting | None = None,
        *,
        after: Image.Image | None = None,
    ) -> Iterator[Image.Image]:
        """The frames of a scene, turning from ``after`` (the picture before it) when given."""

        scene, count = self._ready(scene, setting)
        for index in range(count):
            ms = index * 1000 / self.fps
            picture = self._frame(scene, ms, self.report.motion_scale)
            if after is not None and ms < _FADE_MS:
                picture = Image.blend(after.convert("RGB"), picture, _ease(ms / _FADE_MS))
            yield picture

    def last_frame(self, scene: LayerScene, setting: Setting | None = None) -> Image.Image:
        """The picture a scene ends on, without drawing the ones before it (FEAT-101)."""

        scene, count = self._ready(scene, setting)
        return self._frame(scene, (count - 1) * 1000 / self.fps, self.report.motion_scale)

    def _ready(self, scene: LayerScene, setting: Setting | None) -> tuple[LayerScene, int]:
        """A scene staged with its movements planned, and its number of frames."""

        count = round(scene.duration_ms * self.fps / 1000)
        scene = self._stage(scene, setting)
        if setting is None:
            self._walks, self._stage_walk = self._plan_walks(scene), None
            walked = sum(walk.distance for _start, _before, walk in self._walks)
        else:
            self._walks, self._stage_walk = [], self._plan_stage_walk(scene)
            walked = 0.0 if self._stage_walk is None else self._stage_walk[1].distance
        self.report = RenderReport(
            motion_scale=self._motion_limit(scene, count),
            rig=self._rig_status,
            walked_px=walked,
        )
        return scene, count

    def still(
        self, scene: LayerScene, ms: float, setting: Setting | None = None
    ) -> Image.Image:
        """One instant of a scene with its picture and labels, the subject not moving by itself."""

        self._walks, self._stage_walk = [], None
        scene = self._stage(scene, setting)
        self.report = RenderReport(rig=self._rig_status)
        return self._frame(scene, ms, 0.0)

    # ------------------------------------------------------------- numbers
    def _number_sizes(self) -> tuple[float, float]:
        """The radius of a number and the gap around it."""

        radius = max(11.0, self.size[1] * 0.044)
        return radius, radius * 0.3

    def _numbers_below(self, boxes: Sequence[Box]) -> bool:
        return sum((box[1] + box[3]) / 2 for box in boxes) / len(boxes) >= _ABOVE

    def _room_for_numbers(self, scene: LayerScene) -> int:
        """How far the subject is raised so that a row of numbers fits under it all scene."""

        radius, gap = self._number_sizes()
        if self._setting is None:
            base, top = self._home[1] + self._subject.height, self._home[1]
        else:
            base = sum(self._level()) * self.size[1]
            top = math.floor(base - self._subject.height * self._view)
        wanted = 0.0
        for event in scene.events:
            if (
                event.template == "count"
                and event.boxes
                and self._side_of(event.boxes) is None  # a column beside needs no room under
                and self._numbers_below(event.boxes)
            ):
                wanted = max(wanted, base + 2 * (radius + gap) - self.size[1] * _LABEL_FLOOR)
        return max(0, min(math.ceil(wanted), top))

    def _number_row(
        self, parts: Sequence[Rect], boxes: Sequence[Box], shown: Rect
    ) -> list[tuple[float, float]]:
        """A place for every piece's number, in one row beside the drawing, in the pieces' order."""

        width, height = self.size
        radius, gap = self._number_sizes()
        under = shown[3] + gap + radius
        over = shown[1] - gap - radius
        fits_under = under + radius <= height * _LABEL_FLOOR + 1
        fits_over = over - radius >= 0
        if self._numbers_below(boxes):
            level = under if fits_under else over if fits_over else None
        else:
            level = over if fits_over else under if fits_under else None
        if level is None:  # no room on either side: kept in the frame, over the drawing
            level = min(max(under, radius), height * _LABEL_FLOOR - radius)
        step = 2 * radius + gap
        across: list[float] = []
        for left, _top, right, _bottom in parts:
            wanted = max((left + right) / 2, radius)
            across.append(wanted if not across else max(wanted, across[-1] + step))
        limit = width - radius
        for index in range(len(across) - 1, -1, -1):  # back inside the frame, keeping the order
            across[index] = min(across[index], limit)
            limit = across[index] - step
        return [(x, level) for x in across]

    def _side_of(self, boxes: Sequence[Box]) -> str | None:
        """``left`` or ``right`` when the pieces lie one over another at that side of the drawing,
        where a row of numbers under them would put two numbers on one piece.
        """

        if not stacked(boxes):
            return None
        middle = sum(box[0] + box[2] for box in boxes) / (2 * len(boxes))
        return "left" if middle < _SIDE else "right" if middle > 1 - _SIDE else None

    def _number_column(
        self, parts: Sequence[Rect], side: str, shown: Rect
    ) -> list[tuple[float, float]] | None:
        """A place for every piece's number beside the drawing, about level with its piece;
        ``None`` when that side has no room.
        """

        width, height = self.size
        radius, gap = self._number_sizes()
        x = shown[0] - gap - radius if side == "left" else shown[2] + gap + radius
        step = 2 * radius + gap
        floor = height * _LABEL_FLOOR - radius
        if not radius <= x <= width - radius or radius + step * (len(parts) - 1) > floor:
            return None
        order = sorted(range(len(parts)), key=lambda index: parts[index][1] + parts[index][3])
        wanted = [(parts[index][1] + parts[index][3]) / 2 for index in order]
        levels = [wanted[0]]
        for level in wanted[1:]:
            levels.append(max(level, levels[-1] + step))
        # Spread about the middle of the pieces, then kept inside the frame.
        lift = (sum(levels) - sum(wanted)) / len(levels)
        lift = max(min(lift, levels[0] - radius), levels[-1] - floor)
        places = [(x, 0.0)] * len(parts)
        for index, level in zip(order, levels, strict=True):
            places[index] = (x, level - lift)
        return places

    def _tip(self, box: Box, side: str) -> tuple[float, float]:
        """The drawn point of a piece furthest to ``side``, as shares of the subject."""

        width, height = self._subject.size
        left, top = round(box[0] * width), round(box[1] * height)
        crop = self._subject.getchannel("A").crop(
            (left, top, round(box[2] * width), round(box[3] * height))
        )
        drawn = crop.point(lambda value: 255 if value >= 128 else 0)
        found = drawn.getbbox()
        if found is None:
            return box[0] if side == "left" else box[2], (box[1] + box[3]) / 2
        x = found[0] if side == "left" else found[2] - 1
        column = drawn.crop((x, 0, x + 1, drawn.height)).getbbox()
        return (left + x + 0.5) / width, (top + (column[1] + column[3]) / 2) / height

    def _standing(self, scene: LayerScene) -> bool:
        """Does the subject of this scene stand on the backdrop's ground?"""

        if self._setting is not None:
            place = self._setting.stage.place
        elif self._backdrop is not None:
            place = self._backdrop.place
        else:
            return False
        family = None if self._rig is None else self._rig.family
        return grounded(scene.motion, family, place)

    def _shadow(self, picture: Image.Image, shown: Rect) -> None:
        """A soft patch on the ground under the subject, smaller the higher it is."""

        level = self._feet_now
        tall = max(shown[3] - shown[1], 1.0)
        near = 1 - 0.45 * min(max(level - shown[3], 0.0) / (0.4 * tall), 1.0)
        across = (shown[2] - shown[0]) * 0.56 * near
        size = min(self._size_now[0] / self._subject.width, 1.0)
        down = max(5.0 * size, self.size[1] * 0.022 * size) * near
        middle = (shown[0] + shown[2]) / 2
        left, top = math.floor(middle - across) - 8, math.floor(level - down) - 8
        patch = Image.new("L", (math.ceil(2 * across) + 16, math.ceil(2 * down) + 16), 0)
        ImageDraw.Draw(patch).ellipse(
            (8, 8, patch.width - 8, patch.height - 8), fill=round(80 * near)
        )
        patch = patch.filter(ImageFilter.GaussianBlur(3))
        picture.paste((30, 40, 30), (left, top, left + patch.width, top + patch.height), patch)

    def _frame(self, scene: LayerScene, ms: float, limit: float) -> Image.Image:
        setting = self._setting
        progress = ms / scene.duration_ms
        if setting is not None:
            picture = setting.behind(ms / 1000, progress)
            along = setting.shift(progress)
            for thing in setting.things:
                at = (thing.corner[0] + along, thing.corner[1])
                picture.paste(thing.picture, at, thing.picture)
        elif self._backdrop is None:
            picture = self._background.copy()
        else:
            picture = self._backdrop.at(ms / 1000)
        active = [event for event in scene.events if event.start_ms <= ms < event.end_ms]
        held = max((_window(ms, e.start_ms, e.end_ms) for e in scene.events), default=0.0)
        draw = ImageDraw.Draw(picture)
        if setting is None or not setting.painted or scene.effect not in _DECORATION:
            draw_effect(draw, scene.effect, ms / 1000, self.size, 1.0 - 0.65 * held)
        layer, x, y, corner = self._pose(scene, ms, limit)
        box = layer.getchannel("A").getbbox() or (0, 0, layer.width, layer.height)
        shown: Rect = (x + box[0], y + box[1], x + box[2], y + box[3])
        for event in active:
            self._behind(picture, event, ms, shown, corner)
        if scene.reveal and ms < _REVEAL_MS:
            layer = _revealed(layer, ms / _REVEAL_MS)
        if self._on_ground:
            self._shadow(picture, shown)
        picture.paste(layer, (x, y), layer)
        front = None
        if self._on_ground:
            front = self._backdrop.front if setting is None else setting.front(progress)
        if front is not None:
            picture.paste(front, (0, 0), front)
        for event in active:
            self._picture(picture, event, ms)
        zoom, origin = self._camera(active, ms, corner, shown)
        if zoom > 1.0001:
            width, height = self.size
            window = (origin[0], origin[1], origin[0] + width / zoom, origin[1] + height / zoom)
            picture = picture.resize(self.size, Image.Resampling.BILINEAR, box=window)

        def on_screen(rect: Rect) -> Rect:
            return (
                (rect[0] - origin[0]) * zoom,
                (rect[1] - origin[1]) * zoom,
                (rect[2] - origin[0]) * zoom,
                (rect[3] - origin[1]) * zoom,
            )

        draw = ImageDraw.Draw(picture)
        for event in active:
            self._explain(draw, scene, event, ms, on_screen, shown, corner)
        seen = on_screen(shown)
        self.report.zoom = max(self.report.zoom, zoom)
        if zoom > 1.0001 and (
            seen[0] < -1 or seen[1] < -1
            or seen[2] > self.size[0] + 1 or seen[3] > self.size[1] + 1
        ):
            self.report.cut_by_camera += 1
        if scene.invitation and scene.invitation[0] <= ms < scene.invitation[1]:
            self._label(draw, INVITATION_TEXT, on_screen(shown), on_screen(shown))
        report = self.report
        report.frames += 1
        report.subject_boxes.append(
            (round(shown[0]), round(shown[1]), round(shown[2]), round(shown[3]))
        )
        if shown[0] < 0 or shown[1] < 0 or shown[2] > self.size[0] or shown[3] > self.size[1]:
            report.outside_frame += 1
        return picture

    # ------------------------------------------------------------- templates
    def _part_rect(self, box: Box, corner: tuple[int, int]) -> Rect:
        width, height = self._size_now
        return (
            corner[0] + box[0] * width,
            corner[1] + box[1] * height,
            corner[0] + box[2] * width,
            corner[1] + box[3] * height,
        )

    def _glow(self, box: Box) -> tuple[Image.Image, int]:
        """A soft halo around the drawn pixels of one part, and its margin."""

        if box not in self._glows:
            width, height = self._subject.size
            crop = (
                round(box[0] * width),
                round(box[1] * height),
                round(box[2] * width),
                round(box[3] * height),
            )
            pad = max(8, self.size[1] // 40)
            alpha = self._subject.getchannel("A").crop(crop)
            mask = Image.new("L", (alpha.width + 2 * pad, alpha.height + 2 * pad), 0)
            if alpha.getbbox() is None:
                ImageDraw.Draw(mask).ellipse(
                    (pad, pad, pad + alpha.width, pad + alpha.height), fill=255
                )
            else:
                mask.paste(alpha, (pad, pad))
            mask = mask.filter(ImageFilter.MaxFilter(2 * (pad // 2) + 1)).filter(
                ImageFilter.GaussianBlur(pad / 4)
            )
            halo = Image.new("RGBA", mask.size, (*_YELLOW, 0))
            halo.putalpha(mask)
            self._glows[box] = (halo, pad)
        return self._glows[box]

    def _numbered(self, event: Event, ms: float) -> int:
        """How many pieces of a count are numbered by now."""

        if not event.count or ms < event.start_ms:
            return 0
        step = min(850, max((event.end_ms - event.start_ms - 300) // event.count, 200))
        return min(event.count, int((ms - event.start_ms) // step) + 1)

    def _behind(
        self, picture: Image.Image, event: Event, ms: float, shown: Rect, corner: tuple[int, int]
    ) -> None:
        if event.template in ("part", "count"):
            boxes = event.boxes
            if event.template == "count":
                boxes = boxes[max(self._numbered(event, ms) - 1, 0) : self._numbered(event, ms)]
            strength = 0.75 + 0.25 * math.sin(2 * math.pi * ms / 800)
            for box in boxes:
                halo, pad = self._glow(box)
                size = self._size_now[0] / self._subject.width
                if abs(size - 1) > 1e-3:
                    halo = halo.resize(
                        (max(1, round(halo.width * size)), max(1, round(halo.height * size))),
                        Image.Resampling.BILINEAR,
                    )
                    pad = round(pad * size)
                faded = halo.copy()
                faded.putalpha(
                    halo.getchannel("A").point(lambda value, s=strength: round(value * s))
                )
                left, top, _right, _bottom = self._part_rect(box, corner)
                picture.paste(faded, (round(left) - pad, round(top) - pad), faded)
        elif event.template == "move":
            draw = ImageDraw.Draw(picture)
            unit = self.size[1] / 720
            mirrored = self._setting is not None and self._setting.mirrored
            for index in range(3):
                age = (ms / 600 + index / 3) % 1.0
                away = 8 * unit + 46 * unit * age
                near = shown[2] + away if mirrored else shown[0] - away
                far = near + 40 * unit if mirrored else near - 40 * unit
                level = shown[1] + (shown[3] - shown[1]) * (0.35 + 0.2 * index)
                shade = round(120 + 100 * age)
                draw.line(
                    (min(near, far), level, max(near, far), level),
                    fill=(shade, shade, shade + 20),
                    width=max(1, round(5 * unit)),
                )

    def _picture(self, picture: Image.Image, event: Event, ms: float) -> None:
        shown = self._pictures.get(event.template) if event.template in _WITH_PICTURE else None
        if shown is None:
            return
        arrived = _ease((ms - event.start_ms) / 600)
        width, height = self.size
        left = round(width - arrived * (width * 0.20 + shown.width / 2))
        picture.paste(shown, (left, round(height * 0.50 - shown.height / 2)), shown)

    def _camera(
        self, active: list[Event], ms: float, corner: tuple[int, int], shown: Rect
    ) -> tuple[float, tuple[float, float]]:
        """The camera moves in on a part while it is explained, never cutting the subject."""

        event = next((e for e in active if e.template == "part" and e.boxes), None)
        if event is None:
            return 1.0, (0.0, 0.0)
        near = _ease((ms - event.start_ms) / 500) * _ease((event.end_ms - ms) / 500)
        width, height = self.size
        whole = 0.98 * min(
            width / max(shown[2] - shown[0], 1.0), height / max(shown[3] - shown[1], 1.0)
        )
        zoom = max(1.0, min(1 + _ZOOM * near, whole))
        left, top, right, bottom = self._part_rect(event.boxes[0], corner)

        def kept(wanted: float, first: float, last: float, full: float) -> float:
            """The window start nearest to ``wanted`` that holds ``first`` to ``last``."""

            low, high = max(0.0, last - full / zoom), min(full - full / zoom, first)
            return min(max(wanted, low), max(low, high))

        origin_x = kept((left + right) / 2 - width / (2 * zoom), shown[0], shown[2], width)
        wanted_y = max(
            (top + bottom) / 2 - height / (2 * zoom), bottom - height * _LABEL_FLOOR / zoom
        )
        origin_y = kept(wanted_y, shown[1], shown[3], height)
        return zoom, (origin_x, origin_y)

    def _explain(
        self,
        draw: ImageDraw.ImageDraw,
        scene: LayerScene,
        event: Event,
        ms: float,
        on_screen,
        shown: Rect,
        corner: tuple[int, int],
    ) -> None:
        parts = [on_screen(self._part_rect(box, corner)) for box in event.boxes]
        taught = on_screen(shown)
        stroke = max(2, self.size[1] // 120)
        if parts:
            taught = (
                min(p[0] for p in parts),
                min(p[1] for p in parts),
                max(p[2] for p in parts),
                max(p[3] for p in parts),
            )
        grown = _ease((ms - event.start_ms) / 600)
        if parts and taught[3] > self.size[1] * _LABEL_FLOOR + 1:
            self.report.taught_under_captions += 1
        ringing = ms - event.start_ms < _RING_MS
        if event.template == "name" and ringing and event.wanted is None:
            self.report.rings += 1
            left, top, right, bottom = on_screen(shown)
            reach_x, reach_y = (
                (right - left) * 0.225,
                (bottom - top) * 0.225,
            )  # the ring stays outside the drawing
            draw.arc(
                (left - reach_x, top - reach_y, right + reach_x, bottom + reach_y),
                -90,
                -90 + 360 * grown,
                fill=_YELLOW,
                width=stroke,
            )
        elif event.template == "part" and parts:
            left, top, right, bottom = taught  # one ring around all the strokes of the part
            reach_x, reach_y = max((right - left) * 0.72, 18.0), max((bottom - top) * 0.72, 18.0)
            x, y = (left + right) / 2, (top + bottom) / 2
            if ringing:
                draw.arc(
                    (x - reach_x, y - reach_y, x + reach_x, y + reach_y),
                    -90,
                    -90 + 360 * grown,
                    fill=_ORANGE,
                    width=stroke,
                )
                taught = (x - reach_x, y - reach_y, x + reach_x, y + reach_y)
                self.report.rings += 1
        elif event.template == "count" and parts:
            radius = self._number_sizes()[0]
            subject = on_screen(shown)
            side = self._side_of(event.boxes)
            places = self._number_column(parts, side, subject) if side else None
            if places is None:
                side, places = None, self._number_row(parts, event.boxes, subject)
            self.report.number_radius = radius
            for number, ((x, y), (left, top, right, bottom)) in enumerate(
                zip(places[: self._numbered(event, ms)], parts, strict=False), start=1
            ):
                if subject[1] - radius < y < subject[3] + radius and (
                    subject[0] - radius < x < subject[2] + radius
                ):
                    self.report.numbers_over_subject += 1
                self.report.number_places[number] = (x, y)
                if side is None:
                    edge = bottom if y > bottom else top
                    start = (x, y - radius if y > edge else y + radius)
                    end = ((left + right) / 2, edge)
                else:
                    across_at, down_at = self._tip(event.boxes[number - 1], side)
                    point = self._part_rect((across_at, down_at, across_at, down_at), corner)
                    end = on_screen(point)[:2]
                    start = (x + radius if side == "left" else x - radius, y)
                self.report.number_points[number] = end
                draw.line((*start, *end), fill=_ORANGE, width=max(1, self.size[1] // 240))
                draw.ellipse(
                    (x - radius, y - radius, x + radius, y + radius),
                    fill=(255, 255, 255),
                    outline=_ORANGE,
                    width=stroke,
                )
                draw.text((x, y), str(number), font=self._number_font, fill=_ORANGE, anchor="mm")
                if number not in self.report.numbers_shown:
                    self.report.numbers_shown.append(number)
            across = [x for x, _y in places]
            levels = [y for _x, y in places]
            taught = (  # the label keeps off the numbers too
                min(taught[0], min(across) - radius),
                min(taught[1], min(levels) - radius),
                max(taught[2], max(across) + radius),
                max(taught[3], max(levels) + radius),
            )
        # The spoken subject name is already captioned; keep labels for taught parts.
        if event.template == "name":
            return
        # Counted pieces carry their numbers; a line to their middle would end on the body.
        spot = None if self._setting is None else self._spot(scene, event, ms)
        self._label(
            draw, event.label, taught, on_screen(shown), joined=event.template != "count",
            spot=spot,
        )

    def _pill(self, text: str) -> tuple[tuple[float, float, float, float], float, float]:
        """The text's box, and the width and height of the pill around it."""

        pad = self.size[1] * 0.022
        box = self._font.getbbox(text)
        return box, box[2] - box[0] + 2 * pad, box[3] - box[1] + 2 * pad

    def _places(self, w: float, h: float, taught: Rect, subject: Rect) -> list[Rect]:
        """Where a label may stand, the nearest to what it names first."""

        width, height = self.size
        pad = height * 0.022
        middle = (taught[0] + taught[2]) / 2
        level = (taught[1] + taught[3] - h) / 2
        floor = height * _LABEL_FLOOR
        places = (
            (middle - w / 2, subject[1] - h - pad),
            (subject[2] + pad, level),
            (subject[0] - w - pad, level),
            (middle - w / 2, taught[1] - h - pad),
            (taught[2] + pad, level),
            (taught[0] - w - pad, level),
            (width / 2 - w / 2, pad),
            (pad, pad),
            (width - w - pad, pad),
            (pad, floor - h),
            (width - w - pad, floor - h),
            (middle - w / 2, subject[3] + pad),  # under a subject that leaves no room above
        )
        return [(x, y, x + w, y + h) for x, y in places]

    def _inside_picture(self, rect: Rect) -> Rect:
        """``rect`` pushed into the picture, above the captions."""

        width, height = self.size
        w, h = rect[2] - rect[0], rect[3] - rect[1]
        x = min(max(rect[0], 0.0), width - w)
        y = min(max(rect[1], 0.0), height * _LABEL_FLOOR - h)
        return (x, y, x + w, y + h)

    def _spot(self, scene: LayerScene, event: Event, ms: float) -> int:
        """Where an event's label stands at an instant: one place for the whole event when one
        stays off the subject all its way, else one move to a second place. It depends on the scene
        alone, so a single frame drawn later shows the same.
        """

        key = (event.start_ms, event.label)
        if key not in self._spots:
            self._spots[key] = self._planned_spots(scene, event)
        first, moved_at, second = self._spots[key]
        return first if ms < moved_at else second

    def _planned_spots(self, scene: LayerScene, event: Event) -> tuple[int, float, int]:
        """The first place, when the label moves, and the place it moves to. Places beside the
        subject come first, even with one move; a far corner only when none of them stays free.
        """

        covered = self._covered(scene, event)
        totals = [sum(row) for row in covered]
        anywhere = range(len(covered))

        def when(split: int) -> float:
            share = (split - 0.5) / (_SPOT_SAMPLES - 1)
            return event.start_ms + (event.end_ms - event.start_ms) * share

        for group in (_BESIDE, anywhere):
            free = next((place for place in group if totals[place] == 0), None)
            if free is not None:
                return free, when(_SPOT_SAMPLES), free
            cost, split, first, second = _best_move(covered, totals, group)
            if cost == 0:
                return first, when(split), second
        best = min(anywhere, key=totals.__getitem__)
        cost, split, first, second = _best_move(covered, totals, anywhere)
        if cost < totals[best]:
            return first, when(split), second
        return best, when(_SPOT_SAMPLES), best

    def _covered(self, scene: LayerScene, event: Event) -> list[list[float]]:
        """For every place, how much of the subject it would cover at moments along the event."""

        _box, w, h = self._pill(event.label)
        width, height = self.size
        moments: list[list[float]] = []
        for step in range(_SPOT_SAMPLES):
            share = step / (_SPOT_SAMPLES - 1)
            ms = event.start_ms + (event.end_ms - 1 - event.start_ms) * share
            x, base, depth = self._way(scene, ms)
            size = self._view * depth
            half = self._subject.width * size / 2
            feet = base * height - self._lift
            top = feet - self._subject.height * size - self._bob(scene) * depth
            shown = (x * width - half, top, x * width + half, feet)
            found = []
            for place in self._places(w, h, shown, shown):
                rect = self._inside_picture(place)
                across = max(0.0, min(rect[2], shown[2]) - max(rect[0], shown[0]))
                down = max(0.0, min(rect[3], shown[3]) - max(rect[1], shown[1]))
                found.append(across * down)
            moments.append(found)
        return [list(row) for row in zip(*moments, strict=True)]

    def _label(
        self,
        draw: ImageDraw.ImageDraw,
        text: str,
        taught: Rect,
        subject: Rect,
        *,
        joined: bool = True,
        spot: int | None = None,  # the place to keep, pushed inside the picture
    ) -> None:
        """A pill with one word or short phrase: off the drawing when there is room, never on what
        is taught.

        A short line joins it to the part it names.
        """

        width, height = self.size
        pad = height * 0.022
        box, w, h = self._pill(text)
        middle = (taught[0] + taught[2]) / 2
        floor = height * _LABEL_FLOOR
        rects = self._places(w, h, taught, subject)
        kept = None if spot is None else self._inside_picture(rects[spot])
        if kept is not None and taught != subject and _overlaps(kept, taught):
            kept = None
        fits = [r for r in rects if r[0] >= 0 and r[1] >= 0 and r[2] <= width and r[3] <= floor]
        free = kept or next(
            (r for r in fits if not _overlaps(r, subject) and not _overlaps(r, taught)), None
        )
        if kept is not None and _overlaps(kept, subject):
            self.report.label_over_subject += 1
            self.report.label_over_taught += _overlaps(kept, taught)
        if free is None:
            free = next((r for r in fits if not _overlaps(r, taught)), None)
            if free is None:
                free = fits[0] if fits else (pad, pad, pad + w, pad + h)
                self.report.label_over_taught += 1
            self.report.label_over_subject += 1
        self.report.label_spots.append(
            spot if kept is not None else rects.index(free) if free in rects else -1
        )
        if joined and taught != subject:
            start = (
                min(max(middle, free[0]), free[2]),
                min(max((taught[1] + taught[3]) / 2, free[1]), free[3]),
            )
            end = (
                min(max(start[0], taught[0]), taught[2]),
                min(max(start[1], taught[1]), taught[3]),
            )
            draw.line((start, end), fill=_ORANGE, width=max(1, height // 240))
        draw.rounded_rectangle(
            free, radius=h / 3, fill=(255, 255, 255), outline=_YELLOW, width=max(1, height // 240)
        )
        draw.text(
            (free[0] + pad - box[0], free[1] + pad - box[1]), text, font=self._font, fill=_INK
        )
        self.report.labels += 1
        self.report.texts.add(text)


def _revealed(layer: Image.Image, progress: float) -> Image.Image:
    """The drawing appearing from its top left, as if being drawn."""

    side = max(layer.size)
    sweep = (
        Image.linear_gradient("L")
        .resize((side * 2, side * 2))
        .rotate(45, resample=Image.Resampling.BILINEAR)
    )
    sweep = sweep.crop((side // 2, side // 2, side // 2 + layer.width, side // 2 + layer.height))
    low, high = sweep.getextrema()
    level = low + (high - low) * _ease(progress)
    visible = sweep.point(lambda value: 255 if value <= level else 0)
    result = layer.copy()
    result.putalpha(ImageChops.darker(layer.getchannel("A"), visible))
    return result


def _cover(picture: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Scaled and centre-cropped to fill the frame."""

    scale = max(size[0] / picture.width, size[1] / picture.height)
    scaled = picture.resize(
        (max(size[0], round(picture.width * scale)), max(size[1], round(picture.height * scale))),
        Image.Resampling.LANCZOS,
    )
    left, top = (scaled.width - size[0]) // 2, (scaled.height - size[1]) // 2
    return scaled.crop((left, top, left + size[0], top + size[1]))


__all__ = ["LayerRenderer", "RenderReport"]
