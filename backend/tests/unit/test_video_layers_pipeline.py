"""FEAT-099 P5: sentence timings for the layers engine, part cutting and the engine switch."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pytest
from PIL import Image
from test_video_pipeline_orchestrator import (
    _Assembler,
    _draft,
    _Generator,
    _Narration,
    _Prep,
    _Render,
    _source,
    _Validator,
)

from sketch2life.application.video_pipeline.orchestrator import VideoPipeline
from sketch2life.application.video_pipeline.ports import SceneClip, VideoPipelineError
from sketch2life.domain.layer_beats import scene_beats
from sketch2life.infrastructure.config.settings import Settings
from sketch2life.infrastructure.story_video.layers.engine import (
    LayersScenePreparation,
    LayersSceneRenderer,
)
from sketch2life.infrastructure.story_video.modal_part_cutter import ModalPartCutter
from sketch2life.infrastructure.story_video.video_worker import build_modal_pipeline

FACTS = [
    {"id": "f1", "kind": "PART", "part": "chân", "text": "Chó có bốn chân.",
     "key_terms": ["bốn", "chân"]},
    {"id": "f2", "kind": "USE", "part": None, "text": "Chó giúp giữ nhà.",
     "key_terms": ["giữ nhà"]},
]


def test_each_fact_goes_to_the_sentence_that_says_it() -> None:
    clauses = [("Chú chó đây rồi.", 0, 900), ("Chó có bốn cái chân.", 1_200, 2_600),
               ("Chó còn giúp giữ nhà.", 2_900, 4_000)]

    beats = scene_beats(clauses, FACTS)

    assert [(beat.kind, beat.part, beat.start_ms, beat.end_ms) for beat in beats] == [
        (None, None, 0, 900), ("PART", "chân", 1_200, 2_600), ("USE", None, 2_900, 4_000)
    ]
    assert beats[1].text == "Chó có bốn cái chân."


def test_two_facts_in_one_sentence_give_it_two_beats_and_no_fact_none() -> None:
    both = scene_beats([("Chó có bốn chân và giữ nhà.", 0, 2_000)], FACTS)

    assert [beat.kind for beat in both] == ["PART", "USE"]
    assert [beat.kind for beat in scene_beats([("Xin chào.", 0, 500)], [])] == [None]
    assert scene_beats([], FACTS) == ()


class _Timed(_Render):
    def __init__(self) -> None:
        super().__init__()
        self.jobs: list[Any] = []

    def render(self, job):
        self.jobs.append(job)
        return super().render(job)


def learning_source():
    source = _source()
    scenes = [
        {"scene_index": index, "title": f"Cảnh {index}", "fact_id": "f1" if index == 2 else None,
         "part": None, "narration": "Chó có bốn chân. Chó rất vui.",
         "action_en": "a drawn dog walks along", "setting_en": "a quiet meadow with grass"}
        for index in range(1, 6)
    ]
    from dataclasses import replace

    return replace(source, learning={"title": "Chó", "scenes": scenes, "facts": FACTS})


def run(source, renderer) -> None:
    VideoPipeline(
        timeline_generator=_Generator(_draft()), preparation=_Prep(), renderer=renderer,
        narration=_Narration(), assembler=_Assembler(), validator=_Validator(),
    ).run(source)


def test_a_learning_video_tells_the_renderer_when_each_sentence_is_spoken() -> None:
    renderer = _Timed()

    run(learning_source(), renderer)

    job = renderer.jobs[1]
    assert job.age_months == learning_source().age_months
    assert [beat.kind for beat in job.beats] == ["PART", None]
    assert job.beats[0].part == "chân" and job.beats[0].start_ms >= 0
    assert job.beats[0].end_ms <= job.beats[1].start_ms
    assert job.beats[1].end_ms <= job.scene.duration_ms
    assert all(beat.kind is None for beat in renderer.jobs[0].beats)


def test_an_older_story_sends_no_sentence_timings() -> None:
    renderer = _Timed()

    run(_source(), renderer)

    assert all(job.beats == () for job in renderer.jobs)


@pytest.mark.parametrize(
    ("renderer_names_parts", "labels"), [(True, {}), (False, {2: "Chân"})]
)
def test_a_part_is_named_once_by_the_renderer_or_by_the_assembler(
    renderer_names_parts, labels
) -> None:
    """The ``layers`` renderer writes the name beside the part, so the corner stays free."""

    source = learning_source()
    source.learning["scenes"][1]["part"] = "chân"
    renderer, assembler = _Render(), _Assembler()
    renderer.draws_part_labels = renderer_names_parts

    VideoPipeline(
        timeline_generator=_Generator(_draft()), preparation=_Prep(), renderer=renderer,
        narration=_Narration(), assembler=assembler, validator=_Validator(),
    ).run(source)

    assert dict(assembler.job.part_labels) == labels
    assert LayersSceneRenderer.draws_part_labels is True


def test_the_renderer_is_told_what_every_scene_of_the_script_says() -> None:
    """FEAT-099 Rev 9: each scene's place and movement are read from the script's words."""

    source = learning_source()
    source.learning["scenes"][1]["part"] = "chân"
    renderer, older = _Timed(), _Timed()

    run(source, renderer)
    run(_source(), older)

    words = renderer.jobs[0].words
    assert [item.index for item in words] == [1, 2, 3, 4, 5]
    assert all(job.words == words for job in renderer.jobs)
    assert (words[1].narration, words[1].part) == ("Chó có bốn chân. Chó rất vui.", "chân")
    assert (words[1].setting, words[1].action) == (
        "a quiet meadow with grass", "a drawn dog walks along"
    )
    assert all(job.words == () for job in older.jobs)


class _Fits(_Timed):
    fits_voice = True

    def render(self, job):
        super().render(job)
        return SceneClip(job.scene.index, b"clip", job.scene.target_frames)


def fitted(source, narration=None) -> tuple[list[Any], Any]:
    renderer, assembler = _Fits(), _Assembler()
    result = VideoPipeline(
        timeline_generator=_Generator(_draft()), preparation=_Prep(), renderer=renderer,
        narration=narration or _Narration(), assembler=assembler, validator=_Validator(),
    ).run(source)
    return renderer.jobs, result


def voiced(source, words: int, sentences: int = 3):
    """The same script with this many sentences of so many words in every scene."""

    from dataclasses import replace

    spoken = ["chó", "chạy", "trên", "bãi", "cỏ", "xanh", "rất", "vui", "cùng", "bạn", "nhỏ"]
    text = " ".join(
        " ".join(spoken[index % len(spoken)] for index in range(words)).capitalize() + "."
        for _ in range(sentences)
    )
    scenes = [{**scene, "narration": text} for scene in source.learning["scenes"]]
    return replace(source, learning={**source.learning, "scenes": scenes})


def test_a_scene_ends_soon_after_its_voice_when_the_renderer_can_make_any_length() -> None:
    jobs, result = fitted(voiced(learning_source(), 5))

    for job, scene in zip(jobs, result.plan.scenes, strict=True):
        spoken_until = max(beat.end_ms for beat in job.beats)
        assert scene.hold_frames == 0 and 6_000 <= scene.duration_ms <= 10_000
        assert 200 <= scene.duration_ms - spoken_until <= 1_000
        assert all(line.start_ms == scene.start_ms + 100 for line in scene.lines)
    assert result.plan.total_frames == sum(scene.target_frames for scene in result.plan.scenes)
    assert all(
        later.start_frame == earlier.start_frame + earlier.target_frames
        for earlier, later in zip(result.plan.scenes, result.plan.scenes[1:], strict=False)
    )


def test_synthetic_fitted_narration_keeps_silence_below_a_quarter() -> None:
    assembler = _Assembler()
    result = VideoPipeline(
        timeline_generator=_Generator(_draft()), preparation=_Prep(), renderer=_Fits(),
        narration=_Narration(), assembler=assembler, validator=_Validator(),
    ).run(voiced(learning_source(), 5))

    chunks = assembler.job.chunks
    assert 1 - sum(chunk.duration_ms for chunk in chunks) / result.plan.total_ms < 0.25
    assert all(any(cue.start_ms <= chunk.start_ms and cue.end_ms >= chunk.start_ms + chunk.duration_ms
                   for cue in result.cues) for chunk in chunks)


def test_short_voices_still_give_a_video_of_thirty_seconds_and_six_second_scenes() -> None:
    _jobs, result = fitted(voiced(learning_source(), 2, 1))

    assert result.plan.total_frames >= 30 * 24
    assert all(scene.target_frames >= 6 * 24 for scene in result.plan.scenes)


def test_a_long_voice_lengthens_its_scene() -> None:
    jobs, result = fitted(voiced(learning_source(), 7), _Narration(seconds_per_letter=0.14))

    assert all(scene.duration_ms > 10_000 for scene in result.plan.scenes)
    assert all(job.scene.target_frames * 1000 / 24 - max(b.end_ms for b in job.beats) <= 2_500
               for job in jobs)


def test_a_renderer_with_fixed_clips_keeps_the_ten_second_scenes() -> None:
    renderer = _Timed()

    run(voiced(learning_source(), 5), renderer)

    assert all(job.scene.target_frames == 240 for job in renderer.jobs)
    assert LayersSceneRenderer.fits_voice is True


def one_bit(box: tuple[int, int, int, int], size=(40, 30)) -> bytes:
    mask = Image.new("1", size, 0)
    mask.paste(1, box)
    out = io.BytesIO()
    mask.save(out, "PNG")
    return out.getvalue()


class _Function:
    def __init__(self, answers=None, error: Exception | None = None) -> None:
        self.answers, self.error, self.sent = answers or [], error, []

    def spawn(self, payload):
        self.sent.append(payload)
        function = self

        class _Call:
            def get(self, timeout):
                if function.error:
                    raise function.error
                return {"answers": function.answers}

        return _Call()


def answered(route: str, *parts, error: str | None = None) -> dict:
    return {"id": "subject", "route": route, "seconds": 1.0, "error": error,
            "parts": [{"concept": c, "score": s, "png": one_bit(b)} for c, s, b in parts]}


CROP = b"\x89PNG\r\n\x1a\ncrop"
BOXES = (("leg", (0.0, 0.5, 0.5, 1.0)),)
WINDOW = (10, 10, 50, 40)


def test_only_the_chosen_route_is_asked_and_unsure_masks_are_dropped() -> None:
    function = _Function([answered("sam3_text", ("leg", 0.8, (0, 0, 10, 10)),
                                   ("tail", 0.2, (20, 0, 30, 10)))])

    found = ModalPartCutter("sam3_text", threshold=0.3, function=function).cut(CROP, BOXES, WINDOW)

    assert [(part.concept, part.mask.size) for part in found] == [("leg", (40, 30))]
    assert function.sent == [{
        "drawings": [{"id": "subject", "png": CROP,
                      "boxes": [{"concept": "leg", "box": [0.0, 0.5, 0.5, 1.0]}]}],
        "routes": ["sam3_text"],
    }]


def test_a_part_the_model_names_twice_is_cut_once() -> None:
    function = _Function([answered("sam3_text", ("leg", 0.5, (0, 0, 10, 10)),
                                   ("leg", 0.8, (0, 0, 10, 9)))])

    found = ModalPartCutter("sam3_text", threshold=0.3, function=function).cut(CROP, BOXES, WINDOW)

    assert [part.mask.getbbox() for part in found] == [(0, 0, 10, 9)]


def test_a_chain_asks_every_route_once_and_offers_them_in_order() -> None:
    function = _Function([
        answered("sam3_box", ("leg", 0.1, (0, 0, 10, 10))),
        answered("sam2_box", error="OOM"),
        answered("sam3_text", ("leg", 0.9, (20, 0, 30, 10)), ("leg", 0.1, (0, 20, 10, 30))),
    ])

    cutter = ModalPartCutter("chain", threshold=0.3, function=function)
    offered = cutter.candidates(CROP, BOXES, WINDOW)

    assert function.sent[0]["routes"] == ["sam3_box", "sam2_box", "sam3_text"]
    assert len(function.sent) == 1
    assert [[part.mask.getbbox() for part in one] for one in offered] == [
        [(0, 0, 10, 10)], [(20, 0, 30, 10)]
    ]


def test_agreement_asks_both_and_keeps_what_both_see() -> None:
    function = _Function([
        answered("sam3_text", ("leg", 0.6, (0, 0, 10, 10))),
        answered("sam3_box", ("leg", 0.1, (0, 0, 10, 10)), ("wheel", 0.9, (20, 0, 30, 10))),
    ])

    found = ModalPartCutter("agree", threshold=0.3, function=function).cut(CROP, BOXES, WINDOW)

    assert function.sent[0]["routes"] == ["sam3_text", "sam3_box"]
    assert [part.concept for part in found] == ["leg"]


@pytest.mark.parametrize(
    "function",
    [_Function(error=RuntimeError("secret")), _Function([]),
     _Function([answered("sam2_box", error="OutOfMemoryError")]),
     _Function([{"id": "subject", "route": "sam2_box", "error": None,
                 "parts": [{"concept": "arm", "score": 1.0, "png": b"x"}]}])],
)
def test_a_failed_cut_is_one_quiet_error(function) -> None:
    with pytest.raises(VideoPipelineError) as raised:
        ModalPartCutter("sam2_box", function=function).cut(CROP, BOXES, WINDOW)

    assert raised.value.code == "VIDEO_PARTS_CUT_FAILED"


def test_an_unknown_route_is_refused() -> None:
    with pytest.raises(ValueError, match="VIDEO_PART_ROUTE_INVALID"):
        ModalPartCutter("guess")


def test_scene_pictures_are_painted_only_with_the_story_pipeline_on_the_layers_engine() -> None:
    painting = build_modal_pipeline(engine="layers", paint=True)
    drawing = build_modal_pipeline(engine="layers")
    model = build_modal_pipeline(paint=True)

    assert painting._preparation.parallel > 1
    assert type(painting._preparation._studio).__name__ == "PictureStudio"
    assert drawing._preparation._studio is None
    assert type(model._preparation).__name__ == "ModalScenePreparation"


def test_the_video_worker_service_is_told_about_the_story_pipeline() -> None:
    compose = (Path(__file__).resolve().parents[3] / "compose.yaml").read_text(encoding="utf-8")
    worker = compose[compose.index("\n  video-worker:\n") :]

    assert "SKETCH2LIFE_STORY_PIPELINE: ${SKETCH2LIFE_STORY_PIPELINE:-false}" in worker


def test_the_video_model_stays_the_default_engine() -> None:
    fields = Settings.model_fields

    assert fields["story_video_engine"].default == "ltx"
    assert fields["story_video_part_route"].default == "off"
    assert "chain" in fields["story_video_part_route"].annotation.__args__
    pipeline = build_modal_pipeline()
    assert type(pipeline._preparation).__name__ == "ModalScenePreparation"
    assert type(pipeline._renderer).__name__ == "ModalSceneRenderer"


def test_the_layers_engine_is_chosen_by_name_and_checks_no_clip() -> None:
    off = build_modal_pipeline("report", engine="layers")
    cutting = build_modal_pipeline(engine="layers", part_route="sam3_box")

    assert isinstance(off._preparation, LayersScenePreparation)
    assert isinstance(off._renderer, LayersSceneRenderer)
    # Nothing paints new things into these frames, so the clip check has nothing to look for.
    assert off._scene_check is None
    assert off._preparation._reader is None and off._preparation._cutter is None
    assert cutting._preparation._reader is not None
    assert cutting._preparation._cutter is not None
