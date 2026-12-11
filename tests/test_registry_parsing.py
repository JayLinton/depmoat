"""Unit tests for LiveRegistryClient JSON parsing using mocked HTTP responses."""

import io
import json
import urllib.error
from datetime import timezone

from depmoat.cache import FileCache
from depmoat.evaluator import evaluate_package
from depmoat.models import Ecosystem, Verdict
from depmoat.registry import LiveRegistryClient


class _FakeHTTPResponse:
    def __init__(self, status: int, body: dict) -> None:
        self.status = status
        self._raw = json.dumps(body).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def test_pypi_parsing_handles_empty_releases_and_pypistats(monkeypatch, tmp_path) -> None:
    def fake_urlopen(req, timeout=8.0):
        url = req.full_url
        if "pypi.org/pypi/my-pkg/json" in url:
            return _FakeHTTPResponse(
                200,
                {
                    "info": {"version": "1.2.0"},
                    "releases": {
                        "0.1.0": [],
                        "1.0.0": [{"upload_time_iso_8601": "2024-03-01T10:00:00Z"}],
                        "0.9.0": [{"upload_time_iso_8601": "2023-12-01T00:00:00Z"}],
                    },
                    "urls": [{"upload_time_iso_8601": "2025-01-01T00:00:00Z"}],
                },
            )
        if "pypistats.org/api/packages/my-pkg/recent" in url:
            return _FakeHTTPResponse(200, {"data": {"last_week": 4200}})
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    client = LiveRegistryClient(cache=FileCache(cache_dir=tmp_path), use_cache=True)
    meta = client.fetch_metadata("my_pkg", Ecosystem.PYPI)
    assert meta.exists is True
    assert meta.latest_version == "1.2.0"
    assert meta.weekly_downloads == 4200
    assert meta.created_at is not None
    assert meta.created_at.year == 2023
    assert meta.created_at.tzinfo == timezone.utc


def test_npm_lightweight_latest_and_deps_dev_parsing(monkeypatch, tmp_path) -> None:
    requested_urls: list[str] = []

    def fake_urlopen(req, timeout=8.0):
        url = req.full_url
        requested_urls.append(url)
        if url == "https://registry.npmjs.org/weird-pkg/latest":
            return _FakeHTTPResponse(
                200,
                {
                    "name": "weird-pkg",
                    "version": "2.0.0",
                    "scripts": {
                        "test": "jest",
                        "preinstall": "node setup.js",
                        "postinstall": "node post.js",
                    },
                },
            )
        if url == "https://api.deps.dev/v3/systems/npm/packages/weird-pkg":
            return _FakeHTTPResponse(
                200,
                {
                    "versions": [
                        {"publishedAt": "2025-02-01T08:30:00Z"},
                        {"publishedAt": "2024-01-15T12:00:00Z"},
                    ]
                },
            )
        if url == "https://api.npmjs.org/downloads/point/last-week/weird-pkg":
            return _FakeHTTPResponse(200, {"downloads": 180})
        raise AssertionError(f"Unexpected URL (should not fetch full packument): {url}")

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    client = LiveRegistryClient(cache=FileCache(cache_dir=tmp_path), use_cache=False)
    meta = client.fetch_metadata("weird-pkg", Ecosystem.NPM)
    assert meta.exists is True
    assert meta.latest_version == "2.0.0"
    assert meta.weekly_downloads == 180
    assert meta.install_scripts == ("preinstall", "postinstall")
    assert meta.created_at is not None
    assert meta.created_at.year == 2024
    assert "https://registry.npmjs.org/weird-pkg" not in requested_urls


def test_404_marks_package_nonexistent(monkeypatch, tmp_path) -> None:
    def fake_urlopen(req, timeout=8.0):
        raise urllib.error.HTTPError(
            req.full_url, 404, "Not Found", hdrs=None, fp=io.BytesIO(b"")
        )

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    client = LiveRegistryClient(cache=FileCache(cache_dir=tmp_path), use_cache=False)
    meta = client.fetch_metadata("ghost-pkg-404", Ecosystem.NPM)
    assert meta.exists is False
    assert meta.lookup_error is None


def test_timeout_produces_network_degraded_warn_not_block(monkeypatch, tmp_path) -> None:
    def fake_urlopen(req, timeout=8.0):
        raise TimeoutError("timed out")

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    client = LiveRegistryClient(cache=FileCache(cache_dir=tmp_path), use_cache=False)
    res = evaluate_package("some-unlisted-npm-pkg", Ecosystem.NPM, client)
    assert res.verdict == Verdict.WARN
    assert res.reasons[0].code == "NETWORK_DEGRADED_TIMEOUT"
    assert res.reasons[0].evidence.get("network_degraded") is True


def test_deps_dev_timeout_marks_network_degraded_metadata(monkeypatch, tmp_path) -> None:
    def fake_urlopen(req, timeout=8.0):
        url = req.full_url
        if url.endswith("/latest"):
            return _FakeHTTPResponse(200, {"version": "1.0.0", "scripts": {}})
        if "api.deps.dev" in url:
            raise TimeoutError("timed out")
        if "api.npmjs.org" in url:
            return _FakeHTTPResponse(200, {"downloads": 5000})
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    client = LiveRegistryClient(cache=FileCache(cache_dir=tmp_path), use_cache=False)
    res = evaluate_package("some-unlisted-npm-pkg", Ecosystem.NPM, client)
    assert res.verdict == Verdict.WARN
    assert res.reasons[0].code == "NETWORK_DEGRADED_METADATA"
    assert res.reasons[0].evidence.get("network_degraded") is True
