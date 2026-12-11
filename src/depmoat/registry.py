"""Registry clients for querying PyPI and npm metadata using Python stdlib only."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Protocol

from depmoat import __version__
from depmoat.cache import FileCache
from depmoat.models import Ecosystem, PackageMetadata
from depmoat.popular import normalize_package_name

INSTALL_SCRIPT_KEYS: tuple[str, ...] = ("preinstall", "install", "postinstall")
DEFAULT_TIMEOUT_SECONDS = 8.0
PYPISTATS_TIMEOUT_SECONDS = 4.0


class RegistryClient(Protocol):
    """Injectable registry interface for live lookups and deterministic tests."""

    def fetch_metadata(self, package: str, ecosystem: Ecosystem) -> PackageMetadata: ...


def parse_iso_datetime(value: str | None) -> datetime | None:
    """Parse an ISO-8601 timestamp string into a UTC-aware datetime."""
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _http_get_json(
    url: str,
    *,
    timeout: float,
    accept: str = "application/json",
) -> tuple[int, Any]:
    req = urllib.request.Request(
        url,
        headers={
            "Accept": accept,
            "User-Agent": f"depmoat/{__version__}",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw)
    except urllib.error.HTTPError as exc:
        return exc.code, None


def _is_timeout_error(exc: BaseException) -> bool:
    if isinstance(exc, TimeoutError):
        return True
    if isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, TimeoutError):
        return True
    return "timed out" in str(exc).lower()


def _format_network_error(exc: Exception) -> str:
    prefix = "network_timeout" if _is_timeout_error(exc) else "network_error"
    return f"{prefix}: {exc}"


class LiveRegistryClient:
    """HTTP client for PyPI JSON API and npm Registry + Downloads API with local caching."""

    def __init__(
        self,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        cache: FileCache | None = None,
        use_cache: bool = True,
        offline: bool = False,
        fetch_pypi_downloads: bool = True,
    ) -> None:
        self.timeout = timeout
        self.cache = cache if cache is not None else FileCache()
        self.use_cache = use_cache
        self.offline = offline
        self.fetch_pypi_downloads = fetch_pypi_downloads

    def fetch_metadata(self, package: str, ecosystem: Ecosystem) -> PackageMetadata:
        normalized = normalize_package_name(package, ecosystem)

        if self.use_cache:
            cached = self.cache.get(ecosystem, normalized)
            if cached is not None:
                return cached

        if self.offline:
            return PackageMetadata(
                name=normalized,
                ecosystem=ecosystem,
                exists=True,
                lookup_error="offline_cache_miss",
            )

        try:
            if ecosystem == Ecosystem.PYPI:
                meta = self._fetch_pypi(normalized)
            else:
                meta = self._fetch_npm(normalized)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
            return PackageMetadata(
                name=normalized,
                ecosystem=ecosystem,
                exists=True,
                lookup_error=_format_network_error(exc),
            )

        if self.use_cache and meta.lookup_error is None and meta.degraded_reason is None:
            self.cache.set(meta)
        return meta

    def _fetch_pypi(self, normalized_name: str) -> PackageMetadata:
        encoded = urllib.parse.quote(normalized_name, safe="")
        url = f"https://pypi.org/pypi/{encoded}/json"
        status, data = _http_get_json(url, timeout=self.timeout)
        if status == 404:
            return PackageMetadata(
                name=normalized_name,
                ecosystem=Ecosystem.PYPI,
                exists=False,
            )
        if status != 200 or not isinstance(data, dict):
            return PackageMetadata(
                name=normalized_name,
                ecosystem=Ecosystem.PYPI,
                exists=True,
                lookup_error=f"http_status_{status}",
            )

        info = data.get("info") if isinstance(data.get("info"), dict) else {}
        latest_version = info.get("version") if isinstance(info.get("version"), str) else None

        timestamps: list[datetime] = []
        releases = data.get("releases")
        if isinstance(releases, dict):
            for files in releases.values():
                if not isinstance(files, list):
                    continue
                for item in files:
                    if not isinstance(item, dict):
                        continue
                    dt = parse_iso_datetime(
                        item.get("upload_time_iso_8601") or item.get("upload_time")
                    )
                    if dt is not None:
                        timestamps.append(dt)

        urls = data.get("urls")
        if isinstance(urls, list):
            for item in urls:
                if not isinstance(item, dict):
                    continue
                dt = parse_iso_datetime(
                    item.get("upload_time_iso_8601") or item.get("upload_time")
                )
                if dt is not None:
                    timestamps.append(dt)

        created_at = min(timestamps) if timestamps else None
        weekly_downloads = self._fetch_pypistats_weekly(normalized_name) if self.fetch_pypi_downloads else None

        return PackageMetadata(
            name=normalized_name,
            ecosystem=Ecosystem.PYPI,
            exists=True,
            created_at=created_at,
            weekly_downloads=weekly_downloads,
            install_scripts=(),
            latest_version=latest_version,
        )

    def _fetch_pypistats_weekly(self, normalized_name: str) -> int | None:
        encoded = urllib.parse.quote(normalized_name, safe="")
        url = f"https://pypistats.org/api/packages/{encoded}/recent"
        try:
            status, data = _http_get_json(url, timeout=min(self.timeout, PYPISTATS_TIMEOUT_SECONDS))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
            return None
        if status != 200 or not isinstance(data, dict):
            return None
        inner = data.get("data")
        if isinstance(inner, dict) and isinstance(inner.get("last_week"), int):
            return int(inner["last_week"])
        return None

    def _fetch_npm(self, normalized_name: str) -> PackageMetadata:
        # Step 1: Lightweight `/latest` endpoint (~2-5 KB) for existence + install scripts,
        # avoiding multi-megabyte full npm packuments.
        encoded = urllib.parse.quote(normalized_name, safe="@/")
        latest_url = f"https://registry.npmjs.org/{encoded}/latest"
        status, data = _http_get_json(latest_url, timeout=self.timeout)

        scripts_found: list[str] = []
        target_version: str | None = None
        fallback_created_at: datetime | None = None

        if status == 200 and isinstance(data, dict):
            target_version = data.get("version") if isinstance(data.get("version"), str) else None
            scripts_dict = data.get("scripts")
            if isinstance(scripts_dict, dict):
                scripts_found = [key for key in INSTALL_SCRIPT_KEYS if key in scripts_dict]
        elif status == 404:
            # Confirm via abbreviated packument in case package exists without a `latest` dist-tag.
            abbrev_url = f"https://registry.npmjs.org/{encoded}"
            abbrev_status, abbrev_data = _http_get_json(
                abbrev_url,
                timeout=self.timeout,
                accept="application/vnd.npm.install-v1+json",
            )
            if abbrev_status == 404:
                return PackageMetadata(
                    name=normalized_name,
                    ecosystem=Ecosystem.NPM,
                    exists=False,
                )
            if abbrev_status != 200 or not isinstance(abbrev_data, dict):
                return PackageMetadata(
                    name=normalized_name,
                    ecosystem=Ecosystem.NPM,
                    exists=True,
                    lookup_error=f"http_status_{abbrev_status}",
                )
            dist_tags = abbrev_data.get("dist-tags") if isinstance(abbrev_data.get("dist-tags"), dict) else {}
            versions = abbrev_data.get("versions") if isinstance(abbrev_data.get("versions"), dict) else {}
            if not dist_tags and not versions:
                return PackageMetadata(
                    name=normalized_name,
                    ecosystem=Ecosystem.NPM,
                    exists=False,
                )
            target_version = (
                dist_tags.get("latest")
                if isinstance(dist_tags.get("latest"), str)
                else (next(reversed(versions)) if versions else None)
            )
            if target_version and isinstance(versions.get(target_version), dict):
                scripts_dict = versions[target_version].get("scripts")
                if isinstance(scripts_dict, dict):
                    scripts_found = [key for key in INSTALL_SCRIPT_KEYS if key in scripts_dict]
        else:
            return PackageMetadata(
                name=normalized_name,
                ecosystem=Ecosystem.NPM,
                exists=True,
                lookup_error=f"http_status_{status}",
            )

        # Step 2: Fetch version publication timestamps from deps.dev lightweight package API.
        created_at, deps_dev_status, deps_dev_err = self._fetch_deps_dev_npm_created_at(normalized_name)
        degraded_notes: list[str] = []
        if deps_dev_err is not None:
            degraded_notes.append(f"deps.dev {deps_dev_err}")
        elif deps_dev_status == 404 and created_at is None:
            # Brand-new packages (< 24h) may not yet be indexed on deps.dev; their full
            # npm packument has only 1-2 versions (~2 KB), so safe to fall back here.
            created_at = self._fetch_npm_packument_created_at(encoded)
        elif fallback_created_at is not None and created_at is None:
            created_at = fallback_created_at

        # Step 3: Fetch weekly downloads from npm downloads API.
        weekly_downloads, dl_err = self._fetch_npm_weekly_downloads(encoded)
        if dl_err is not None:
            degraded_notes.append(f"npm downloads {dl_err}")

        return PackageMetadata(
            name=normalized_name,
            ecosystem=Ecosystem.NPM,
            exists=True,
            created_at=created_at,
            weekly_downloads=weekly_downloads,
            install_scripts=tuple(scripts_found),
            latest_version=target_version,
            degraded_reason="; ".join(degraded_notes) if degraded_notes else None,
        )

    def _fetch_deps_dev_npm_created_at(
        self, normalized_name: str
    ) -> tuple[datetime | None, int | None, str | None]:
        encoded_pkg = urllib.parse.quote(normalized_name, safe="")
        url = f"https://api.deps.dev/v3/systems/npm/packages/{encoded_pkg}"
        try:
            status, data = _http_get_json(url, timeout=self.timeout)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
            return None, None, _format_network_error(exc)

        if status == 404:
            return None, 404, None
        if status != 200 or not isinstance(data, dict):
            return None, status, f"http_status_{status}"

        versions = data.get("versions")
        if not isinstance(versions, list):
            return None, status, None

        dates: list[datetime] = []
        for entry in versions:
            if not isinstance(entry, dict):
                continue
            dt = parse_iso_datetime(entry.get("publishedAt"))
            if dt is not None:
                dates.append(dt)
        return (min(dates) if dates else None), status, None

    def _fetch_npm_packument_created_at(self, encoded_name: str) -> datetime | None:
        url = f"https://registry.npmjs.org/{encoded_name}"
        try:
            status, data = _http_get_json(url, timeout=self.timeout)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
            return None
        if status != 200 or not isinstance(data, dict):
            return None
        time_map = data.get("time") if isinstance(data.get("time"), dict) else {}
        created_at = parse_iso_datetime(time_map.get("created"))
        if created_at is not None:
            return created_at
        candidates = [
            parse_iso_datetime(v)
            for k, v in time_map.items()
            if k not in ("modified", "unpublished") and isinstance(v, str)
        ]
        valid = [dt for dt in candidates if dt is not None]
        return min(valid) if valid else None

    def _fetch_npm_weekly_downloads(self, encoded_name: str) -> tuple[int | None, str | None]:
        url = f"https://api.npmjs.org/downloads/point/last-week/{encoded_name}"
        try:
            status, data = _http_get_json(url, timeout=self.timeout)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
            return None, _format_network_error(exc)
        if status == 404:
            return None, None
        if status != 200 or not isinstance(data, dict):
            return None, f"http_status_{status}"
        downloads = data.get("downloads")
        return (int(downloads) if isinstance(downloads, int) else None), None
