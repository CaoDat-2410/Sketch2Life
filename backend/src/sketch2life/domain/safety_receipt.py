"""Immutable backend safety decisions, without content or explanations."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum


class SafetyVerdict(StrEnum):
    PASS = "PASS"
    UNSAFE = "UNSAFE"
    UNKNOWN = "UNKNOWN"


def strictest_verdict(verdicts: list[SafetyVerdict]) -> SafetyVerdict:
    if not verdicts:
        raise ValueError("at least one verdict is required")
    return max((SafetyVerdict(v) for v in verdicts), key=_VERDICT_RANK.__getitem__)


_VERDICT_RANK = {SafetyVerdict.PASS: 0, SafetyVerdict.UNKNOWN: 1, SafetyVerdict.UNSAFE: 2}
_CODE = re.compile(r"[A-Z][A-Z0-9_]{0,63}")
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")


@dataclass(frozen=True, slots=True)
class SafetyReceipt:
    receipt_id: str
    run_id: str
    decision_id: str
    gate: str
    subject_kind: str
    subject_sha256: str
    hash_format: str
    checker_version: str
    rule_id: str
    rule_version: str
    verdict: SafetyVerdict
    reason_code: str
    created_at: datetime

    def __post_init__(self) -> None:
        if self.gate not in {"G0", "G1", "G2", "G3"}:
            raise ValueError("invalid safety gate")
        if not isinstance(self.subject_sha256, str) or not re.fullmatch(
            r"[0-9a-f]{64}", self.subject_sha256
        ):
            raise ValueError("subject hash must be lowercase SHA-256 hex")
        if not isinstance(self.reason_code, str) or not _CODE.fullmatch(self.reason_code):
            raise ValueError("reason must be a bounded code")
        if not isinstance(self.subject_kind, str) or not _CODE.fullmatch(self.subject_kind):
            raise ValueError("subject kind must be a bounded code")
        for name in ("receipt_id", "run_id", "decision_id", "hash_format", "checker_version",
                     "rule_id", "rule_version"):
            value = getattr(self, name)
            if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
                raise ValueError(f"invalid {name}")
        if any(len(getattr(self, name)) > 36 for name in ("receipt_id", "run_id", "decision_id")):
            raise ValueError("receipt, run and decision ids must be at most 36 characters")
        object.__setattr__(self, "verdict", SafetyVerdict(self.verdict))
        if not isinstance(self.created_at, datetime) or self.created_at.utcoffset() != timedelta(0):
            raise ValueError("created_at must be timezone-aware UTC")
