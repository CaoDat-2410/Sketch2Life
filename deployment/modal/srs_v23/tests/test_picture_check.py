"""FEAT-101 P3: closed questions about one painted picture before it is used."""

from __future__ import annotations

import ast
import base64
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest

MODAL_DIR = Path(__file__).resolve().parents[1]
if str(MODAL_DIR) not in sys.path:
    sys.path.insert(0, str(MODAL_DIR))

import contracts
import picture_check

PNG = b"\x89PNG\r\n\x1a\nbytes"


def asked(**changes: Any) -> dict[str, Any]:
    return {
        "picture_png_b64": base64.b64encode(PNG).decode(),
        "picture_sha256": hashlib.sha256(PNG).hexdigest(),
        "kind": "background",
        "asked": "A sunny garden with bushes.",
        **changes,
    }


def answer(*found: str, kind: str = "background") -> str:
    return json.dumps({name: name in found for name, _code in picture_check.questions(kind)})


def test_the_picture_and_the_question_for_its_kind_come_back() -> None:
    picture, question, schema = picture_check.read_request(asked())

    assert picture == PNG
    assert "A sunny garden with bushes." in question
    assert set(schema["required"]) == {name for name, _c in picture_check.questions("background")}
    prop_names = [name for name, _c in picture_check.questions("prop")]
    assert "middle_blocked" not in prop_names and "more_than_one_thing" in prop_names


def test_safety_grid_has_one_closed_verdict_question():
    pictures = picture_check.read_requests(asked(kind="safety_grid", asked="video_assets_safety_v1"))
    assert len(pictures) == 1
    _, question, schema, kind = pictures[0]
    assert kind == "safety_grid"
    assert "backgrounds and props" in question
    assert schema["required"] == ["verdict"]
    assert picture_check.grid_verdict('{"verdict":"PASS"}') == "PASS"
    assert picture_check.grid_verdict('{"verdict":"UNSAFE"}') == "UNSAFE"
    assert picture_check.grid_verdict('{"verdict":"PASS","verdict":"UNSAFE"}') == "UNKNOWN"
    assert picture_check.grid_verdict('{"verdict":"PASS","detail":"text"}') == "UNKNOWN"


def test_the_answer_becomes_problem_codes() -> None:
    assert picture_check.problems(answer(), "background") == []
    assert picture_check.problems(
        answer("person_or_hand", "unfit_for_young_child"), "background"
    ) == ["PERSON", "UNFIT"]


@pytest.mark.parametrize(
    "text", ["no", "[]", json.dumps({"person_or_hand": False}), answer(kind="prop")]
)
def test_an_incomplete_answer_is_refused(text) -> None:
    with pytest.raises(RuntimeError, match="MODAL_MODEL_OUTPUT_INVALID"):
        picture_check.problems(text, "background")


@pytest.mark.parametrize(
    "changes",
    [
        {"kind": "scene"},
        {"asked": ""},
        {"asked": "x" * 301},
        {"picture_sha256": "0" * 64},
        {"picture_png_b64": base64.b64encode(b"JPEG").decode()},
        {"extra": True},
    ],
)
def test_other_requests_are_refused(changes) -> None:
    with pytest.raises(ValueError, match="MODAL_INPUT_NOT_ALLOWED"):
        picture_check.read_request(asked(**changes))


def test_the_shared_worker_answers_the_workload() -> None:
    source = (MODAL_DIR / "language_audio_app.py").read_text(encoding="utf-8")
    routes = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "_shared_qwen_routes"
    )

    assert '"video.picture.check": check_video_picture' in ast.get_source_segment(source, routes)
    assert '"/root/picture_check.py"' in source
    assert "video.picture.check" in contracts.L4_WORKLOADS
    registry = json.loads((MODAL_DIR / "workloads.json").read_text(encoding="utf-8"))
    entry = next(w for w in registry["workloads"] if w["id"] == "video.picture.check")
    assert entry["enabled"] is False


def test_batched_requests_keep_each_pictures_question_and_order():
    items = picture_check.read_requests({"pictures": [asked(), asked(kind="prop", asked="red flower")]})
    assert [item[3] for item in items] == ["background", "prop"]
    assert "middle_blocked" in items[0][2]["required"]
    assert "more_than_one_thing" in items[1][2]["required"]
    with pytest.raises(ValueError, match="MODAL_INPUT_NOT_ALLOWED"):
        picture_check.read_requests({"pictures": [asked(), asked(picture_sha256="0" * 64)]})
