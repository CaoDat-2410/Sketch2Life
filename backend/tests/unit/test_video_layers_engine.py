"""FEAT-099 P5: the ``layers`` engine behind the pipeline's preparation and render ports."""

from __future__ import annotations

import hashlib
import io
import shutil
from functools import partial
from typing import Any

import pytest
from PIL import Image, ImageStat

from sketch2life.application.video_pipeline.ports import (
    PreparedScene,
    SceneClip,
    ScenePrepJob,
    SceneRenderJob,
    VideoPipelineError,
)
from sketch2life.application.video_pipeline.video_plan import ScenePlan
from sketch2life.benchmark.part_masks.scoring_set import draw_subject, load_recipe
from sketch2life.domain.layer_scene import Beat
from sketch2life.domain.layer_stage import SceneWords
from sketch2life.infrastructure.story_video.layers.encoder import encode_mp4
from sketch2life.infrastructure.story_video.layers.engine import (
    LayerAssets,
    LayersScenePreparation,
    LayersSceneRenderer,
)
from sketch2life.infrastructure.story_video.layers.parts import PartMask
from sketch2life.infrastructure.story_video.modal_part_reading import PartReading


def png(picture: Image.Image) -> bytes:
    out = io.BytesIO()
    picture.save(out, "PNG")
    return out.getvalue()


DOG = draw_subject(load_recipe("dog"), "filled")
BOX = (1, 1, 19, 19)  # the subject's box on the 20 by 20 grid
PAPER_BOX = (0, 0, 20, 20)  # the whole drawing


def scene(index: int = 1, frames: int = 48) -> ScenePlan:
    return ScenePlan(
        index=index, scene_id=f"scene-{index}", start_frame=(index - 1) * frames,
        target_frames=frames, model_frames=frames + 1, hold_frames=0, seed=1, title="t",
        visual_prompt="a dog", background_prompt="a meadow", subjects=("e1",), interactions=(),
        ladders=(), lines=(),
    )


def job(label: str = "con chó", drawing: Image.Image | None = None) -> ScenePrepJob:
    data = png(drawing or DOG.image)
    return ScenePrepJob(
        scene=scene(), drawing_sha256=hashlib.sha256(data).hexdigest(),
        subject_labels={"e1": label}, subject_boxes={"e1": BOX}, main_entity_id="e1",
        drawing_png=data,
    )


class Reader:
    def __init__(self, family: str = "legs", error: bool = False) -> None:
        self.family, self.error, self.crops = family, error, []

    def read(self, crop: bytes) -> PartReading:
        self.crops.append(crop)
        if self.error:
            raise VideoPipelineError("VIDEO_PARTS_READ_FAILED")
        return PartReading(self.family, "right", (("leg", (0.1, 0.7, 0.2, 1.0)),))


class Cutter:
    """Answers with the true masks, cut to whatever crop it is shown."""

    def __init__(self, error: bool = False) -> None:
        self.error, self.calls = error, 0

    def cut(self, crop: bytes, boxes, window) -> list[PartMask]:
        self.calls += 1
        if self.error:
            raise VideoPipelineError("VIDEO_PARTS_CUT_FAILED")
        shown = Image.open(io.BytesIO(crop))
        assert (window[2] - window[0], window[3] - window[1]) == shown.size
        return [PartMask(part.concept, part.mask.crop(window)) for part in DOG.parts]


def prepared(reader: Any = None, cutter: Any = None, **options: Any) -> PreparedScene:
    return LayersScenePreparation(reader=reader, cutter=cutter, **options).prepare(job())


def test_preparation_finds_the_subject_its_parts_and_its_place() -> None:
    result = prepared(Reader(), Cutter())

    assets: LayerAssets = result.layers
    assert result.background == "SET"
    assert Image.open(io.BytesIO(result.keyframe_png)).size == (1280, 720)
    assert (assets.name, assets.family, assets.facing) == ("con chó", "legs", "right")
    assert (assets.motion, assets.effect, assets.place) == ("travel", "dust", "meadow")
    assert sorted({part.concept for part in assets.masks}) == ["body", "head", "leg", "tail"]
    assert all(part.mask.size == assets.art.image.size for part in assets.masks)
    assert {"chân", "đầu", "thân", "đuôi"} <= set(assets.parts)
    assert len(assets.parts["chân"]) == 4


def test_the_drawing_is_read_and_cut_once_for_all_scenes() -> None:
    reader, cutter = Reader(), Cutter()
    preparation = LayersScenePreparation(reader=reader, cutter=cutter)

    first, second = preparation.prepare(job()), preparation.prepare(job())

    assert (len(reader.crops), cutter.calls) == (1, 1)
    assert first.layers is second.layers


@pytest.mark.parametrize(
    ("reader", "cutter"),
    [(None, None), (Reader(error=True), Cutter()), (Reader(), Cutter(error=True)),
     (Reader(), None), (Reader("none"), Cutter())],
)
def test_without_parts_the_video_still_goes_ahead(reader, cutter) -> None:
    result = prepared(reader, cutter)

    assert result.layers.masks == () and result.layers.parts == {}
    assert result.layers.motion == "travel"  # still known from the drawing's name
    if cutter is not None and isinstance(reader, Reader) and reader.family == "none":
        assert cutter.calls == 0


def test_a_subject_nobody_has_a_recipe_for_moves_as_it_was_read() -> None:
    preparation = LayersScenePreparation(reader=Reader("swim"), cutter=None)

    assets = preparation.prepare(job(label="con vật lạ")).layers

    assert (assets.motion, assets.effect, assets.place) == ("float", "bubbles", "water")


def test_an_animal_with_three_legs_hops() -> None:
    class ThreeLegs(Cutter):
        def cut(self, crop: bytes, boxes, window) -> list[PartMask]:
            legs = [part for part in DOG.parts if part.concept == "leg"]
            return [
                PartMask(part.concept, part.mask.crop(window))
                for part in DOG.parts if part is not legs[0]
            ]

    assets = prepared(Reader(), ThreeLegs()).layers

    assert len(assets.parts["chân"]) == 3 and assets.motion == "hop"


def test_the_first_cut_whose_parts_move_is_the_one_used() -> None:
    class Choices(Cutter):
        def candidates(self, crop: bytes, boxes, window) -> list[list[PartMask]]:
            whole = self.cut(crop, boxes, window)
            body_only = [part for part in whole if part.concept == "body"]
            return [body_only, whole]

    assets = prepared(Reader(), Choices()).layers

    assert assets.renderer.report.rig == "ok" and len(assets.parts["chân"]) == 4


def test_a_job_without_a_drawing_is_refused() -> None:
    broken = ScenePrepJob(
        scene=scene(), drawing_sha256="0" * 64, subject_labels={"e1": "x"},
        subject_boxes={"e1": BOX}, main_entity_id="e1", drawing_png=b"",
    )

    with pytest.raises(VideoPipelineError, match="VIDEO_SCENE_PREPARE_INPUT_INVALID"):
        LayersScenePreparation().prepare(broken)


def render_job(
    assets: Any, index: int = 1, beats=(), count: int = 3, words=()
) -> SceneRenderJob:
    return SceneRenderJob(
        scene=scene(index), keyframe_png=b"", scene_count=count, beats=tuple(beats),
        age_months=84, layers=assets, words=tuple(words),
    )


WORDS = (
    SceneWords(1, "Chú chó chơi ngoài vườn."),
    SceneWords(2, "Buổi tối, chú chó về nhà."),
    SceneWords(3, "Chào bạn chó."),
)


class Encoder:
    def __init__(self) -> None:
        self.frames: list[Image.Image] = []

    def __call__(self, frames, *, size, fps) -> bytes:
        self.frames = list(frames)
        assert size == (1280, 720) and fps == 24
        return b"clip"


def test_a_scene_is_rendered_to_its_planned_frames_with_its_fact_shown() -> None:
    assets = prepared(Reader(), Cutter()).layers
    encoder = Encoder()
    renderer = LayersSceneRenderer(encode=encoder)
    beat = Beat("Chú chó có bốn cái chân.", 100, 1_800, "PART", "chân")

    clip = renderer.render(render_job(assets, index=2, beats=[beat]))

    assert clip == SceneClip(scene_index=2, video=b"clip", frames=48, final=True)
    assert len(encoder.frames) == 48
    assert renderer.last_report.rig == "ok"
    assert renderer.last_report.numbers_shown  # the four legs are counted


def test_the_first_scene_reveals_and_the_next_does_not() -> None:
    assets = prepared(Reader(), Cutter()).layers
    encoder = Encoder()
    renderer = LayersSceneRenderer(encode=encoder)

    renderer.render(render_job(assets, index=1))
    first = encoder.frames[0]
    renderer.render(render_job(assets, index=2))

    assert first.tobytes() != encoder.frames[0].tobytes()


def corner(frame: Image.Image) -> float:
    return sum(ImageStat.Stat(frame.crop((0, 0, 200, 120))).mean) / 3


def test_each_scene_is_set_where_its_words_say_and_turns_from_the_one_before() -> None:
    assets = prepared(Reader(), Cutter()).layers
    encoder = Encoder()
    renderer = LayersSceneRenderer(encode=encoder)

    renderer.render(render_job(assets, index=1, words=WORDS))
    garden = encoder.frames[-1]
    renderer.render(render_job(assets, index=2, words=WORDS))
    turning, evening = encoder.frames[0], encoder.frames[-1]

    assert turning.tobytes() == garden.tobytes()  # the fade starts at the picture before
    assert corner(evening) < corner(garden) - 15


def test_a_scene_rendered_on_its_own_starts_without_a_fade() -> None:
    assets = prepared(Reader(), Cutter()).layers
    alone, after = Encoder(), Encoder()

    LayersSceneRenderer(encode=alone).render(render_job(assets, index=2, words=WORDS))
    renderer = LayersSceneRenderer(encode=after)
    renderer.render(render_job(assets, index=1, words=WORDS))
    renderer.render(render_job(assets, index=2, words=WORDS))

    assert alone.frames[0].tobytes() != after.frames[0].tobytes()
    assert alone.frames[-1].tobytes() == after.frames[-1].tobytes()


def test_an_approved_painted_thing_reaches_the_video() -> None:
    rock = Image.new("RGBA", (60, 50), (30, 60, 210, 255))
    painted = prepared(things={"rock": [rock]}).layers
    words = (SceneWords(1, "Bạn chó ngồi bên tảng đá."),)
    shown, drawn = Encoder(), Encoder()

    LayersSceneRenderer(encode=shown).render(render_job(painted, words=words))
    LayersSceneRenderer(encode=drawn).render(render_job(prepared().layers, words=words))

    assert shown.frames[-1].tobytes() != drawn.frames[-1].tobytes()


def test_rendering_leaves_the_prepared_renderer_as_it_was() -> None:
    assets = prepared(Reader(), Cutter()).layers
    before = dict(vars(assets.renderer))

    LayersSceneRenderer(encode=Encoder()).render(render_job(assets, words=WORDS))

    assert vars(assets.renderer) == before


def test_a_job_without_prepared_layers_is_refused() -> None:
    with pytest.raises(VideoPipelineError, match="VIDEO_SCENE_RENDER_INPUT_INVALID"):
        LayersSceneRenderer(encode=Encoder()).render(render_job(None))


def test_the_real_encoder_gives_an_mp4() -> None:
    imageio_ffmpeg = pytest.importorskip("imageio_ffmpeg")
    executable = shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe()
    assets = prepared(Reader(), Cutter()).layers

    clip = LayersSceneRenderer(encode=partial(encode_mp4, executable=executable)).render(
        render_job(assets)
    )

    assert clip.video[4:8] == b"ftyp" and clip.frames == 48
