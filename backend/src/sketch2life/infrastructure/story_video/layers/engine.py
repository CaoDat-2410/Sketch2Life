"""The ``layers`` video engine behind the pipeline's ports (FEAT-099 P5).

Preparation finds the child's subject in the drawing, asks where its parts are (when a reader and a
cutter are given) and chooses its place; this happens once per drawing. Rendering plans each scene
from the facts spoken in it, sets it where the script's words say and draws it on the CPU. A model
that cannot answer only means that the subject moves as a whole.
"""

from __future__ import annotations

import copy
import io
import logging
import multiprocessing
import pickle
import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Final

from PIL import Image

from sketch2life.application.video_pipeline.age_profile import FPS, MAX_SCENES
from sketch2life.application.video_pipeline.ports import (
    PreparedScene,
    SceneClip,
    ScenePrepJob,
    SceneRenderJob,
    VideoPipelineError,
)
from sketch2life.domain.layer_places import place_for
from sketch2life.domain.layer_profiles import PROFILES, STILL, profile_for_subject
from sketch2life.domain.layer_rig import PART_CONCEPTS, antennae_among, facing_of
from sketch2life.domain.layer_scene import LayerScene, Subject, plan_scene
from sketch2life.domain.layer_stage import SceneWords, plan_stages
from sketch2life.infrastructure.story_video.layers.art import (
    SubjectArt,
    cut_subject,
    window_around,
)
from sketch2life.infrastructure.story_video.layers.backdrop import Picture, backdrop_for
from sketch2life.infrastructure.story_video.layers.bend import build_bending_rig
from sketch2life.infrastructure.story_video.layers.cutout import clean_masks
from sketch2life.infrastructure.story_video.layers.encoder import encode_mp4
from sketch2life.infrastructure.story_video.layers.painted import PictureStudio, ScenePictures
from sketch2life.infrastructure.story_video.layers.parts import PartMask, part_boxes_from_masks
from sketch2life.infrastructure.story_video.layers.renderer import LayerRenderer, RenderReport
from sketch2life.infrastructure.story_video.layers.setting import Setting, setting_for
from sketch2life.infrastructure.story_video.layers.things import things_for
from sketch2life.infrastructure.svg.recipe_guide import find_recipe

_LOG = logging.getLogger(__name__)
SIZE: Final = (1280, 720)
BACKGROUND: Final = "SET"  # the world is drawn or taken from the reviewed set
PAINTED: Final = "AI"  # FEAT-101: painted for this scene and looked at before use
PICTURES: Final = Path(__file__).resolve().parents[3] / "resources" / "video_backgrounds"
PAINTED_THINGS: Final = PICTURES.with_name("video_things")
_GRID: Final = 20
_SPARE: Final = 0.08  # the model's subject box is widened by this share on every side
_REMEMBERED: Final = 8
_POLL_SECONDS: Final = 0.5  # how often a cancel is looked for while scenes are drawn elsewhere
# How a subject nobody has a drawing recipe for moves, told by what the reading saw.
_BY_FAMILY: Final = {
    "legs": ("travel", "dust"), "wheels": ("travel", "dust"),
    "swim": ("float", "bubbles"), "wings": ("float", "sparkles"),
}
_COUNTABLE: Final = frozenset(
    PART_CONCEPTS[name] for name in ("leg", "wheel", "wing", "fin", "antenna")
)

Encode = Callable[..., bytes]


@dataclass(frozen=True)
class LayerAssets:
    name: str
    art: SubjectArt
    masks: tuple[PartMask, ...]  # over the subject's own box
    parts: Mapping[str, tuple]  # part name -> boxes, for what is pointed at
    family: str | None
    facing: str | None
    motion: str
    effect: str
    place: str
    renderer: LayerRenderer
    drawing_sha256: str = ""
    pictures: Mapping[str, Sequence[Picture]] | None = None
    things: Mapping[str, Image.Image] | None = None  # painted ones, one of each, for this drawing
    pictured: ScenePictures | None = None  # FEAT-101: painted for one scene


def subject_of(assets: LayerAssets) -> Subject:
    """What a scene plan needs to know about the prepared subject."""

    return Subject(
        assets.name, assets.parts, countable=_COUNTABLE, motion=assets.motion,
        effect=assets.effect,
    )


def setting_of(
    assets: LayerAssets, words: Sequence[SceneWords], index: int, size: tuple[int, int]
) -> Setting | None:
    """Where one scene of a script is set; nothing for a scene the script does not have."""

    stages = plan_stages(words, base_place=assets.place, family=assets.family, subject=assets.name)
    for scene, stage in zip(words, stages, strict=True):
        if scene.index == index:
            return setting_for(
                stage, index, size, key=assets.drawing_sha256, facing=assets.facing,
                pictures=assets.pictures, painted_things=assets.things,
                painted=assets.pictured,
            )
    return None


def _moving_cut(
    art: SubjectArt, family: str | None, offered: Sequence[list[PartMask]], facing: str | None
) -> list[PartMask]:
    """The first cut whose parts can move; the first one, for pointing at, when none can."""

    if len(offered) > 1:
        for masks in offered:
            if build_bending_rig(art.image, family, masks, art.paper, facing)[1] == "ok":
                return masks
    return list(offered[0]) if offered else []


def _shares(mask: Image.Image) -> tuple[float, float, float, float]:
    left, top, right, bottom = mask.getbbox()
    return left / mask.width, top / mask.height, right / mask.width, bottom / mask.height


def _with_feelers(masks: list[PartMask], subject: str) -> list[PartMask]:
    """The cut with the "legs" that are the animal's feelers named as antennae."""

    legs = [index for index, part in enumerate(masks) if part.concept == "leg"]
    bodies = [_shares(part.mask) for part in masks if part.concept == "body"]
    if not legs or not bodies:
        return masks
    body = (
        min(box[0] for box in bodies), min(box[1] for box in bodies),
        max(box[2] for box in bodies), max(box[3] for box in bodies),
    )
    found = antennae_among([_shares(masks[index].mask) for index in legs], body, subject)
    feelers = {legs[position] for position in found}
    return [
        PartMask("antenna", part.mask, part.hidden) if index in feelers else part
        for index, part in enumerate(masks)
    ]


def _looks(offered: Sequence[list[PartMask]], said: str | None) -> str | None:
    """Which way the subject looks: where its feelers are; else the side the reading names; else,
    when it names none, the side its head is on.
    """

    def side(concept: str) -> str | None:
        for masks in offered:
            boxes = [_shares(part.mask) for part in masks if part.concept == concept]
            if boxes:
                return facing_of({PART_CONCEPTS["head"]: boxes})
        return None

    named = said if said in ("left", "right") else None
    return side("antenna") or named or side("head") or said


def _png(picture: Image.Image) -> bytes:
    out = io.BytesIO()
    picture.save(out, "PNG")
    return out.getvalue()


class LayersScenePreparation:
    def __init__(
        self,
        *,
        reader: Any | None = None,  # ``read(crop_png) -> PartReading``
        cutter: Any | None = None,  # ``cut(crop_png, boxes, window) -> masks``
        pictures: Mapping[str, Sequence[Picture]] | None = None,
        things: Mapping[str, Sequence[Image.Image]] | None = None,
        size: tuple[int, int] = SIZE,
        studio: PictureStudio | None = None,  # FEAT-101: paints a scene's background and props
    ) -> None:
        self._studio = studio
        # A scene mostly waits for pictures, so none queues behind another.
        self.parallel = 1 if studio is None else MAX_SCENES
        self._reader = reader
        self._cutter = cutter
        self._pictures = pictures
        self._things = things or {}
        self._size = size
        self._lock = threading.Lock()
        self._kept: dict[tuple, tuple[LayerAssets, bytes]] = {}

    def prepare(self, job: ScenePrepJob) -> PreparedScene:
        assets, still = self.assets(
            job.drawing_png, job.drawing_sha256, job.subject_boxes, job.subject_labels,
            job.main_entity_id,
        )
        background = BACKGROUND
        if self._studio is not None and job.direction is not None:
            # Outside the lock: other scenes' pictures are painted while these are waited for.
            pictured = self._studio.scene(job.drawing_sha256, job.direction, job.light)
            if pictured.background is not None or pictured.props:
                assets, background = replace(assets, pictured=pictured), PAINTED
        return PreparedScene(keyframe_png=still, background=background, layers=assets)

    def prepare_ahead(self, job: ScenePrepJob) -> None:
        if self._studio is not None and job.direction is not None:
            self._studio.ahead(job.drawing_sha256, job.direction, job.light)

    def assets(
        self,
        drawing_png: bytes,
        drawing_sha256: str,
        boxes: Mapping[str, Sequence[int]],
        labels: Mapping[str, str],
        main: str,
    ) -> tuple[LayerAssets, bytes]:
        """The layers of a drawing's main subject and a still of them, made once per drawing."""

        box = boxes.get(main)
        if not drawing_png or box is None:
            raise VideoPipelineError("VIDEO_SCENE_PREPARE_INPUT_INVALID")
        secondary = tuple(tuple(value) for name, value in sorted(boxes.items()) if name != main)
        key = (drawing_sha256, tuple(box), main, secondary)
        with self._lock:
            if key not in self._kept:
                if len(self._kept) >= _REMEMBERED:
                    self._kept.pop(next(iter(self._kept)))
                self._kept[key] = self._made(
                    drawing_png, drawing_sha256, tuple(box), labels.get(main, ""), secondary
                )
            return self._kept[key]

    def _made(
        self, drawing_png: bytes, drawing_sha256: str, box: tuple, label: str,
        secondary: tuple = (),
    ) -> tuple[LayerAssets, bytes]:
        try:
            with Image.open(io.BytesIO(drawing_png)) as opened:
                drawing = opened.convert("RGB")
        except (OSError, ValueError):
            raise VideoPipelineError("VIDEO_SCENE_PREPARE_INPUT_INVALID") from None
        from sketch2life.infrastructure.story_video.layers.art import (
            clean_subject_mask, outlined_subject_mask, photo_paper_bounds, photo_subject_mask,
        )

        paper_bounds = photo_paper_bounds(drawing)
        left, top, right, bottom = (edge / _GRID for edge in box)
        spare_x, spare_y = (right - left) * _SPARE, (bottom - top) * _SPARE
        crop = (
            max(paper_bounds[0], round(max(0.0, left - spare_x) * drawing.width)),
            max(paper_bounds[1], round(max(0.0, top - spare_y) * drawing.height)),
            min(paper_bounds[2], round(min(1.0, right + spare_x) * drawing.width)),
            min(paper_bounds[3], round(min(1.0, bottom + spare_y) * drawing.height)),
        )
        if crop[2] <= crop[0] or crop[3] <= crop[1]:
            crop = paper_bounds
        region = drawing.crop(crop)
        if region.width < 8 or region.height < 8:
            crop = paper_bounds
            region = drawing.crop(crop)
        mask = clean_subject_mask(photo_subject_mask(region), crop, drawing.size, box, secondary, _GRID)
        mask = outlined_subject_mask(region, mask)
        art = cut_subject(region, mask)
        frame = (0, 0, *region.size) if art.whole_card else mask.getbbox()
        recipe = find_recipe([label]) if label else None
        reading, offered = self._parts(region, frame)
        family = None if reading is None or reading.family == "none" else reading.family
        offered = [_with_feelers(masks, label) for masks in offered]
        facing = _looks(offered, None if reading is None else reading.facing)
        masks = _moving_cut(art, family, offered, facing)
        subject_id = None if recipe is None else recipe.subject_id
        if subject_id in PROFILES:
            motion, effect = profile_for_subject(subject_id)
        else:
            motion, effect = _BY_FAMILY.get(family or "", STILL)
        place = place_for(effect, motion, family)
        parts = (
            part_boxes_from_masks(
                clean_masks(art.image, masks, art.paper), (0, 0, *art.image.size)
            )
            if masks
            else {}
        )
        if family == "legs" and len(parts.get(PART_CONCEPTS["leg"], ())) == 3:
            motion = "hop"  # three legs have no walk
        renderer = LayerRenderer(
            art,
            family=family,
            masks=masks,
            facing=facing,
            backdrop=backdrop_for(place, self._size, drawing_sha256, self._pictures),
            size=self._size,
            fps=FPS,
        )
        assets = LayerAssets(
            label, art, tuple(masks), parts, family, facing, motion, effect, place, renderer,
            drawing_sha256, self._pictures, things_for(self._things, drawing_sha256),
        )
        _LOG.info(
            "layers_prepared family=%s parts=%d rig=%s place=%s",
            family, len(masks), renderer.report.rig, place,
        )
        first = next(iter(renderer.frames(LayerScene(1_000 // FPS, motion, effect, ()))))
        return assets, _png(first)

    def _parts(self, region: Image.Image, frame: tuple) -> tuple[Any, list[list[PartMask]]]:
        """What the reader says about the subject, and the cuts of its parts over ``frame``."""

        if self._reader is None:
            return None, []
        window = window_around(frame, region.size)
        crop = _png(region.crop(window))
        try:
            reading = self._reader.read(crop)
        except VideoPipelineError as error:
            _LOG.warning("layers_parts_unavailable code=%s", error.code)
            return None, []
        if reading.family == "none" or self._cutter is None:
            return reading, []
        several = getattr(self._cutter, "candidates", None)
        try:
            if several is None:
                offered = [self._cutter.cut(crop, reading.parts, window)]
            else:
                offered = several(crop, reading.parts, window)
        except VideoPipelineError as error:
            _LOG.warning("layers_parts_unavailable code=%s", error.code)
            return reading, []
        cuts = []
        for found in offered:
            masks = []
            for part in found:
                whole = Image.new("L", region.size, 0)
                whole.paste(part.mask, window[:2])
                cut = whole.crop(frame)
                if cut.getbbox() is not None:
                    masks.append(PartMask(part.concept, cut))
            if masks:
                cuts.append(masks)
        return reading, cuts


def _encoded(frames: Iterable[Image.Image], *, size: tuple[int, int], fps: int) -> bytes:
    return encode_mp4(frames, size=size, fps=fps, timeout=600)


class LayersSceneRenderer:
    draws_part_labels = True  # beside the part, so the assembler adds none
    fits_voice = True  # a scene can be any length, so it ends soon after its voice

    def __init__(self, *, encode: Encode = _encoded, processes: int = 1) -> None:
        self._encode = encode
        # FEAT-101: above 1, ``render_many`` draws scenes in that many processes, kept warm.
        self._processes = processes
        self._pool: ProcessPoolExecutor | None = None
        self.last_report: RenderReport | None = None
        self._lock = threading.Lock()
        # video -> (scene index, its last picture), for the next scene to turn from
        self._ends: dict[tuple[str, str], tuple[int, Image.Image]] = {}

    def render(self, job: SceneRenderJob) -> SceneClip:
        assets = _assets_of(job)
        key = (assets.drawing_sha256, job.storyboard_sha256)
        index = job.scene.index
        with self._lock:
            before = self._ends.get(key)
        after = before[1] if before is not None and before[0] == index - 1 else None
        clip, end = self._one(job, after)
        if end is not None:
            with self._lock:
                self._ends.pop(key, None)
                if len(self._ends) >= _REMEMBERED:
                    self._ends.pop(next(iter(self._ends)))
                self._ends[key] = (index, end)
        return clip

    def render_many(
        self,
        jobs: Sequence[SceneRenderJob],
        *,
        on_done: Callable[[int], None] | None = None,
        check: Callable[[], None] | None = None,
    ) -> list[SceneClip]:
        """Every scene of a video, at the same time when processes are given. ``on_done`` hears each
        finished scene; ``check`` may raise to stop the work."""

        for job in jobs:
            _assets_of(job)
        by_index = {job.scene.index: job for job in jobs}
        pairs = [(job, by_index.get(job.scene.index - 1)) for job in jobs]
        clips: dict[int, SceneClip] = {}

        def finished(index: int, clip: SceneClip) -> None:
            clips[index] = clip
            if on_done is not None:
                on_done(index)

        if self._processes > 1 and len(pairs) > 1:
            try:
                self._spread(pairs, finished, check)
            except (BrokenProcessPool, OSError, pickle.PicklingError) as error:
                _LOG.warning("layers_render_pool_lost error=%s", type(error).__name__)
                self.close()
        for job, before in pairs:
            if job.scene.index not in clips:
                if check is not None:
                    check()
                after = None if before is None else self.last_picture(before)
                finished(job.scene.index, self._one(job, after)[0])
        return [clips[job.scene.index] for job in jobs]

    def frames_of(
        self, job: SceneRenderJob, after: Image.Image | None = None
    ) -> tuple[LayerRenderer, Iterable[Image.Image]]:
        """A scene's own renderer and the frames it draws."""

        renderer, scene, setting = self._staged(job)
        return renderer, renderer.frames(scene, setting, after=after)

    def last_picture(self, job: SceneRenderJob) -> Image.Image | None:
        """What the next scene turns from; nothing for a scene without a setting."""

        renderer, scene, setting = self._staged(job)
        return None if setting is None else renderer.last_frame(scene, setting)

    def close(self) -> None:
        with self._lock:
            pool, self._pool = self._pool, None
        if pool is not None:
            pool.shutdown(wait=False, cancel_futures=True)

    def _staged(self, job: SceneRenderJob) -> tuple[LayerRenderer, LayerScene, Setting | None]:
        assets = _assets_of(job)
        scene = plan_scene(
            beats=job.beats,
            subject=subject_of(assets),
            duration_ms=round(job.scene.target_frames * 1000 / FPS),
            age_months=job.age_months,
            is_first=job.scene.index == 1,
            is_last=job.scene.index == job.scene_count,
        )
        renderer = copy.copy(assets.renderer)  # a scene's state stays out of the prepared one
        setting = setting_of(assets, job.words, job.scene.index, renderer.size)
        return renderer, scene, setting

    def _one(
        self, job: SceneRenderJob, after: Image.Image | None
    ) -> tuple[SceneClip, Image.Image | None]:
        """One scene's clip, and the picture the next scene may turn from."""

        renderer, scene, setting = self._staged(job)
        last: list[Image.Image] = []

        def shown() -> Iterable[Image.Image]:
            for frame in renderer.frames(scene, setting, after=after):
                last[:] = [frame]
                yield frame

        video = self._encode(shown(), size=renderer.size, fps=renderer.fps)
        self.last_report = renderer.report
        final = renderer.size == SIZE and renderer.fps == FPS
        clip = SceneClip(job.scene.index, video, job.scene.target_frames, final=final)
        return clip, last[0] if setting is not None and last else None

    def _spread(
        self,
        pairs: Sequence[tuple[SceneRenderJob, SceneRenderJob | None]],
        finished: Callable[[int, SceneClip], None],
        check: Callable[[], None] | None,
    ) -> None:
        with self._lock:
            if self._pool is None:
                # ``spawn``: a fork beside the pipeline's threads can deadlock.
                self._pool = ProcessPoolExecutor(
                    max_workers=self._processes, mp_context=multiprocessing.get_context("spawn")
                )
            pool = self._pool
        waiting = {
            pool.submit(_drawn_elsewhere, self._encode, job, before): job.scene.index
            for job, before in pairs
        }
        pending = set(waiting)
        try:
            while pending:
                if check is not None:
                    check()
                done, pending = wait(pending, timeout=_POLL_SECONDS, return_when=FIRST_COMPLETED)
                for future in done:
                    finished(waiting[future], future.result())
        finally:
            for future in pending:
                future.cancel()


def _assets_of(job: SceneRenderJob) -> LayerAssets:
    if not isinstance(job.layers, LayerAssets):
        raise VideoPipelineError("VIDEO_SCENE_RENDER_INPUT_INVALID")
    return job.layers


def _drawn_elsewhere(
    encode: Encode, job: SceneRenderJob, before: SceneRenderJob | None
) -> SceneClip:
    """One scene in a process of its own; the picture it turns from is drawn there too."""

    renderer = LayersSceneRenderer(encode=encode)
    after = None if before is None else renderer.last_picture(before)
    return renderer._one(job, after)[0]


__all__ = [
    "BACKGROUND", "PAINTED", "PAINTED_THINGS", "PICTURES", "SIZE", "LayerAssets",
    "LayersScenePreparation",
    "LayersSceneRenderer", "setting_of", "subject_of",
]
