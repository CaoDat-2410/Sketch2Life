"""FEAT-099 S5/S6: which picture shows each sentence of a scene, and its fallback when it cannot be
shown.
"""

from __future__ import annotations

import pytest

from sketch2life.domain.layer_scene import Beat, Subject, plan_scene

LEGS = ((0.1, 0.7, 0.2, 1.0), (0.3, 0.7, 0.4, 1.0), (0.6, 0.7, 0.7, 1.0), (0.8, 0.7, 0.9, 1.0))
EARS = ((0.05, 0.0, 0.2, 0.2),)


def _subject(**changes) -> Subject:
    return Subject(
        **{
            "name": "con hươu",
            "parts": {"chân": LEGS, "tai": EARS},
            "countable": frozenset({"chân"}),
            **changes,
        }
    )


def _plan(beats, subject=None, *, age=90, first=False, last=False, duration=10_000):
    return plan_scene(
        beats=beats,
        subject=subject or _subject(),
        duration_ms=duration,
        age_months=age,
        is_first=first,
        is_last=last,
    )


def _beat(
    text: str, kind: str | None = "PART", part: str | None = None, start: int = 0, end: int = 4_000
) -> Beat:
    return Beat(text=text, start_ms=start, end_ms=end, kind=kind, part=part)


@pytest.mark.parametrize(
    "beat, template",
    [
        (_beat("Hươu là một loài thú.", "WHAT_IT_IS"), "name"),
        (_beat("Đôi tai giúp hươu nghe rõ.", part="tai"), "part"),
        (_beat("Hươu có bốn chân.", part="chân"), "count"),
        (_beat("Hươu chạy rất nhanh trên cỏ.", part="chân"), "move"),
    ],
)
def test_each_fact_gets_the_picture_that_shows_it(beat: Beat, template: str) -> None:
    scene = _plan([beat])

    assert [event.template for event in scene.events] == [template]
    assert scene.events[0].wanted is None


def test_a_part_is_shown_where_it_is_and_a_count_numbers_every_piece() -> None:
    part = _plan([_beat("Đôi tai giúp hươu nghe rõ.", part="tai")]).events[0]
    count = _plan([_beat("Hươu có bốn chân.", part="chân")]).events[0]

    assert part.boxes == EARS and part.label == "tai"
    assert count.boxes == LEGS and count.count == 4 and count.label == "chân"


def test_pieces_are_numbered_from_left_to_right_whatever_order_they_were_found_in() -> None:
    """The masks come sorted by depth and size, which made the numbers jump about."""

    found = (LEGS[2], LEGS[0], LEGS[3], LEGS[1])
    subject = _subject(parts={"chân": found})

    count = _plan([_beat("Hươu có bốn chân.", part="chân")], subject).events[0]
    recap = _plan([_beat("Tạm biệt.", None)], subject, last=True, age=60)

    assert count.boxes == LEGS
    assert next(event for event in recap.events if event.template == "count").boxes == LEGS


@pytest.mark.parametrize(
    "beat, age, template, wanted",
    [
        # Three legs were found, the sentence says four: numbering them would be wrong.
        (_beat("Hươu có bốn chân.", part="chân"), 90, "part", "count"),
        # The part was never located.
        (_beat("Cái đuôi giúp hươu giữ thăng bằng.", part="đuôi"), 90, "name", "part"),
        # No approved picture of the use, of the change or of the comparison.
        (_beat("Người ta yêu quý hươu.", "USE"), 90, "name", "use"),
        (_beat("Sừng hươu rụng rồi mọc lại.", part="sừng"), 90, "name", "change"),
        (_beat("Hươu cao hơn con chó.", "WHAT_IT_IS"), 90, "name", "compare"),
    ],
)
def test_what_cannot_be_shown_falls_back_and_says_so(
    beat: Beat, age: int, template: str, wanted: str
) -> None:
    subject = _subject(parts={"chân": LEGS[:3], "tai": EARS}) if wanted == "count" else _subject()

    event = _plan([beat], subject, age=age).events[0]

    assert (event.template, event.wanted) == (template, wanted)


def test_a_count_above_the_age_limit_is_not_numbered() -> None:
    six = tuple((i / 7, 0.7, i / 7 + 0.1, 1.0) for i in range(6))
    beat = _beat("Con kiến có sáu chân.", part="chân")

    young = _plan([beat], _subject(parts={"chân": six}), age=48).events[0]
    older = _plan([beat], _subject(parts={"chân": six}), age=90).events[0]

    assert (young.template, young.wanted) == ("part", "count")
    assert older.template == "count"


@pytest.mark.parametrize(
    "role, text", [("use", "Người ta yêu quý hươu."), ("change", "Sừng hươu rụng rồi mọc lại.")]
)
def test_an_approved_picture_unlocks_its_template(role: str, text: str) -> None:
    subject = _subject(pictures=frozenset({role}))

    assert _plan([_beat(text, "USE")], subject).events[0].template == role


def test_strokes_that_are_not_separate_pieces_are_never_numbered() -> None:
    # A shell drawn with two strokes is one shell.
    shell = _subject(name="con rùa", parts={"mai": LEGS[:2]}, countable=frozenset())

    told = _plan([_beat("Rùa có hai mai.", part="mai")], shell).events[0]
    recap = _plan([_beat("Tạm biệt rùa.", None)], shell, age=48, last=True)

    assert (told.template, told.wanted) == ("part", "count")
    assert recap.invitation is None and [event.template for event in recap.events] == ["part"]


def test_a_fact_without_a_named_part_counts_only_the_part_that_follows_the_number() -> None:
    car = _subject(
        name="ô tô",
        parts={"đường": LEGS[:1], "bánh xe": LEGS[:2]},
        countable=frozenset({"bánh xe"}),
    )

    about_wheels = _plan([_beat("Ô tô có hai bánh xe chạy trên đường.", "WHAT_IT_IS")], car).events[
        0
    ]
    other = _plan([_beat("Ô tô là xe có bốn bánh chạy trên đường.", "WHAT_IT_IS")], car).events[0]

    assert (about_wheels.template, about_wheels.label, about_wheels.count) == (
        "count",
        "bánh xe",
        2,
    )
    assert (other.template, other.boxes) == ("name", ())


def test_the_event_starts_when_its_word_is_spoken_and_ends_when_the_next_one_starts() -> None:
    first = _beat("Đôi tai giúp hươu nghe rõ.", part="tai", start=500, end=4_500)
    second = _beat("Nhìn kìa, hươu có bốn chân.", part="chân", start=5_000, end=9_000)

    events = _plan([first, second]).events

    assert events[0].start_ms == pytest.approx(
        500 + 4_000 * first.text.find("tai") / len(first.text), abs=1
    )
    assert events[1].start_ms == pytest.approx(
        5_000 + 4_000 * second.text.find("bốn") / len(second.text), abs=1
    )
    assert events[0].end_ms == events[1].start_ms and events[1].end_ms == 10_000


def test_a_sentence_without_a_fact_shows_no_template() -> None:
    assert _plan([_beat("Hươu vui vẻ đi dạo.", None)]).events == ()


def test_the_first_scene_reveals_the_drawing_and_names_it() -> None:
    scene = _plan([_beat("Chào bạn nhỏ.", None)], first=True)

    assert scene.reveal and [event.template for event in scene.events] == ["name"]


def test_the_last_scene_goes_over_the_parts_again() -> None:
    scene = _plan([_beat("Tạm biệt hươu.", None)], last=True)

    assert [event.label for event in scene.events] == ["chân", "tai"]
    assert scene.invitation is None
    assert all(event.end_ms <= 10_000 for event in scene.events)


def test_a_young_child_is_invited_to_count_once_with_a_checked_number() -> None:
    scene = _plan([_beat("Tạm biệt hươu.", None)], age=48, last=True)

    assert scene.invitation is not None
    begin, end = scene.invitation
    assert end - begin == 1_500
    counted = [event for event in scene.events if event.template == "count"]
    assert len(counted) == 1 and counted[0].count == 4 and counted[0].start_ms == end


def test_no_invitation_when_nothing_can_be_counted_for_this_age() -> None:
    scene = _plan([_beat("Tạm biệt hươu.", None)], _subject(parts={"tai": EARS}), age=48, last=True)

    assert scene.invitation is None


@pytest.mark.parametrize(
    "text, motion",
    [
        ("Hươu chạy rất nhanh.", "travel"),
        ("Chim bay trên trời.", "float"),
        ("Thỏ nhảy qua suối.", "hop"),
    ],
)
def test_a_movement_sentence_moves_the_drawing_that_way(text: str, motion: str) -> None:
    assert _plan([_beat(text, "USE")]).events[0].motion == motion


def test_a_number_about_something_else_never_numbers_the_part() -> None:
    # Three toes must not put 1, 2, 3 on three legs.
    subject = _subject(parts={"chân": LEGS[:3]})

    event = _plan([_beat("Mỗi chân hươu có ba ngón.", part="chân")], subject).events[0]

    assert (event.template, event.count, event.wanted) == ("part", 0, None)


@pytest.mark.parametrize("sentence", ["Hươu đi bộ trong rừng.", "Hươu bước đi chậm rãi."])
def test_walking_words_start_a_movement(sentence):
    scene = plan_scene(
        beats=[Beat(sentence, 500, 3_000, "USE", None)],
        subject=Subject("con hươu"),
        duration_ms=6_000,
        age_months=90,
        is_first=False,
        is_last=False,
    )

    assert [(event.template, event.motion) for event in scene.events] == [("move", "travel")]
