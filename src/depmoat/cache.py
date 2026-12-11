"""Local file cache with 24-hour TTL for registry metadata."""

from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from depmoat.models import Ecosystem, PackageMetadata

DEFAULT_CACHE_TTL_SECONDS = 24 * 60 * 60  # 24 hours


def default_cache_dir() -> Path:
    """Resolve platform-appropriate user cache directory without third-party packages."""
    env_dir = os.environ.get("DEPMOAT_CACHE_DIR")
    if env_dir:
        return Path(env_dir)
    if os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            return Path(local_app_data) / "depmoat" / "cache"
    xdg = os.environ.get("XDG_CACHE_HOME")
    if xdg:
        return Path(xdg) / "depmoat"
    return Path.home() / ".cache" / "depmoat"


class FileCache:
    """JSON file cache for PackageMetadata with configurable TTL."""

    def __init__(
        self,
        cache_dir: Path | None = None,
        ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
    ) -> None:
        self.cache_dir = cache_dir or default_cache_dir()
        self.ttl_seconds = ttl_seconds

    def _entry_path(self, ecosystem: Ecosystem, normalized_name: str) -> Path:
        digest = hashlib.sha256(f"{ecosystem.value}:{normalized_name}".encode("utf-8")).hexdigest()[:24]
        return self.cache_dir / ecosystem.value / f"{digest}.json"

    def get(
        self,
        ecosystem: Ecosystem,
        normalized_name: str,
        *,
        now_ts: float | None = None,
    ) -> PackageMetadata | None:
        path = self._entry_path(ecosystem, normalized_name)
        if not path.is_file():
            return None

        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

        if not isinstance(payload, dict):
            return None

        cached_at = payload.get("cached_at")
        if not isinstance(cached_at, (int, float)):
            return None

        current_ts = time.time() if now_ts is None else now_ts
        if current_ts - float(cached_at) > self.ttl_seconds:
            return None

        meta_raw = payload.get("metadata")
        if not isinstance(meta_raw, dict):
            return None

        return _deserialize_metadata(meta_raw)

    def set(
        self,
        metadata: PackageMetadata,
        *,
        now_ts: float | None = None,
    ) -> None:
        if metadata.lookup_error is not None or metadata.degraded_reason is not None:
            return
        path = self._entry_path(metadata.ecosystem, metadata.name)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "cached_at": time.time() if now_ts is None else now_ts,
                "metadata": _serialize_metadata(metadata),
            }
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        except OSError:
            # Caching is best-effort; never crash checks on read-only filesystems.
            return


def _serialize_metadata(meta: PackageMetadata) -> dict[str, Any]:
    return {
        "name": meta.name,
        "ecosystem": meta.ecosystem.value,
        "exists": meta.exists,
        "created_at": meta.created_at.isoformat() if meta.created_at is not None else None,
        "weekly_downloads": meta.weekly_downloads,
        "install_scripts": list(meta.install_scripts),
        "latest_version": meta.latest_version,
    }


def _deserialize_metadata(raw: dict[str, Any]) -> PackageMetadata | None:
    try:
        eco = Ecosystem.parse(str(raw["ecosystem"]))
        created_raw = raw.get("created_at")
        created_at = datetime.fromisoformat(created_raw) if created_raw else None
        scripts_raw = raw.get("install_scripts", [])
        scripts = tuple(str(s) for s in scripts_raw) if isinstance(scripts_raw, list) else ()
        downloads = raw.get("weekly_downloads")
        return PackageMetadata(
            name=str(raw["name"]),
            ecosystem=eco,
            exists=bool(raw["exists"]),
            created_at=created_at,
            weekly_downloads=int(downloads) if isinstance(downloads, int) else None,
            install_scripts=scripts,
            latest_version=str(raw["latest_version"]) if raw.get("latest_version") else None,
            from_cache=True,
            lookup_error=None,
        )
    except (KeyError, TypeError, ValueError):
        return None
