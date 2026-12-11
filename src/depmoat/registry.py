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


def _http_get_json(url: str, *, timeout: float) -> tuple[int, Any]:
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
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
                lookup_error=f"network_error: {exc}",
            )

        if self.use_cache and meta.lookup_error is None:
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
        encoded = urllib.parse.quote(normalized_name, safe="@/")
        url = f"https://registry.npmjs.org/{encoded}"
        status, data = _http_get_json(url, timeout=self.timeout)
        if status == 404:
            return PackageMetadata(
                name=normalized_name,
                ecosystem=Ecosystem.NPM,
                exists=False,
            )
        if status != 200 or not isinstance(data, dict):
            return PackageMetadata(
                name=normalized_name,
                ecosystem=Ecosystem.NPM,
                exists=True,
                lookup_error=f"http_status_{status}",
            )

        dist_tags = data.get("dist-tags") if isinstance(data.get("dist-tags"), dict) else {}
        latest_version = dist_tags.get("latest") if isinstance(dist_tags.get("latest"), str) else None
        versions = data.get("versions") if isinstance(data.get("versions"), dict) else {}
        time_map = data.get("time") if isinstance(data.get("time"), dict) else {}

        # Unpublished npm packages retain a 'time.unpublished' entry and have no versions/dist-tags.
        if "unpublished" in time_map and not latest_version and not versions:
            return PackageMetadata(
                name=normalized_name,
                ecosystem=Ecosystem.NPM,
                exists=False,
            )

        created_at = parse_iso_datetime(time_map.get("created"))
        if created_at is None:
            # Fallback to earliest version timestamp if 'created' is absent.
            candidates = [
                parse_iso_datetime(v)
                for k, v in time_map.items()
                if k not in ("modified", "unpublished") and isinstance(v, str)
            ]
            valid_dates = [dt for dt in candidates if dt is not None]
            created_at = min(valid_dates) if valid_dates else None

        scripts_found: list[str] = []
        target_version = latest_version
        if not target_version and versions:
            target_version = next(reversed(versions))
        if target_version and isinstance(versions.get(target_version), dict):
            scripts_dict = versions[target_version].get("scripts")
            if isinstance(scripts_dict, dict):
                scripts_found = [key for key in INSTALL_SCRIPT_KEYS if key in scripts_dict]

        weekly_downloads = self._fetch_npm_weekly_downloads(encoded)

        return PackageMetadata(
            name=normalized_name,
            ecosystem=Ecosystem.NPM,
            exists=True,
            created_at=created_at,
            weekly_downloads=weekly_downloads,
            install_scripts=tuple(scripts_found),
            latest_version=target_version,
        )

    def _fetch_npm_weekly_downloads(self, encoded_name: str) -> int | None:
        url = f"https://api.npmjs.org/downloads/point/last-week/{encoded_name}"
        try:
            status, data = _http_get_json(url, timeout=self.timeout)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
            return None
        if status != 200 or not isinstance(data, dict):
            return None
        downloads = data.get("downloads")
        return int(downloads) if isinstance(downloads, int) else None
