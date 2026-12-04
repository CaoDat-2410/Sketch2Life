"""The backend video worker's safety side: it keeps the G3 receipts while a video is composed, and
decides at the completion boundary whether the video may be published (G4).

Everything expected of a video is read from the backend's own rows. Any block, fault or missing
evidence refuses publication; only fixed codes leave this module.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from sketch2life.application.ports.safety_receipt import SafetyReceiptRepository
from sketch2life.application.ports.story_run_lifecycle import PURGE_STATES
from sketch2life.application.ports.story_video import GenerationRecord, VideoRenderResult
from sketch2life.application.services.input_safety_receipts import context_texts
from sketch2life.application.services.safety_receipt_policy import VIDEO_ASSET_POLICY
from sketch2life.application.services.video_frame_sampling import (
    FRAME_POLICY_VERSION,
    frame_grid_count,
    frame_grids,
)
from sketch2life.application.services.video_manifest_builder import (
    CAPTION_TEXT_MISMATCH,
    NARRATION_TEXT_MISMATCH,
    VideoEvidence,
    story_text_digest,
)
from sketch2life.application.services.video_manifest_verification import verify_video_manifest
from sketch2life.application.services.video_safety_receipts import (
    ASSET_KIND,
    FINAL_VIDEO_KIND,
    append_asset_receipts,
    append_drawn_text_receipt,
    append_final_video_receipt,
    frame_grid_decision,
    frame_rule_version,
)
from sketch2life.application.story_staging import unpack_sections
from sketch2life.application.video_pipeline.ports import AssetVerdict, VideoPipelineCancelled
from sketch2life.domain.drawn_text_check import G4_DRAWN_TEXT_MISMATCH
from sketch2life.domain.safety_receipt import (
    PictureDecision,
    SafetyVerdict,
    picture_decision,
)
from sketch2life.domain.video_manifest import FRAME_GRID_MISSING, ExpectedInputs, ManifestKind
from sketch2life.infrastructure.persistence.safety_receipt_repository import (
    SqlSafetyReceiptRepository,
)
from sketch2life.infrastructure.story_run_lite import tables as story_tables
from sketch2life.infrastructure.story_video.layers.safety_grid import (
    ask,
    grid_png,
)
from sketch2life.infrastructure.story_video.video_frames import extract_frames

PUBLICATION_POLICY: Final = "video_publication_g4_v1"
EVIDENCE_MISSING: Final = "G4_EVIDENCE_MISSING"
EXPECTED_UNAVAILABLE: Final = "G4_APPROVED_STORY_UNAVAILABLE"
CHECK_UNAVAILABLE: Final = "G4_CHECK_UNAVAILABLE"
FRAMES_UNSAFE: Final = "G4_UNSAFE"
FRAMES_UNKNOWN: Final = "G4_UNKNOWN"
FRAMES_NOT_PASSED: Final = "G4_FRAMES_RECEIPT_NOT_PASS"
PROVENANCE_MISSING: Final = "G4_DRAWING_PROVENANCE_MISSING"

_LOG = logging.getLogger(__name__)
Sessions = Callable[[], Session] | sessionmaker[Session]


def _hold_live_run(session: Session, run_id: str) -> None:
    """A cancel or delete takes the run row ``FOR UPDATE`` and purges its receipts: a decision of a
    run that is going away is not written after that purge."""

    runs = story_tables.story_runs
    state = session.scalar(
        select(runs.c.run_state).where(runs.c.run_id == run_id).with_for_update(read=True)
    )
    if state is None or state in PURGE_STATES:
        raise VideoPipelineCancelled()


class VideoAssetReceipts:
    """The G3 recorder of one run; one transaction per grid decision."""

    def __init__(
        self,
        sessions: Sessions,
        run_id: str,
        repository: Callable[[Session], SafetyReceiptRepository] = SqlSafetyReceiptRepository,
        revoked_checkers: Collection[str] = (),
    ) -> None:
        self._sessions = sessions
        self._run_id = run_id
        self._repository = repository
        self._revoked = frozenset(revoked_checkers)

    def record_assets(self, verdicts: Sequence[AssetVerdict]) -> None:
        with self._sessions() as session:
            _hold_live_run(session, self._run_id)
            append_asset_receipts(
                self._repository(session), run_id=self._run_id,
                verdicts=[(item.sha256, item.verdict) for item in verdicts],
            )
            session.commit()

    def asset_history(self, digests: Sequence[str]) -> Mapping[str, PictureDecision]:
        with self._sessions() as session:
            repository = self._repository(session)
            found = {
                digest: [
                    item
                    for item in repository.find_by_subject(
                        run_id=self._run_id, subject_kind=ASSET_KIND, subject_sha256=digest
                    )
                    if item.gate == "G3"
                ]
                for digest in digests
            }
        return {
            digest: picture_decision(VIDEO_ASSET_POLICY.filter_history(rows), self._revoked)
            for digest, rows in found.items() if rows
        }


class DrawingProvenanceMissing(LookupError):
    """The processed drawing has no recorded link to the original it was made from."""


def _provenance_recorded(session: Session, input_row: Any) -> bool:
    lineage = story_tables.asset_lineage
    return (
        session.scalar(
            select(lineage.c.lineage_id)
            .where(
                lineage.c.source_asset_ref == input_row["original_asset_ref"],
                lineage.c.source_sha256 == input_row["original_sha256"],
                lineage.c.derived_asset_ref == input_row["derived_asset_ref"],
                lineage.c.derived_sha256 == input_row["derived_sha256"],
            )
            .limit(1)
        )
        is not None
    )


def expected_inputs(session: Session, record: GenerationRecord) -> ExpectedInputs | None:
    """What this video must account for, from the approved story revision and its input row."""

    revisions = story_tables.story_revisions
    revision = session.execute(
        select(revisions).where(
            revisions.c.story_revision_id == record.story_revision_id,
            revisions.c.run_id == record.run_id,
        )
    ).mappings().one_or_none()
    if (
        revision is None
        or revision["status"] != "CONFIRMED"
        or revision["story_sha256"] != record.script_hash
        or not isinstance(revision["story_content"], dict)
    ):
        return None
    content = revision["story_content"]
    stored = content.get("learning")
    if not stored:
        return None
    scenes = story_tables.story_scenes
    rows = session.execute(
        select(scenes)
        .where(scenes.c.story_revision_id == record.story_revision_id)
        .order_by(scenes.c.scene_index)
    ).mappings().all()
    planned = {entry["scene_index"]: entry for entry in stored["scenes"]}
    learning: dict[str, Any] = {
        "scenes": [
            {**planned[row["scene_index"]], "title": row["title"], "narration": row["narration"]}
            for row in rows
        ],
        **({"facts": list(stored["facts"])} if stored.get("facts") else {}),
    }
    story = {"title": revision["title"] or "", **unpack_sections(content)}
    inputs = story_tables.run_inputs
    input_row = session.execute(
        select(inputs)
        .where(
            inputs.c.run_id == record.run_id,
            inputs.c.context_revision == revision["context_revision"],
            inputs.c.original_sha256 == revision["source_asset_sha256"],
        )
        .order_by(inputs.c.input_revision.desc())
        .limit(1)
    ).mappings().one_or_none()
    if input_row is None:
        return None
    if input_row["derived_sha256"] and not _provenance_recorded(session, input_row):
        raise DrawingProvenanceMissing()
    return ExpectedInputs(
        frame_grids=frame_grid_count(len(rows) + 2),
        # The drawing the G1 gate looked at, which is the one the video is composed from.
        artwork_sha256=str(input_row["derived_sha256"] or input_row["original_sha256"]),
        story_text_sha256=story_text_digest(story, learning),
        g0_input_sha256s=tuple(
            hashlib.sha256(text.encode("utf-8")).hexdigest()
            for text in context_texts(input_row["context_snapshot"] or {})
        ),
    )


class VideoPublicationGate:
    """Answers the completion boundary: no codes means the video may be published."""

    def __init__(
        self,
        sessions: Sessions,
        *,
        frame_check: Callable[[bytes], str],
        revoked_checkers: Collection[str] = (),
        frames: Callable[[bytes, Sequence[int]], list[Any]] = extract_frames,
        repository: Callable[[Session], SafetyReceiptRepository] = SqlSafetyReceiptRepository,
        expected: Callable[[Session, GenerationRecord], ExpectedInputs | None] = expected_inputs,
        drawn_text_check: bool = False,
    ) -> None:
        self._sessions = sessions
        self._frame_check = frame_check
        self._revoked = frozenset(revoked_checkers)
        self._frames = frames
        self._repository = repository
        self._expected = expected
        self._drawn_text_check = drawn_text_check

    def refusals(self, record: GenerationRecord, rendered: VideoRenderResult) -> tuple[str, ...]:
        try:
            codes = self._refusals(record, rendered)
        except DrawingProvenanceMissing:
            codes = (PROVENANCE_MISSING,)
        except Exception as error:  # noqa: BLE001 - what cannot be checked is not published
            _LOG.warning("video_publication_check_failed kind=%s", type(error).__name__)
            codes = (CHECK_UNAVAILABLE,)
        if codes:
            _LOG.warning(
                "video_publication_blocked generation=%s codes=%s",
                record.generation_id, ",".join(codes),
            )
        return codes

    def _refusals(self, record: GenerationRecord, rendered: VideoRenderResult) -> tuple[str, ...]:
        evidence = rendered.evidence
        if not isinstance(evidence, VideoEvidence) or not rendered.content:
            return (EVIDENCE_MISSING,)
        if self._drawn_text_check:
            entries = evidence.manifest.sections.get(ManifestKind.DRAWN_TEXT, ())
            if len(entries) != 1 or entries[0].sha256 != evidence.drawn_text_sha256:
                return (G4_DRAWN_TEXT_MISMATCH,)
            if (evidence.manifest.run_id, evidence.manifest.generation_id) != (
                record.run_id, record.generation_id,
            ):
                return (G4_DRAWN_TEXT_MISMATCH,)
            with self._sessions() as session:
                _hold_live_run(session, record.run_id)
                append_drawn_text_receipt(
                    self._repository(session), run_id=record.run_id, digest=entries[0].sha256,
                )
                session.commit()
        codes = self._manifest_codes(record, rendered.content, evidence)
        if codes:
            return codes
        mp4 = hashlib.sha256(rendered.content).hexdigest()
        grids = frame_grids(evidence.plan)
        if len(grids) != evidence.manifest.frame_grids:
            return (FRAME_GRID_MISSING,)
        pictures = self._frames(rendered.content, [n for grid in grids for n in grid])
        if len(pictures) != sum(len(grid) for grid in grids):
            return (CHECK_UNAVAILABLE,)
        for number, frames in enumerate(grids, start=1):
            start = sum(len(grid) for grid in grids[: number - 1])
            png = grid_png(pictures[start : start + len(frames)])
            binding = frame_rule_version(FRAME_POLICY_VERSION, png)
            known = self._frame_decision(record.run_id, mp4, number, binding)
            if known.verdict is None and known.checks_left:
                self._look(record.run_id, mp4, number, png, known.checks_left)
                known = self._frame_decision(record.run_id, mp4, number, binding)
            if known.verdict == SafetyVerdict.UNSAFE:
                return (FRAMES_UNSAFE,)
            if known.verdict == SafetyVerdict.UNKNOWN:
                return (FRAMES_UNKNOWN,)
            if known.verdict != SafetyVerdict.PASS:
                return (FRAMES_NOT_PASSED,)
        # Revocation and later refusals are read once more after the model call.
        return self._manifest_codes(record, rendered.content, evidence)

    def _manifest_codes(
        self, record: GenerationRecord, mp4: bytes, evidence: VideoEvidence
    ) -> tuple[str, ...]:
        with self._sessions() as session:
            expected = self._expected(session, record)
            if expected is None:
                return (EXPECTED_UNAVAILABLE,)
            codes = []
            if evidence.narration_story_sha256 != expected.story_text_sha256:
                codes.append(NARRATION_TEXT_MISMATCH)
            if evidence.caption_story_sha256 != expected.story_text_sha256:
                codes.append(CAPTION_TEXT_MISMATCH)
            decision = verify_video_manifest(
                evidence.manifest, run_id=record.run_id, generation_id=record.generation_id,
                expected=expected, receipts=self._repository(session), mp4_bytes=mp4,
                revoked_checkers=self._revoked, require_drawn_text=self._drawn_text_check,
            )
        return (*codes, *decision.reasons)

    def _frame_decision(
        self, run_id: str, mp4_sha256: str, grid: int, binding: str
    ) -> PictureDecision:
        """What the run decided about one frame grid; an UNSAFE grid refuses the whole file."""

        with self._sessions() as session:
            found = [
                item
                for item in self._repository(session).find_by_subject(
                    run_id=run_id, subject_kind=FINAL_VIDEO_KIND, subject_sha256=mp4_sha256
                )
                if item.gate == "G4"
            ]
        return frame_grid_decision(
            found, grid=grid, binding=binding, revoked_checkers=self._revoked
        )

    def _look(
        self, run_id: str, mp4_sha256: str, grid: int, png: bytes, times: int
    ) -> None:
        """Ask about one grid of sampled frames and keep every answer before it is read."""

        def keep(verdict: str) -> None:
            with self._sessions() as session:
                _hold_live_run(session, run_id)
                append_final_video_receipt(
                    self._repository(session), run_id=run_id, mp4_sha256=mp4_sha256,
                    verdict=verdict, policy_version=FRAME_POLICY_VERSION, grid_png=png, grid=grid,
                )
                session.commit()

        ask(png, self._frame_check, times, keep)

__all__ = [
    "CHECK_UNAVAILABLE",
    "DrawingProvenanceMissing",
    "PROVENANCE_MISSING",
    "EVIDENCE_MISSING",
    "EXPECTED_UNAVAILABLE",
    "FRAMES_NOT_PASSED",
    "FRAMES_UNKNOWN",
    "FRAMES_UNSAFE",
    "PUBLICATION_POLICY",
    "VideoAssetReceipts",
    "VideoPublicationGate",
    "expected_inputs",
]
