from dataclasses import replace

import pytest
from PIL import Image, ImageDraw
from test_layer_renderer import _art, _scene
from test_layer_rig_cutting import SIZE as FISH_SIZE
from test_layer_rig_cutting import share

from sketch2life.domain.layer_scene import Event
from sketch2life.domain.layer_stage import Stage
from sketch2life.infrastructure.story_video.layers.art import SubjectArt
from sketch2life.infrastructure.story_video.layers.painted import ScenePictures
from sketch2life.infrastructure.story_video.layers.renderer import LayerRenderer
from sketch2life.infrastructure.story_video.layers.setting import setting_for


@pytest.mark.parametrize("facing,direction", [("right", 1), ("left", -1)])
def test_cut_occurs_offscreen_with_grounded_continuous_crossings(facing, direction):
    size, fps = (320, 180), 12
    renderer = LayerRenderer(_art(), size=size, fps=fps, facing=facing)
    old_plate = Image.new("RGB", size, (20, 150, 80))
    new_plate = Image.new("RGB", size, (160, 90, 130))
    old = setting_for(Stage("garden", action="stay"), 1, size, key="dog", facing=facing,
                      painted=ScenePictures(old_plate))
    new = setting_for(Stage("road", action="stay"), 2, size, key="dog", facing=facing,
                      painted=ScenePictures(new_plate))
    old.backdrop = replace(old.backdrop, front=None)
    new.backdrop = replace(new.backdrop, front=None)
    scene = _scene(duration=5000, motion="travel")
    before = list(renderer.frames(scene, old, leave=True))
    old_boxes = renderer.report.subject_boxes
    after = list(renderer.frames(scene, new, enter=True))
    new_boxes = renderer.report.subject_boxes

    assert len(before) == len(after) == fps * 5
    assert before[-1].tobytes() == old_plate.tobytes()
    assert after[0].tobytes() == new_plate.tobytes()
    assert before[-1].tobytes() != after[0].tobytes()
    assert before[-12].tobytes() != old_plate.tobytes()
    assert after[12].tobytes() != new_plate.tobytes()
    ending, opening = old_boxes[-1], new_boxes[0]
    if direction > 0:
        assert ending[0] >= size[0] and opening[2] <= 0
    else:
        assert ending[2] <= 0 and opening[0] >= size[0]
    for boxes, setting in [(old_boxes, old), (new_boxes, new)]:
        assert all(abs(box[3] - setting.backdrop.ground_y * size[1]) <= 1 for box in boxes)
        assert all(-2 <= (b[0] - a[0]) * direction < size[0] / 5
                   for a, b in zip(boxes[:-1], boxes[1:], strict=True))
    assert old_boxes[0] == new_boxes[-1]
    assert ending[2] - ending[0] == opening[2] - opening[0]


def test_visual_facts_move_clear_of_crossings_and_keep_the_full_count_visible():
    size, fps = (320, 180), 12
    renderer = LayerRenderer(_art(), size=size, fps=fps, facing="right")
    setting = setting_for(Stage("garden", action="stay"), 2, size, key="dog")
    count = Event("count", 50, 450, "legs", count=4, spoken_end_ms=450)
    label = Event("part", 4400, 4900, "nose")
    scene = _scene(count, label, duration=5000)

    displays = {"legs": 0, "nose": 0}
    for index, _frame in enumerate(renderer.frames(scene, setting, enter=True, leave=True)):
        report = renderer.report
        if index < 18 or index > 41:
            assert report.labels == sum(displays.values())
        elif report.labels > sum(displays.values()):
            if "nose" in report.texts:
                displays["nose"] += 1
            else:
                assert report.numbers_shown == [1, 2, 3, 4]
                displays["legs"] += 1

    assert displays == {"legs": fps, "nose": fps}
    assert scene.events == (count, label)


def test_swimmer_beats_its_tail_and_crosses_at_swimming_depth():
    art = Image.new("RGBA", FISH_SIZE)
    draw = ImageDraw.Draw(art)
    body, tail = (40, 80, 300, 220), (270, 70, 390, 230)
    blue = (80, 150, 220, 255)
    draw.ellipse(body, fill=blue)
    draw.polygon(((270, 150), (390, 70), (390, 230)), fill=blue)
    parts = {"th\u00e2n": (share(body),), "\u0111u\u00f4i": (share(tail),)}
    size, fps = (320, 180), 24
    renderer = LayerRenderer(SubjectArt(art), size=size, fps=fps, family="swim",
                             parts=parts, facing="left")
    setting = setting_for(Stage("water", action="stay"), 2, size, key="fish", facing="left")

    list(renderer.frames(_scene(duration=5000, motion="float"), setting,
                         enter=True, leave=True))

    boxes = renderer.report.subject_boxes
    assert renderer.report.rig == "ok"
    assert boxes[0][0] >= size[0] and boxes[-1][2] <= 0
    assert all(box[3] < setting.backdrop.ground_y * size[1] for box in boxes[:36])
    assert len({box[2] - box[0] for box in boxes[:36]}) > 2


@pytest.mark.parametrize("first", [True, False])
def test_story_opening_and_ending_keep_their_original_frames(first):
    size, fps = (320, 180), 12
    renderer = LayerRenderer(_art(), size=size, fps=fps, facing="right")
    stage = Stage("garden", action="enter" if first else "cross")
    setting = setting_for(stage, 1 if first else 2, size, key="dog")
    scene = _scene(duration=7000, motion="travel", reveal=first)
    original = list(renderer.frames(scene, setting))
    crossing = list(renderer.frames(scene, setting, enter=not first, leave=first))
    unchanged = slice(0, fps) if first else slice(-fps // 2, None)

    assert [frame.tobytes() for frame in original[unchanged]] == [
        frame.tobytes() for frame in crossing[unchanged]
    ]
