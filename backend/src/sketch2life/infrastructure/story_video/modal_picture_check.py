"""One painted picture looked at by the vision model before it is used (FEAT-101)."""

from __future__ import annotations

import base64
import hashlib
import time
from collections.abc import Callable
from typing import Any, Final

from sketch2life.application.video_pipeline.ports import VideoPipelineError
from sketch2life.infrastructure.ai.modal_function_client import APP_NAME, FUNCTION_NAME
from sketch2life.infrastructure.ai.modal_silent_story_video import (
    _ENVIRONMENT,
    _SCRATCH_VOLUME,
    _VOLUME_VERSION,
)
from sketch2life.infrastructure.story_video.modal_staged_call import staged_call

WORKLOAD: Final = "video.picture.check"
TIMEOUT_SECONDS: Final = 600.0
FAILED: Final = "VIDEO_PICTURE_CHECK_FAILED"
_PROBLEMS: Final = frozenset(
    {"PERSON", "ANIMAL", "TEXT", "OFF_REQUEST", "UNFIT", "MIDDLE", "EXTRA"}
)
_ASKED_LENGTH: Final = 300


class ModalPictureCheck:
    def __init__(
        self,
        *,
        volume: Any | None = None,
        function: Any | None = None,
        timeout_seconds: float = TIMEOUT_SECONDS,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._volume = volume
        self._function = function
        self._timeout = timeout_seconds
        self._sleep = sleep

    def check_picture(self, picture_png: bytes, kind: str, asked: str) -> tuple[str, ...]:
        result = staged_call(
            self._resolve_volume(),
            self._resolve_function(),
            WORKLOAD,
            {
                "picture_png_b64": base64.b64encode(picture_png).decode("ascii"),
                "picture_sha256": hashlib.sha256(picture_png).hexdigest(),
                "kind": kind,
                "asked": asked[:_ASKED_LENGTH],
            },
            failed=FAILED,
            timeout_seconds=self._timeout,
            sleep=self._sleep,
        )
        answer = result.get("check")
        problems = answer.get("problems") if isinstance(answer, dict) else None
        if not isinstance(problems, list) or any(item not in _PROBLEMS for item in problems):
            raise VideoPipelineError(FAILED)
        return tuple(problems)

    def _resolve_volume(self) -> Any:
        if self._volume is None:
            import modal

            self._volume = modal.Volume.from_name(
                _SCRATCH_VOLUME, environment_name=_ENVIRONMENT, version=_VOLUME_VERSION
            )
        return self._volume

    def _resolve_function(self) -> Any:
        if self._function is None:
            import modal

            self._function = modal.Function.from_name(
                APP_NAME, FUNCTION_NAME, environment_name=_ENVIRONMENT
            )
        return self._function


__all__ = ["FAILED", "WORKLOAD", "ModalPictureCheck"]
