"""CPU assembler of the Parent video (FEAT-093): scene clips + narration chunks -> one MP4 on the master clock.

Each scene clip fills a 1280x720 (16:9) frame at 24 fps, cut to its planned frames and extended by holding its last frame when
the narration needs more time. A scene that teaches a part shows the part's name over its first seconds. Narration chunks are trimmed to their speech and placed at their start times on a 48 kHz
track that is loudness-normalised. The container is faststart. Commands run through an injected runner, so the structure is
unit-tested without ffmpeg; the real runner calls the executable without a shell.
"""

from __future__ import annotations

import math
import subprocess
import tempfile
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Final

from PIL import Image, ImageDraw

from sketch2life.application.video_pipeline.age_profile import FPS
from sketch2life.application.video_pipeline.caption_plan import (
    MAX_LINE_CHARS,
    MAX_LINES,
    Cue,
    wrap_caption,
)
from sketch2life.application.video_pipeline.ports import (
    AssembledVideo,
    AssembleJob,
    VideoPipelineError,
)
from sketch2life.application.video_pipeline.video_plan import ScenePlan
from sketch2life.domain.drawn_part_words import PART_WORDS
from sketch2life.domain.drawn_text_check import DrawnText, select_drawn_part_label
from sketch2life.infrastructure.story_video.typography import (
    DEJAVU_FONT,
    story_font,
    story_label_font,
)

WIDTH: Final = 1280
HEIGHT: Final = 720
SAMPLE_RATE: Final = 48_000
TARGET_LUFS: Final = -16
LABEL_FONT: Final = DEJAVU_FONT
LABEL_FROM_SECONDS: Final = 0.4
LABEL_TO_SECONDS: Final = 4.4
Runner = Callable[[Sequence[str]], None]


def subprocess_runner(command: Sequence[str]) -> None:
    try:
        subprocess.run(  # noqa: S603 - fixed argv, no shell, paths are ours
            list(command), check=True, capture_output=True, timeout=600
        )
    except (OSError, subprocess.SubprocessError):
        raise VideoPipelineError("VIDEO_ASSEMBLE_FFMPEG_FAILED") from None


def _filter_path(path: Path | str) -> str:
    """A path inside a quoted filter option: forward slashes, and the drive colon escaped (Windows)."""

    return str(path).replace(chr(92), "/").replace(":", chr(92) + ":")


def _subtitle_lines(text: str) -> list[str]:
    """Balance the burned-in lines while keeping timed cue text intact."""
    lines = wrap_caption(text)
    words = text.split()
    if len(lines) <= 1:
        return lines
    if len(words) <= 5:
        return [" ".join(words)]
    pairs = [
        (" ".join(words[:cut]), " ".join(words[cut:]))
        for cut in range(3, len(words) - 2)
    ]
    first, second = min(pairs, key=lambda pair: abs(len(pair[0]) - len(pair[1])))
    return [first, second]


def _subtitle_image(
    cue: Cue, font_path: str, scene: int, records: list[DrawnText],
) -> Image.Image:
    font = story_label_font(font_path, 34)
    lines = _subtitle_lines(cue.text)
    boxes = [font.getbbox(line) for line in lines]
    width = math.ceil(max(box[2] - box[0] for box in boxes)) + 28
    line_height = 40
    image = Image.new("RGBA", (width, line_height * len(lines) + 12))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, width - 1, image.height - 1), radius=14, fill=(20, 20, 24, 140))
    for index, (line, box) in enumerate(zip(lines, boxes, strict=True)):
        x = (width - (box[2] - box[0])) / 2 - box[0]
        y = 6 + index * line_height
        draw.text((x, y - box[1]), line, font=font, fill="white")
        # The mux uses the centered overlay on a subsampled frame. Round the
        # origin down to the chroma grid and cover fractional glyph positions.
        left = (WIDTH - width) // 4 * 2 + x + box[0]
        top = (HEIGHT - image.height - 18) // 2 * 2 + y
        records.append(DrawnText(
            "caption", line, scene, cue.start_ms, cue.end_ms,
            (left, top, left + box[2] - box[0] + 1, top + box[3] - box[1]),
        ))
    return image


class FfmpegAssembler:
    def __init__(
        self, *, executable: str = "ffmpeg", runner: Runner = subprocess_runner,
        label_font: str | None = None, subtitle_font: str | None = None,
    ) -> None:
        self._exe = executable
        self._run = runner
        default_font = story_font()
        self._font = label_font or default_font
        self._subtitle_font = subtitle_font or default_font

    def assemble(self, job: AssembleJob) -> bytes:
        return self.assemble_recorded(job).video

    def assemble_recorded(self, job: AssembleJob) -> AssembledVideo:
        plan = job.plan
        clips = {clip.scene_index: clip for clip in job.clips}
        if [scene.index for scene in plan.scenes] != sorted(clips):
            raise VideoPipelineError("VIDEO_ASSEMBLE_CLIPS_INCOMPLETE")
        if not Path(self._subtitle_font).is_file():
            raise VideoPipelineError("VIDEO_ASSEMBLE_SUBTITLE_FONT_MISSING")
        if not job.cues or any(
            not any(cue.start_ms <= chunk.start_ms < cue.end_ms for cue in job.cues)
            for chunk in job.chunks
        ):
            raise VideoPipelineError("VIDEO_ASSEMBLE_CUES_MISSING")
        if any(
            not cue.text.strip() or cue.start_ms < 0 or cue.end_ms <= cue.start_ms
            or cue.end_ms > plan.total_ms or len(wrap_caption(cue.text)) > MAX_LINES
            or any(len(line) > MAX_LINE_CHARS for line in wrap_caption(cue.text))
            for cue in job.cues
        ):
            raise VideoPipelineError("VIDEO_ASSEMBLE_CUES_INVALID")
        with tempfile.TemporaryDirectory(prefix="s2l-assemble-") as directory:
            work = Path(directory)
            records: list[DrawnText] = []
            # FEAT-101: clips that need no change are joined as they are. All or none: a join without
            # re-encoding needs every part encoded alike.
            as_they_are = all(
                clips[scene.index].final
                and clips[scene.index].frames == scene.target_frames
                and scene.hold_frames == 0
                and not job.part_labels.get(scene.index)
                for scene in plan.scenes
            )
            def render_scene(scene: ScenePlan) -> tuple[Path, list[DrawnText], int]:
                labels: list[DrawnText] = []
                if as_they_are:
                    target = work / f"scene-{scene.index}.mp4"
                    target.write_bytes(clips[scene.index].video)
                    return target, labels, 0
                source = work / f"clip-{scene.index}.mp4"
                source.write_bytes(clips[scene.index].video)
                target = work / f"scene-{scene.index}.mp4"
                requested = job.part_labels.get(scene.index)
                text = requested
                if requested and job.expected_drawn_text is not None:
                    text = select_drawn_part_label(
                        requested, scene.index, job.expected_drawn_text, PART_WORDS,
                    )
                label = self._label_filter(work, scene, text, labels)
                self._run(self._scene_command(source, target, scene.target_frames, scene.hold_frames, label))
                return target, labels, int(bool(requested) and text is None)

            with ThreadPoolExecutor(max_workers=2) as pool:
                normalised = list(pool.map(render_scene, plan.scenes))
            for _, labels, _ in normalised:
                records.extend(labels)
            listing = work / "scenes.txt"
            listing.write_text(
                "".join(f"file '{path.name}'\n" for path, _, _ in normalised), encoding="utf-8",
            )
            silent = work / "silent.mp4"
            self._run([self._exe, "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(silent)])
            output = work / "final.mp4"
            self._run(self._mux_command(work, silent, output, job, plan.total_frames, records))
            if not output.is_file() or output.stat().st_size == 0:
                raise VideoPipelineError("VIDEO_ASSEMBLE_OUTPUT_MISSING")
            return AssembledVideo(
                output.read_bytes(), tuple(records), sum(row[2] for row in normalised),
            )

    def _label_filter(
        self, work: Path, scene: ScenePlan, text: str | None, records: list[DrawnText],
    ) -> str | None:
        if not text or not Path(self._font).is_file():
            return None  # a label is a help, never a reason to lose the video
        path = work / f"label-{scene.index}.txt"
        path.write_text(text, encoding="utf-8")
        first = math.ceil(LABEL_FROM_SECONDS * FPS)
        last = min(scene.target_frames - 1, math.floor(LABEL_TO_SECONDS * FPS))
        if first <= last:
            # A padded final frame preserves an active label with the picture.
            end = last + 1 + (scene.hold_frames if last == scene.target_frames - 1 else 0)
            try:
                box = story_label_font(self._font, 52).getbbox(text)
                bounds = (
                    38, 30, min(WIDTH, 75 + box[2] - box[0]), min(HEIGHT, 67 + box[3] - box[1]),
                )
            except OSError:
                bounds = (0, 0, WIDTH, HEIGHT)  # ffmpeg owns the font-loading verdict
            records.append(DrawnText(
                "part", text, scene.index, (scene.start_frame + first) * 1000 / FPS,
                (scene.start_frame + end) * 1000 / FPS,
                bounds,
            ))
        return (
            f"drawtext=fontfile='{_filter_path(self._font)}':textfile='{_filter_path(path)}':expansion=none:"
            "fontsize=52:fontcolor=0x1F2937:box=1:boxcolor=white@0.85:boxborderw=18:x=56:y=48:"
            f"enable=between(t\\,{LABEL_FROM_SECONDS}\\,{LABEL_TO_SECONDS})"
        )

    def _scene_command(self, source: Path, target: Path, frames: int, hold: int, label: str | None = None) -> list[str]:
        filters = [
            f"fps={FPS}",
            f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase",
            f"crop={WIDTH}:{HEIGHT}",
            "setsar=1",
            f"trim=end_frame={frames}",
            "setpts=PTS-STARTPTS",
        ]
        if label:
            filters.append(label)
        if hold > 0:
            filters.append(f"tpad=stop_mode=clone:stop={hold}")
        return [
            self._exe, "-y", "-threads", "2", "-filter_threads", "1", "-i", str(source), "-an", "-vf", ",".join(filters),
            "-frames:v", str(frames + max(hold, 0)), "-r", str(FPS),
            "-c:v", "libx264", "-preset", "fast", "-threads", "2", "-crf", "18", "-pix_fmt", "yuv420p", str(target),
        ]

    def _mux_command(
        self, work: Path, silent: Path, output: Path, job: AssembleJob, total_frames: int,
        records: list[DrawnText] | None = None,
    ) -> list[str]:
        records = [] if records is None else records
        total_seconds = f"{total_frames / FPS:.3f}"
        command = [self._exe, "-y", "-threads", "2", "-filter_complex_threads", "1", "-i", str(silent)]
        graph: list[str] = []
        for index, cue in enumerate(job.cues):
            path = work / f"subtitle-{index}.png"
            scene = next(
                scene for scene in reversed(job.plan.scenes) if scene.start_ms <= cue.start_ms
            )
            _subtitle_image(cue, self._subtitle_font, scene.index, records).save(path)
            command += ["-loop", "1", "-i", str(path)]
            source = "0:v" if index == 0 else f"sub{index - 1}"
            target = "vout" if index == len(job.cues) - 1 else f"sub{index}"
            graph.append(
                f"[{source}][{index + 1}:v]overlay=x=(W-w)/2:y=H-h-18:"
                f"enable='gte(t,{cue.start_ms / 1000:.3f})*lt(t,{cue.end_ms / 1000:.3f})'[{target}]"
            )
        labels: list[str] = []
        for index, chunk in enumerate(job.chunks):
            path = work / f"chunk-{index}.wav"
            path.write_bytes(chunk.wav)
            command += ["-i", str(path)]
            label = f"c{index}"
            head = chunk.trim_head_ms / 1000
            length = chunk.duration_ms / 1000
            graph.append(
                f"[{index + len(job.cues) + 1}:a]aresample={SAMPLE_RATE},aformat=channel_layouts=mono,"
                f"atrim=start={head:.3f}:duration={length:.3f},asetpts=PTS-STARTPTS,"
                f"adelay={chunk.start_ms}:all=1[{label}]"
            )
            labels.append(f"[{label}]")
        if labels:
            graph.append(
                "".join(labels) + f"amix=inputs={len(labels)}:normalize=0:dropout_transition=0,"
                f"loudnorm=I={TARGET_LUFS}:TP=-1.5:LRA=11,apad=whole_dur={total_seconds}[aout]"
            )
            command += ["-filter_complex", ";".join(graph), "-map", "[vout]", "-map", "[aout]"]
        else:
            raise VideoPipelineError("VIDEO_ASSEMBLE_NO_NARRATION")
        command += [
            "-c:v", "libx264", "-preset", "fast", "-threads", "2", "-crf", "18", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-ar", str(SAMPLE_RATE), "-ac", "1",
            "-t", total_seconds, "-movflags", "+faststart", str(output),
        ]
        return command


__all__ = ["FfmpegAssembler", "subprocess_runner"]
