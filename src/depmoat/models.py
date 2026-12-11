"""Core data models for DepMoat."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class Ecosystem(str, Enum):
    """Supported package ecosystems."""

    PYPI = "pypi"
    NPM = "npm"

    @classmethod
    def parse(cls, value: str) -> "Ecosystem":
        normalized = value.strip().lower()
        for member in cls:
            if member.value == normalized:
                return member
        raise ValueError(f"Unsupported ecosystem: {value!r} (expected 'pypi' or 'npm')")


class Verdict(str, Enum):
    """Risk verdict ordered by severity."""

    PASS = "PASS"
    WARN = "WARN"
    BLOCK = "BLOCK"

    @property
    def severity(self) -> int:
        return {Verdict.PASS: 0, Verdict.WARN: 1, Verdict.BLOCK: 2}[self]

    @classmethod
    def max(cls, *verdicts: "Verdict") -> "Verdict":
        if not verdicts:
            return cls.PASS
        return max(verdicts, key=lambda v: v.severity)


@dataclass(frozen=True, slots=True)
class Reason:
    """Explainable verdict reason backed by concrete evidence."""

    code: str
    severity: Verdict
    message: str
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity.value,
            "message": self.message,
            "evidence": self.evidence,
        }


@dataclass(frozen=True, slots=True)
class PackageMetadata:
    """Normalized metadata fetched from a package registry (or cache)."""

    name: str
    ecosystem: Ecosystem
    exists: bool
    created_at: datetime | None = None
    weekly_downloads: int | None = None
    install_scripts: tuple[str, ...] = ()
    latest_version: str | None = None
    from_cache: bool = False
    lookup_error: str | None = None
    degraded_reason: str | None = None

    def age_days(self, now: datetime) -> int | None:
        if self.created_at is None:
            return None
        delta = now - self.created_at
        return max(0, int(delta.total_seconds() // 86400))


@dataclass(frozen=True, slots=True)
class CheckResult:
    """Full evaluation output for a single package."""

    package: str
    normalized_name: str
    ecosystem: Ecosystem
    verdict: Verdict
    reasons: tuple[Reason, ...]
    suggestions: tuple[str, ...] = ()
    metadata: PackageMetadata | None = None
    source: str | None = None

    def to_dict(self, now: datetime | None = None) -> dict[str, Any]:
        meta_dict: dict[str, Any] | None = None
        if self.metadata is not None:
            age = self.metadata.age_days(now) if now is not None else None
            meta_dict = {
                "exists": self.metadata.exists,
                "created_at": (
                    self.metadata.created_at.isoformat()
                    if self.metadata.created_at is not None
                    else None
                ),
                "age_days": age,
                "weekly_downloads": self.metadata.weekly_downloads,
                "install_scripts": list(self.metadata.install_scripts),
                "latest_version": self.metadata.latest_version,
                "from_cache": self.metadata.from_cache,
                "lookup_error": self.metadata.lookup_error,
                "degraded_reason": self.metadata.degraded_reason,
            }
        payload: dict[str, Any] = {
            "package": self.package,
            "normalized_name": self.normalized_name,
            "ecosystem": self.ecosystem.value,
            "verdict": self.verdict.value,
            "reasons": [r.to_dict() for r in self.reasons],
            "suggestions": list(self.suggestions),
            "metadata": meta_dict,
        }
        if self.source is not None:
            payload["source"] = self.source
        return payload
