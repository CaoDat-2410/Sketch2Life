"""FEAT-101 P2: one model writes the story and its pictures, code places the facts, a second
request reviews it."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

MODAL_DIR = Path(__file__).resolve().parents[1]
if str(MODAL_DIR) not in sys.path:
    sys.path.insert(0, str(MODAL_DIR))

import learning_story
import video_director

FACTS = [
    {"id": "f1", "kind": "WHAT_IT_IS", "part": None, "text": "Con ong là một loài côn trùng.",
     "key_terms": ["côn trùng"]},
    {"id": "f2", "kind": "PART", "part": "cánh", "text": "Con ong bay bằng đôi cánh.",
     "key_terms": ["cánh"]},
    {"id": "f3", "kind": "PART", "part": "râu", "text": "Con ong ngửi bằng hai râu.",
     "key_terms": ["râu"]},
    {"id": "f4", "kind": "PART", "part": "chân", "text": "Con ong đứng trên các chân.",
     "key_terms": ["chân"]},
    {"id": "f5", "kind": "USE", "part": None, "text": "Con ong giúp hoa kết quả.",
     "key_terms": ["hoa"]},
]


def data(**changes: Any) -> dict[str, Any]:
    block = {
        "schema_version": learning_story.REQUEST_SCHEMA, "scene_count": 5, "scene_seconds": 10,
        "max_words": 25, "fact_count": 5, "facts": FACTS, "fact_source": "CHECKED",
        "motion_hints": [], "setting": "", "interest_tags": [], "direction": True,
    }
    return {
        "confirmed_subject": "con ong", "visible_features": ["cánh", "râu"], "topic": "côn trùng",
        "child_age_months": 60, "adult_confirmed_idea": "", "rewrite_instruction": None,
        "learning": {**block, **changes},
    }


def scene(number: int, **changes: Any) -> dict[str, Any]:
    return {
        "title": f"Cảnh {number}", "story_1": "Con ong vui bay trong vườn.",
        "story_2": "Nắng chiếu ấm áp.", "story_3": "Hoa nở đầy.", "key_term": "ong",
        "background_en": "A sunny garden with soft green hills.",
        "props": [{"name_en": "red flower", "side": "right", "size": "medium"}],
        "stage": {"place": "garden", "light": "day", "view": "medium", "things": ["flower"],
                  "move": "stay"},
        **changes,
    }


class Model:
    """Answers the writer with what the schema asks for, and the reviewer with queued flags."""

    def __init__(
        self, *reviews: dict[int, list[str]], writes: list[dict] | None = None,
        own: list[str] | None = None,
    ) -> None:
        self.own = own or []
        self.reviews = list(reviews)
        self.writes = list(writes or [])
        self.calls: list[tuple[str, str, dict]] = []

    def __call__(self, system: str, prompt: str, schema: dict, length: int) -> str:
        self.calls.append((system, prompt, schema))
        properties = schema["properties"]
        if "reviews" in properties:
            flags = self.reviews.pop(0) if self.reviews else {}
            listed = []
            for number in properties["reviews"]["items"]["properties"]["scene"]["enum"]:
                found = flags.get(number, [])
                if found == ["no answer"]:
                    continue
                listed.append({
                    "scene": number,
                    **{name: name in found for name in video_director.QUESTIONS},
                })
            return json.dumps({"reviews": listed})
        changes = self.writes.pop(0) if self.writes else {}
        scenes = {}
        for key, wanted in properties["scenes"]["properties"].items():
            number = int(key.split("_")[1])
            written = scene(number, **changes.get(number, {}))
            scenes[key] = {name: written[name] for name in wanted["properties"]}
        answer = {"scenes": scenes}
        if "title" in properties:
            answer["title"] = "Con ong chăm chỉ"
        if "own_words_en" in properties:
            answer["own_words_en"] = self.own
        return json.dumps(answer, ensure_ascii=False)

    def writers(self) -> list[dict]:
        return [schema for _s, _p, schema in self.calls if "scenes" in schema["properties"]]


def run(model: Model, **changes: Any):
    return learning_story.generate_learning_story(data(**changes), model)


def narrations(story: dict) -> list[str]:
    return [item["narration"] for item in story["scenes"]]


def test_the_facts_are_placed_word_for_word_and_the_story_follows() -> None:
    story, learning = run(Model())

    spoken = narrations(story)
    assert spoken[0].startswith("Con ong là một loài côn trùng.")
    for fact in FACTS:
        assert sum(fact["text"] in line for line in spoken) == 1
    assert all(len(line.split()) <= 25 for line in spoken)
    assert learning["scenes"][0]["fact_id"] == "f1"
    assert learning["fact_source"] == "CHECKED"


def test_the_writer_is_not_asked_to_write_the_facts() -> None:
    model = Model()

    run(model)

    wanted = model.writers()[0]["properties"]["scenes"]["properties"]
    two_facts = [
        key for key, item in wanted.items() if "story_2" not in item["properties"]
    ]
    assert two_facts, "a scene with two facts asks for one story sentence"
    assert all("narration" not in item["properties"] for item in wanted.values())


def test_director_uses_lesson_activity_and_rewrite_without_promoting_notes_to_facts() -> None:
    request = data()
    request.update({
        "lesson_direction": "Follow the garden journey.",
        "lesson_subject_learning_notes": "Unverified lesson note.",
        "primary_activity": {"title": "Observe flowers", "objective": "Notice colors"},
        "rewrite_instruction": "Keep the ending gentle.",
    })
    assert learning_story.request_valid(request["learning"])
    model = Model({1: ["new_claim"]})
    learning_story.generate_learning_story(request, model)
    writers = [prompt for _system, prompt, schema in model.calls if "scenes" in schema["properties"]]
    assert len(writers) >= 2
    for prompt in writers:
        for value in ("Follow the garden journey.", "Unverified lesson note.",
                      "Observe flowers", "Notice colors", "Keep the ending gentle."):
            assert value in prompt
        assert "not verified facts" in prompt


def test_parent_prompt_without_lesson_inputs_has_no_lesson_directive() -> None:
    model = Model()
    run(model)
    assert "Follow the teacher's lesson" not in model.calls[0][1]


def test_every_scene_carries_its_picture_direction() -> None:
    _story, learning = run(Model())

    first = learning["scenes"][0]["direction"]
    assert first == {
        "background_en": "A sunny garden with soft green hills.",
        "props": [{"name_en": "red flower", "side": "right", "size": "medium"}],
    }
    assert learning["scenes"][0]["setting_en"] == first["background_en"]
    assert learning["scenes"][0]["stage"]["place"] == "garden"
    assert learning["review"] == {"scenes": []}


def test_the_review_is_a_separate_request_that_sees_the_written_scenes() -> None:
    model = Model()

    run(model)

    reviews = [(s, p) for s, p, schema in model.calls if "reviews" in schema["properties"]]
    assert len(reviews) == 1
    assert reviews[0][0] != model.calls[0][0]
    assert "Con ong vui bay trong vườn." in reviews[0][1]


def test_only_a_flagged_scene_is_written_again() -> None:
    model = Model({2: ["new_claim"]}, writes=[{}, {2: {"story_1": "Con ong đi chơi xa nhà."}}])

    story, learning = run(model)

    again = model.writers()[1]["properties"]["scenes"]["properties"]
    assert list(again) == ["scene_2"] and "title" not in model.writers()[1]["properties"]
    assert "Con ong đi chơi xa nhà." in narrations(story)[1]
    assert learning["review"] == {"scenes": []}


def test_a_claim_that_stays_leaves_the_scene_with_only_its_facts() -> None:
    flagged = {2: ["new_claim"]}
    model = Model(flagged, flagged, flagged)

    story, learning = run(model)

    assert len(model.writers()) == 3  # the first draft and two rewrites
    second = narrations(story)[1]
    told = [fact["text"] for fact in FACTS if fact["text"] in second]
    assert second == " ".join(told) and told
    assert learning["review"] == {"scenes": []}


@pytest.mark.parametrize(
    "reviews",
    [
        ({2: ["new_claim"]}, {2: ["new_claim"]}, {2: ["no answer"]}),
        ({2: ["no answer"]},) * 3,
    ],
)
def test_a_story_the_reviewer_never_answered_about_is_not_told(reviews) -> None:
    model = Model(*reviews)

    with pytest.raises(learning_story.LearningStoryError, match="LEARNING_VISUAL_MISMATCH"):
        run(model)

def test_something_unsafe_that_was_never_looked_at_again_still_stops_the_story() -> None:
    model = Model({2: ["unsafe"]}, {2: ["no answer"]}, {2: ["no answer"]})

    with pytest.raises(learning_story.LearningStoryError, match="LEARNING_UNSAFE"):
        run(model)


def test_a_scene_the_reviewer_missed_once_is_written_again() -> None:
    model = Model({2: ["no answer"]})

    story, learning = run(model)

    assert len(model.writers()) == 2 and learning["review"] == {"scenes": []}
    assert "Con ong vui bay trong vườn." in narrations(story)[1]


def test_a_picture_or_age_doubt_that_stays_is_shown_to_the_adult() -> None:
    flagged = {3: ["mismatch", "age_unfit"]}
    model = Model(flagged, flagged, flagged)

    with pytest.raises(learning_story.LearningStoryError, match="LEARNING_VISUAL_MISMATCH"):
        run(model)

def test_something_unsafe_that_stays_stops_the_story() -> None:
    flagged = {1: ["unsafe"]}

    with pytest.raises(learning_story.LearningStoryError, match="LEARNING_UNSAFE"):
        run(Model(flagged, flagged, flagged))


@pytest.mark.parametrize(
    "sentence",
    ["Con ong cầm súng bay đi.", "Con ong bay đi đâu?", "Bé nhìn con ong và"],
)
def test_a_sentence_the_rules_refuse_is_rewritten_then_dropped(sentence) -> None:
    broken = {2: {"story_1": sentence, "story_2": sentence}}
    model = Model(writes=[broken, broken, broken])

    story, _learning = run(model)

    assert len(model.writers()) == 3
    assert sentence.rstrip(".") not in narrations(story)[1]


@pytest.mark.parametrize(
    "background",
    ["A child waving in a sunny park with trees.", "Một khu vườn đầy nắng đẹp."],
)
def test_a_background_the_painter_may_not_have_is_replaced(background) -> None:
    broken = {1: {"background_en": background}}
    model = Model(writes=[broken, broken, broken])

    _story, learning = run(model)

    painted = learning["scenes"][0]["direction"]["background_en"]
    assert painted == video_director.PLACE_SCENERY["garden"]


def test_a_prop_that_would_paint_a_person_is_left_out() -> None:
    props = [{"name_en": "a boy", "side": "left", "size": "small"},
             {"name_en": "tall tree", "side": "left", "size": "large"}]
    model = Model(writes=[{1: {"props": props}}])

    _story, learning = run(model)

    assert learning["scenes"][0]["direction"]["props"] == [props[1]]


def test_the_subject_is_named_in_three_scenes_at_least() -> None:
    quiet = {n: {"story_1": "Nắng chiếu ấm áp.", "story_2": "Gió thổi nhẹ."} for n in range(1, 6)}
    facts = [
        {**fact, "text": fact["text"].replace("Con ong", "Nó"),
         "key_terms": fact["key_terms"]}
        for fact in FACTS
    ]
    model = Model(writes=[quiet])

    story, _learning = run(model, facts=facts)

    assert sum("ong" in line.split() or "ong." in line for line in narrations(story)) >= 3


def test_the_backend_shape_is_kept() -> None:
    story, learning = run(Model())

    assert story["schema_version"] == "sketch2life.story-revision.v1"
    assert story["duration_ms"] == 50_000
    assert set(learning) == {"fact_source", "facts", "scenes", "review"}


def test_the_new_sources_and_the_direction_switch_are_accepted() -> None:
    assert learning_story.request_valid(data()["learning"])
    assert learning_story.request_valid(data(fact_source="OBSERVATION")["learning"])
    plain = {k: v for k, v in data()["learning"].items() if k != "direction"}
    assert learning_story.request_valid(plain)
    assert not learning_story.request_valid(data(direction="yes")["learning"])


def test_the_worker_image_carries_the_director() -> None:
    source = (MODAL_DIR / "language_audio_app.py").read_text(encoding="utf-8")

    assert 'add_local_file(str(_director_file), "/root/video_director.py")' in source
    assert source.count('"/root/video_director.py"') == 2  # the story image and the vLLM image


# ------------------------------------------------------ the review on its own (FEAT-101 P0a)
def review_request(count: int = 2, **changes: Any) -> dict[str, Any]:
    return {
        "schema_version": "sketch2life.video-review-input.v1", "subject": "con ong",
        "child_age_months": 60,
        "scenes": [
            {"scene": n, "facts": ["Con ong là một loài côn trùng."],
             "story": ["Con ong vui bay."], "background_en": "A sunny garden.",
             "props": ["red flower"], "move": "stay"}
            for n in range(1, count + 1)
        ],
        **changes,
    }


def test_the_review_can_be_asked_about_given_scenes() -> None:
    model = Model({2: ["new_claim", "mismatch"]})

    result = video_director.review_input(review_request(), model)

    assert result == {
        "schema_version": "sketch2life.video-review.v1",
        "scenes": [
            {"scene": 1, "flags": []}, {"scene": 2, "flags": ["new_claim", "mismatch"]},
        ],
    }
    _system, prompt, _schema = model.calls[0]
    assert "Con ong vui bay." in prompt and "new_claim" in prompt


@pytest.mark.parametrize(
    "changes",
    [
        {"schema_version": "other"}, {"subject": ""}, {"child_age_months": 20}, {"scenes": []},
        {"scenes": [{"scene": 1}]}, {"extra": 1},
    ],
)
def test_other_review_requests_are_refused(changes) -> None:
    with pytest.raises(ValueError, match="MODAL_INPUT_NOT_ALLOWED"):
        video_director.review_input(review_request(**changes), Model())


def test_the_shared_worker_answers_the_review_workload() -> None:
    import contracts

    source = (MODAL_DIR / "language_audio_app.py").read_text(encoding="utf-8")

    assert '"video.script.review": review_video_script' in source
    assert "video.script.review" in contracts.L4_WORKLOADS
    registry = json.loads((MODAL_DIR / "workloads.json").read_text(encoding="utf-8"))
    entry = next(w for w in registry["workloads"] if w["id"] == "video.script.review")
    assert entry["enabled"] is False


# What the first real answers of the model did (P0a smoke run).


def test_a_letter_that_is_not_vietnamese_is_written_again_and_never_told() -> None:
    foreign = {2: {"story_1": "Tranh vẽ rất 鲜.", "story_2": "Nắng chiếu ấm áp."}}
    model = Model(writes=[foreign] * 3)

    story, _learning = run(model)

    assert len(model.writers()) == 3
    assert all("鲜" not in line for line in narrations(story))


def test_a_title_or_key_word_in_other_letters_is_replaced() -> None:
    model = Model(writes=[{2: {"title": "蜜蜂", "key_term": "蜜蜂"}}])

    story, learning = run(model)

    assert story["scenes"][1]["title"] == "Cảnh 2"
    assert learning["scenes"][1]["key_term"] == "con ong"


def test_a_story_sentence_that_only_says_the_fact_again_is_left_out() -> None:
    echo = {1: {"story_1": "Con ong là loài côn trùng.", "story_2": "Con ong vui bay trong vườn."}}
    model = Model(writes=[echo])

    story, _learning = run(model)

    first = narrations(story)[0]
    assert "Con ong là loài côn trùng." not in first
    assert "Con ong vui bay trong vườn." in first and len(model.writers()) == 1


def test_the_same_story_sentence_is_told_once() -> None:
    twice = {1: {"story_1": "Nắng chiếu ấm áp.", "story_2": "Nắng chiếu ấm áp."}}

    story, _learning = run(Model(writes=[twice]))

    assert narrations(story)[0].count("Nắng chiếu ấm áp.") == 1


def test_a_scene_whose_story_only_repeats_the_facts_is_written_again() -> None:
    echo = {1: {key: "Con ong là loài côn trùng." for key in video_director.STORY_KEYS}}
    model = Model(writes=[echo])

    story, _learning = run(model)

    assert list(model.writers()[1]["properties"]["scenes"]["properties"]) == ["scene_1"]
    assert "Con ong vui bay trong vườn." in narrations(story)[0]


@pytest.mark.parametrize(
    "background",
    ["flat ground with soft yellow crayon strokes", "flat ground with white crayon border"],
)
def test_a_background_that_shows_no_place_becomes_the_scenery_of_the_stage(background) -> None:
    model = Model(writes=[{2: {"background_en": background}}] * 3)

    _story, learning = run(model)

    assert len(model.writers()) == 3
    shown = learning["scenes"][1]["direction"]["background_en"]
    assert shown == video_director.PLACE_SCENERY["garden"]


def test_every_place_has_scenery_that_may_be_painted() -> None:
    assert set(video_director.PLACE_SCENERY) == set(learning_story.STAGE_LISTS["place"])
    for text in video_director.PLACE_SCENERY.values():
        assert video_director._shows_a_place(text) and 8 <= len(text) <= 200


def test_the_writer_is_told_what_a_background_is_and_to_keep_the_character_moving() -> None:
    model = Model()

    run(model)

    prompt = model.calls[0][1]
    assert "A sunny flower garden" in prompt and "chỉ chọn stay" in prompt
    assert "không lặp lại câu facts" in prompt


# What the ten scripts of the first full run did (P0a).


def cap() -> int:
    return data()["learning"]["max_words"] * learning_story.MAX_CHARS_PER_WORD


def test_a_sentence_field_has_room_for_a_whole_sentence() -> None:
    model = Model()

    run(model)

    for item in model.writers()[0]["properties"]["scenes"]["properties"].values():
        assert item["properties"]["story_1"]["maxLength"] == cap()


def test_a_fact_said_again_inside_a_longer_field_is_told_once() -> None:
    echo = {1: {"story_1": "Con ong là một loài côn trùng. Con ong thức dậy.", "story_2": ""}}

    story, _learning = run(Model(writes=[echo]))

    first = narrations(story)[0]
    assert first.count("Con ong là một loài côn trùng.") == 1
    assert "Con ong thức dậy." in first


def test_the_words_left_over_when_the_length_cuts_a_field_are_not_told() -> None:
    long = "Con ong thức dậy. " + "Nó vươn vai thật lâu " * 20
    cut = {2: {"story_1": long[: cap()], "story_2": "", "story_3": ""}}

    story, _learning = run(Model(writes=[cut]))

    second = narrations(story)[1]
    assert "Con ong thức dậy." in second and "Nó vươn vai" not in second


def test_a_sentence_without_its_full_stop_is_kept_when_nothing_cut_it() -> None:
    open_end = {2: {"story_1": "Con ong đi chơi xa nhà"}}

    story, _learning = run(Model(writes=[open_end]))

    assert "Con ong đi chơi xa nhà." in narrations(story)[1]


def test_an_unfinished_sentence_inside_a_field_never_loses_the_story() -> None:
    inner = {2: {"story_1": "Con ong bay đến vì. Nắng đẹp.", "story_2": "", "story_3": ""}}
    model = Model(writes=[inner] * 3)

    story, _learning = run(model)

    assert len(model.writers()) == 3
    assert "đến vì" not in narrations(story)[1]


def test_a_story_too_long_for_its_scene_is_written_again_shorter() -> None:
    long = {2: {"story_1": "Con ong " + "bay rất xa " * 8 + "nhé.", "story_2": "", "story_3": ""}}
    model = Model(writes=[long])

    story, _learning = run(model)

    assert list(model.writers()[1]["properties"]["scenes"]["properties"]) == ["scene_2"]
    assert "Con ong vui bay trong vườn." in narrations(story)[1]


def prop(name: str) -> dict[str, str]:
    return {"name_en": name, "side": "left", "size": "small"}


def test_a_prop_that_is_the_subject_or_one_of_its_parts_is_not_painted_beside_it() -> None:
    listed = [prop("honey bee"), prop("Wings"), prop("wooden hive")]
    model = Model(writes=[{1: {"props": listed}}], own=["bee", "wing", "antenna"])

    _story, learning = run(model)

    names = [item["name_en"] for item in learning["scenes"][0]["direction"]["props"]]
    assert names == ["wooden hive"]


def test_a_picture_frame_or_the_same_prop_twice_is_not_painted() -> None:
    listed = [prop("picture_frame"), prop("red flower"), prop("Red flower")]

    _story, learning = run(Model(writes=[{1: {"props": listed}}]))

    names = [item["name_en"] for item in learning["scenes"][0]["direction"]["props"]]
    assert names == ["red flower"]


def test_the_writer_is_asked_for_the_english_names_of_the_subject() -> None:
    model = Model()

    run(model)

    first = model.writers()[0]["properties"]
    assert first["own_words_en"]["type"] == "array"
    assert "own_words_en" in model.calls[0][1]


def painted_props(learning: dict, number: int = 1) -> list[str]:
    return [item["name_en"] for item in learning["scenes"][number - 1]["direction"]["props"]]


@pytest.mark.parametrize(("background", "name"), [
    ("A wooden fence with green bushes and a blue sky.", "wooden fence"),
    ("A bright window sill with a small potted plant.", "potted plant"),
    ("A field of yellow flowers with a dirt path.", "flower"),
    ("A meadow with two round bushes near a pond.", "green bush"),
])
def test_a_prop_the_background_already_shows_is_not_painted_again(background, name) -> None:
    listed = [prop(name), prop("red mushroom")]

    _story, learning = run(Model(writes=[{1: {"background_en": background, "props": listed}}]))

    assert painted_props(learning) == ["red mushroom"]


@pytest.mark.parametrize("move", ["go_to", "land_on"])
def test_no_second_one_is_painted_even_where_the_subject_goes_to_it(move) -> None:
    stage = {"place": "room", "light": "day", "view": "medium", "things": ["bush"], "move": move}
    changes = {"background_en": "A cozy room corner with a wooden table and a window.",
               "props": [prop("table")], "stage": stage}

    _story, learning = run(Model(writes=[{1: changes}]))

    assert painted_props(learning) == []


@pytest.mark.parametrize("name", [
    "water", "green grass", "sand", "bright sun", "moon", "stars", "glass window", "white clouds",
    "small stream", "dirt path",
])
def test_scenery_and_sky_are_never_pasted_as_a_prop(name) -> None:
    listed = [prop(name), prop("red ball")]

    _story, learning = run(Model(writes=[{1: {"props": listed}}]))

    assert painted_props(learning) == ["red ball"]


@pytest.mark.parametrize("name", [
    "round stone", "tree branch", "pink coral", "sunflower seed", "water bottle", "paper boat",
])
def test_a_small_thing_named_with_a_scenery_word_stays(name) -> None:
    _story, learning = run(Model(writes=[{1: {"props": [prop(name)]}}]))

    assert painted_props(learning) == [name]


# ---------------------------------------------------------------- talk about the picture
@pytest.mark.parametrize("sentence", [
    "Con chó nằm xuống và nhắm mắt.",
    "Con chó ngồi xuống.",
    "Con chó ngủ ngon.",
    "Con chó nhảy lên.",
    "Con chó cầm một bông hoa.",
    "Con chó khép đôi mắt.",
])
def test_unsupported_pose_and_actions_are_rewritten(sentence) -> None:
    broken = {2: {"story_1": sentence, "story_2": "", "story_3": ""}}
    model = Model(writes=[broken])

    story, _learning = run(model)

    assert sentence not in narrations(story)[1]
    assert len(model.writers()) > 1
    assert video_director._PROBLEMS["PICTURE_ACTION"] in model.calls[2][1]


@pytest.mark.parametrize("sentence", [
    "Con chó dùng mũi húc quả bóng.",
    "Con chó chạm vào quả bóng.",
    "Con chó ngửi bông hoa.",
    "Con chó liếm quả bóng.",
    "Con chó cầm quả bóng.",
    "Con chó đá quả bóng.",
    "Con chó chơi với quả bóng.",
])
def test_prop_contact_is_rewritten_as_visible_action(sentence) -> None:
    model = Model(writes=[{2: {"story_1": sentence, "story_2": "", "story_3": ""}}])

    story, _learning = run(model)

    assert sentence not in narrations(story)[1]
    assert len(model.writers()) > 1
    assert video_director._PROBLEMS["PICTURE_ACTION"] in model.calls[2][1]


def test_supported_walking_does_not_trigger_pose_check() -> None:
    plan = video_director._Plan(
        {"confirmed_subject": "con chó", "visible_features": [],
         "learning": {"scene_count": 1, "max_words": 25, "fact_source": "OBSERVATION"}},
        [{"text": "Con chó có bốn chân.", "key_terms": []}],
    )
    scene = {"story_1": "Con chó đi trong vườn.", "background_en": "A calm garden with green grass."}
    assert "PICTURE_ACTION" not in video_director._code_problems(plan, 1, scene)


@pytest.mark.parametrize("sentence", [
    "Con ong bay về phía bức tranh.",
    "Nó đậu xuống khung tranh cũ.",
    "Con ong ngủ ngon trong tranh.",
    "Nó nằm yên trên mặt giấy phẳng.",
    "Nó chờ bạn nhỏ đến xem.",
    "Nó vẫy chào mọi người.",
])
def test_a_story_sentence_about_the_picture_or_its_viewer_is_not_told(sentence) -> None:
    written = {2: {"story_1": sentence, "story_2": "Con ong vui bay trong vườn.", "story_3": ""}}

    story, _learning = run(Model(writes=[written]))

    assert sentence not in narrations(story)[1]
    assert "Con ong vui bay trong vườn." in narrations(story)[1]


def test_a_scene_that_only_talks_about_the_picture_is_written_again_and_told_why() -> None:
    only = {2: {"story_1": "Con ong bay về phía bức tranh.", "story_2": "", "story_3": ""}}
    model = Model(writes=[only])

    story, _learning = run(model)

    assert list(model.writers()[1]["properties"]["scenes"]["properties"]) == ["scene_2"]
    again = [p for _s, p, schema in model.calls if "scenes" in schema["properties"]][1]
    assert video_director._PROBLEMS["META"] in again
    assert "Con ong vui bay trong vườn." in narrations(story)[1]


def test_when_it_keeps_talking_about_the_picture_the_scene_tells_its_facts() -> None:
    only = {2: {"story_1": "Con ong bay về phía bức tranh.", "story_2": "", "story_3": ""}}

    story, _learning = run(Model(writes=[only] * 3))

    assert "bức tranh" not in narrations(story)[1]
    assert "Con ong bay bằng đôi cánh." in narrations(story)[1]


@pytest.mark.parametrize("words", [
    "không nhắc tới bức tranh, khung tranh, tờ giấy hay người xem",
    "đồ vật nhỏ, rời, đếm được",
    "đừng tả nó trong background_en",
])
def test_the_writer_is_told_the_rules_the_readers_hold_it_to(words) -> None:
    model = Model()

    run(model)

    assert words in model.calls[0][1]


def test_the_writer_is_told_that_props_are_not_things_of_the_background() -> None:
    model = Model()

    run(model)

    assert "props không lặp lại thứ đã tả trong background_en" in model.calls[0][1]


@pytest.mark.parametrize("field", ["lesson_direction", "lesson_subject_learning_notes", "primary_activity"])
def test_lesson_questions_are_context_for_statement_narration(field: str) -> None:
    request = data()
    request[field] = {"title": "What can you see?"} if field == "primary_activity" else "What can you see?"
    model = Model()

    story, _learning = learning_story.generate_learning_story(request, model)

    assert "What can you see?" in model.calls[0][1]
    assert "write only statements, never questions" in model.calls[0][1]
    assert all("?" not in line and line.endswith((".", "!")) for line in narrations(story))


@pytest.mark.parametrize("source", ["fact", "subject"])
def test_question_in_verbatim_input_is_rejected_before_writing(source: str) -> None:
    request = data()
    facts = [dict(fact) for fact in FACTS]
    if source == "fact":
        facts[0]["text"] = "A question?"
    else:
        request["confirmed_subject"] = "question?"
    model = Model()

    with pytest.raises(learning_story.LearningStoryError, match="LEARNING_NARRATION_NOT_A_STATEMENT"):
        video_director.generate(request, facts, model)
    assert not model.calls


def test_each_observation_passes_the_actual_script_statement_check() -> None:
    from sketch2life.application.services.story_knowledge import observation_facts

    facts = observation_facts("con ong", [f"part {n}" for n in range(8)], count=9)
    facts += observation_facts("con ong", [], count=5)
    for fact in facts:
        scene = {"title": "Canh", "narration": f"{fact['text']} Con ong vui bay.",
                 "key_term": "ong", "action_en": "fly", "setting_en": "garden"}
        assert learning_story.check_script(
            {"title": "Ong", "scenes": [scene] * 3}, [[fact]] * 3,
            subject="con ong", max_words=30,
        ) is None
