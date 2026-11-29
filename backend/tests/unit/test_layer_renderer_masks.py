"""FEAT-099 P3: the renderer moving a subject whose parts were found as masks."""

from __future__ import annotations

import pytest
from PIL import ImageChops, ImageDraw

from sketch2life.benchmark.part_masks.scoring_set import draw_subject, load_recipe
from sketch2life.domain.layer_scene import Event, LayerScene
from sketch2life.infrastructure.story_video.layers.art import cut_subject, paper_mask
from sketch2life.infrastructure.story_video.layers.parts import cropped
from sketch2life.infrastructure.story_video.layers.renderer import LayerRenderer

SIZE, FPS = (640, 360), 12


def prepared(subject: str):
    drawing = draw_subject(load_recipe(subject), "filled")
    mask = paper_mask(drawing.image)
    return cut_subject(drawing.image, mask), cropped(drawing.parts, mask.getbbox())


def renderer(subject: str, family: str, **options) -> LayerRenderer:
    art, found = prepared(subject)
    return LayerRenderer(art, family=family, masks=found, size=SIZE, fps=FPS, **options)


def moving(motion: str, duration_ms: int = 5_000) -> LayerScene:
    return LayerScene(
        duration_ms, motion, "none",
        (Event("move", 300, duration_ms - 100, "đi", motion=motion),),
    )


def test_a_dog_with_found_legs_walks_across() -> None:
    made = renderer("dog", "legs")

    frames = list(made.frames(moving("travel")))

    assert made.report.rig == "ok" and made.report.walked_px > 20
    assert made.report.outside_frame == 0
    assert ImageChops.difference(frames[0], frames[-1]).getbbox() is not None


def test_a_subject_whose_family_does_not_fit_moves_as_a_whole() -> None:
    made = renderer("dog", "wheels")

    list(made.frames(moving("travel", 1_000)))

    assert made.report.rig == "NO_PARTS" and made.report.walked_px == 0


def test_a_direction_from_the_reading_is_used() -> None:
    assert renderer("dog", "legs", facing="front").report.rig == "NO_FACING"
    assert renderer("dog", "legs", facing="left").report.rig == "ok"


def test_the_same_masks_give_the_same_frames() -> None:
    scene = moving("float", 1_000)

    first = [frame.tobytes() for frame in renderer("butterfly", "wings").frames(scene)]
    again = [frame.tobytes() for frame in renderer("butterfly", "wings").frames(scene)]

    assert first == again and len(set(first)) > 1


@pytest.mark.parametrize("template,leaders", [("count", 0), ("part", 1)])
def test_only_a_single_part_is_joined_to_its_label(monkeypatch, template, leaders) -> None:
    """The numbers already point at counted pieces; a line to their middle would end on the body."""

    lines: list[tuple] = []
    drawn = ImageDraw.ImageDraw.line

    def watched(draw, xy, *args, **kwargs):
        if kwargs.get("fill") == (214, 100, 0):  # the engine's orange
            lines.append(xy)
        return drawn(draw, xy, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "line", watched)
    made = renderer("dog", "legs")
    boxes = ((0.15, 0.7, 0.25, 1.0), (0.6, 0.7, 0.7, 1.0))
    event = Event(template, 0, 2_000, "chân", boxes, 2 if template == "count" else 0)

    made.still(LayerScene(2_000, "rest", "none", (event,)), 1_500)
    reach = made.report.number_radius + 1
    to_label = [  # a number's own short line starts at the number
        line for line in lines
        if not any(abs(line[0] - x) < 1 and abs(line[1] - y) <= reach
                   for x, y in made.report.number_places.values())
    ]

    assert made.report.labels == 1 and len(to_label) == leaders


def test_masks_take_the_place_of_boxes_for_the_labels() -> None:
    made = renderer("car", "wheels")

    scene = LayerScene(
        2_000, "travel", "none",
        (Event("part", 200, 1_800, "bánh xe", boxes=((0.1, 0.7, 0.35, 1.0),)),),
    )
    list(made.frames(scene))

    assert made.report.rig == "ok" and made.report.rings > 0
