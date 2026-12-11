"""Local allowlist loading for bypassing false positives on trusted new/internal packages."""

from __future__ import annotations

import json
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from depmoat.models import Ecosystem
from depmoat.popular import normalize_package_name

DEFAULT_ALLOWLIST_FILES: tuple[str, ...] = (
    ".depmoat.json",
    ".depmoat.toml",
    "pyproject.toml",
)


@dataclass(frozen=True, slots=True)
class Allowlist:
    """Normalized per-ecosystem allowlist entries."""

    pypi: frozenset[str] = field(default_factory=frozenset)
    npm: frozenset[str] = field(default_factory=frozenset)
    source: str | None = None

    def contains(self, name: str, ecosystem: Ecosystem) -> bool:
        normalized = normalize_package_name(name, ecosystem)
        entries = self.pypi if ecosystem == Ecosystem.PYPI else self.npm
        return normalized in entries


def _normalize_entries(raw: object, ecosystem: Ecosystem) -> frozenset[str]:
    if not isinstance(raw, list):
        return frozenset()
    return frozenset(
        normalize_package_name(str(item), ecosystem)
        for item in raw
        if isinstance(item, str) and item.strip()
    )


def _parse_allowlist_dict(data: dict, source: str) -> Allowlist:
    # Support both {"pypi": [...], "npm": [...]} and {"allowlist": {"pypi": [...], "npm": [...]}}
    section = data.get("allowlist", data)
    if not isinstance(section, dict):
        return Allowlist(source=source)
    pypi_entries = _normalize_entries(section.get("pypi", []), Ecosystem.PYPI)
    npm_entries = _normalize_entries(section.get("npm", []), Ecosystem.NPM)
    return Allowlist(pypi=pypi_entries, npm=npm_entries, source=source)


def load_allowlist(
    path: Path | None = None,
    *,
    cwd: Path | None = None,
) -> Allowlist:
    """Load allowlist from an explicit path or auto-discovered config in ``cwd``."""
    if path is not None:
        if not path.exists():
            raise FileNotFoundError(f"Allowlist file not found: {path}")
        return _load_from_file(path)

    search_root = cwd or Path.cwd()
    for filename in DEFAULT_ALLOWLIST_FILES:
        candidate = search_root / filename
        if candidate.is_file():
            loaded = _load_from_file(candidate)
            if loaded.pypi or loaded.npm:
                return loaded
    return Allowlist()


def _load_from_file(file_path: Path) -> Allowlist:
    suffix = file_path.suffix.lower()
    raw_text = file_path.read_text(encoding="utf-8")
    if suffix == ".json":
        data = json.loads(raw_text)
        if isinstance(data, dict):
            return _parse_allowlist_dict(data, str(file_path))
        return Allowlist(source=str(file_path))

    if suffix == ".toml":
        data = tomllib.loads(raw_text)
        if file_path.name == "pyproject.toml":
            tool_cfg = data.get("tool", {}).get("depmoat", {})
            if isinstance(tool_cfg, dict):
                return _parse_allowlist_dict(tool_cfg, f"{file_path} [tool.depmoat]")
            return Allowlist()
        if isinstance(data, dict):
            return _parse_allowlist_dict(data, str(file_path))

    raise ValueError(f"Unsupported allowlist format: {file_path}")
