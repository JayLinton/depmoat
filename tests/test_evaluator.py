"""Tests for DepMoat core evaluator, allowlist, and local cache."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from depmoat.allowlist import Allowlist, load_allowlist
from depmoat.cache import FileCache
from depmoat.evaluator import (
    LOW_DOWNLOADS_THRESHOLD,
    NPM_HIGH_DOWNLOADS_OVERRIDE,
    evaluate_package,
)
from depmoat.models import Ecosystem, PackageMetadata, Verdict
from depmoat.registry import LiveRegistryClient
from tests.conftest import FakeRegistryClient

NOW = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)


def test_popular_package_passes_without_registry_call() -> None:
    reg = FakeRegistryClient()
    res = evaluate_package("requests", Ecosystem.PYPI, reg, now=NOW)
    assert res.verdict == Verdict.PASS
    assert res.reasons[0].code == "POPULAR_PACKAGE"
    assert reg.calls == []


def test_nonexistent_package_blocked_with_suggestions() -> None:
    reg = FakeRegistryClient()
    res = evaluate_package("reqeusts", Ecosystem.PYPI, reg, now=NOW)
    assert res.verdict == Verdict.BLOCK
    codes = {r.code for r in res.reasons}
    assert "NOT_FOUND_IN_REGISTRY" in codes
    assert "TYPOSQUAT_DIST_2" in codes
    assert "requests" in res.suggestions


def test_typosquat_dist1_blocked_even_if_registered() -> None:
    reg = FakeRegistryClient()
    reg.add(
        PackageMetadata(
            name="expresss",
            ecosystem=Ecosystem.NPM,
            exists=True,
            created_at=NOW - timedelta(days=400),
            weekly_downloads=50,
        )
    )
    res = evaluate_package("expresss", Ecosystem.NPM, reg, now=NOW)
    assert res.verdict == Verdict.BLOCK
    assert res.reasons[0].code == "TYPOSQUAT_DIST_1"
    assert res.reasons[0].evidence["edit_distance"] == 1
    assert "express" in res.suggestions


def test_typosquat_dist2_warns_when_package_exists() -> None:
    reg = FakeRegistryClient()
    reg.add(
        PackageMetadata(
            name="reqeusts",
            ecosystem=Ecosystem.PYPI,
            exists=True,
            created_at=NOW - timedelta(days=200),
            weekly_downloads=200,
        )
    )
    res = evaluate_package("reqeusts", Ecosystem.PYPI, reg, now=NOW)
    assert res.verdict == Verdict.WARN
    assert res.reasons[0].code == "TYPOSQUAT_DIST_2"
    assert res.reasons[0].evidence["edit_distance"] == 2


def test_new_package_under_7_days_blocked() -> None:
    reg = FakeRegistryClient()
    reg.add(
        PackageMetadata(
            name="brand-new-helper",
            ecosystem=Ecosystem.PYPI,
            exists=True,
            created_at=NOW - timedelta(days=2),
            weekly_downloads=10,
        )
    )
    res = evaluate_package("brand-new-helper", Ecosystem.PYPI, reg, now=NOW)
    assert res.verdict == Verdict.BLOCK
    assert res.reasons[0].code == "NEW_PACKAGE_UNDER_7D"
    assert res.reasons[0].evidence["age_days"] == 2


def test_new_npm_package_high_downloads_downgraded_to_warn() -> None:
    reg = FakeRegistryClient()
    reg.add(
        PackageMetadata(
            name="viral-new-pkg",
            ecosystem=Ecosystem.NPM,
            exists=True,
            created_at=NOW - timedelta(days=3),
            weekly_downloads=NPM_HIGH_DOWNLOADS_OVERRIDE + 500,
        )
    )
    res = evaluate_package("viral-new-pkg", Ecosystem.NPM, reg, now=NOW)
    assert res.verdict == Verdict.WARN
    assert res.reasons[0].code == "NEW_PACKAGE_HIGH_DOWNLOADS"


def test_new_package_under_30_days_low_or_unknown_downloads_warns() -> None:
    reg = FakeRegistryClient()
    reg.add(
        PackageMetadata(
            name="young-low-pkg",
            ecosystem=Ecosystem.PYPI,
            exists=True,
            created_at=NOW - timedelta(days=15),
            weekly_downloads=LOW_DOWNLOADS_THRESHOLD - 10,
        )
    )
    res = evaluate_package("young-low-pkg", Ecosystem.PYPI, reg, now=NOW)
    assert res.verdict == Verdict.WARN
    assert res.reasons[0].code == "NEW_PACKAGE_LOW_DOWNLOADS"

    reg.add(
        PackageMetadata(
            name="young-unknown-dl",
            ecosystem=Ecosystem.PYPI,
            exists=True,
            created_at=NOW - timedelta(days=12),
            weekly_downloads=None,
        )
    )
    res2 = evaluate_package("young-unknown-dl", Ecosystem.PYPI, reg, now=NOW)
    assert res2.verdict == Verdict.WARN
    assert res2.reasons[0].code == "NEW_PACKAGE_LOW_DOWNLOADS"


def test_npm_install_scripts_warn_with_script_names() -> None:
    reg = FakeRegistryClient()
    reg.add(
        PackageMetadata(
            name="custom-native-addon",
            ecosystem=Ecosystem.NPM,
            exists=True,
            created_at=NOW - timedelta(days=365),
            weekly_downloads=50000,
            install_scripts=("preinstall", "postinstall"),
            latest_version="1.2.3",
        )
    )
    res = evaluate_package("custom-native-addon", Ecosystem.NPM, reg, now=NOW)
    assert res.verdict == Verdict.WARN
    assert res.reasons[0].code == "NPM_INSTALL_SCRIPTS"
    assert res.reasons[0].evidence["install_scripts"] == ["preinstall", "postinstall"]


def test_established_clean_package_passes() -> None:
    reg = FakeRegistryClient()
    reg.add(
        PackageMetadata(
            name="solid-old-lib",
            ecosystem=Ecosystem.NPM,
            exists=True,
            created_at=NOW - timedelta(days=600),
            weekly_downloads=25000,
            install_scripts=(),
            latest_version="2.0.0",
        )
    )
    res = evaluate_package("solid-old-lib", Ecosystem.NPM, reg, now=NOW)
    assert res.verdict == Verdict.PASS
    assert res.reasons[0].code == "VERIFIED_PACKAGE"
    assert res.reasons[0].evidence["age_days"] == 600


def test_allowlist_bypasses_checks(tmp_path: Path) -> None:
    cfg = tmp_path / ".depmoat.json"
    cfg.write_text('{"pypi": ["internal-new-sdk"], "npm": ["@acme/ui"]}', encoding="utf-8")
    allowlist = load_allowlist(cwd=tmp_path)
    reg = FakeRegistryClient()
    res = evaluate_package("internal_new_sdk", Ecosystem.PYPI, reg, allowlist=allowlist, now=NOW)
    assert res.verdict == Verdict.PASS
    assert res.reasons[0].code == "ALLOWLISTED"
    assert reg.calls == []


def test_file_cache_ttl_and_offline_mode(tmp_path: Path) -> None:
    cache = FileCache(cache_dir=tmp_path, ttl_seconds=86400)
    meta = PackageMetadata(
        name="cached-lib",
        ecosystem=Ecosystem.PYPI,
        exists=True,
        created_at=NOW - timedelta(days=120),
        weekly_downloads=5000,
        latest_version="0.5.0",
    )
    cache.set(meta, now_ts=1000.0)

    hit = cache.get(Ecosystem.PYPI, "cached-lib", now_ts=1000.0 + 3600)
    assert hit is not None
    assert hit.from_cache is True
    assert hit.latest_version == "0.5.0"

    expired = cache.get(Ecosystem.PYPI, "cached-lib", now_ts=1000.0 + 90000)
    assert expired is None

    # Offline client serves cached item without network, and warns on uncached item
    offline_client = LiveRegistryClient(cache=cache, use_cache=True, offline=True)
    # Refresh cache at current time for offline lookup
    cache.set(meta)
    cached_res = evaluate_package("cached-lib", Ecosystem.PYPI, offline_client, now=NOW)
    assert cached_res.verdict == Verdict.PASS

    uncached_res = evaluate_package("unknown-offline-pkg", Ecosystem.PYPI, offline_client, now=NOW)
    assert uncached_res.verdict == Verdict.WARN
    assert uncached_res.reasons[0].code == "OFFLINE_UNVERIFIED"
