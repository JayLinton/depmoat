"""Core evaluation engine implementing DepMoat's deterministic verdict rules."""

from __future__ import annotations

from datetime import datetime, timezone

from depmoat.allowlist import Allowlist
from depmoat.models import CheckResult, Ecosystem, PackageMetadata, Reason, Verdict
from depmoat.popular import is_popular, normalize_package_name
from depmoat.registry import RegistryClient
from depmoat.similarity import find_typosquat_matches, suggest_closest_popular

# Packages younger than 7 days are blocked by default as prime slopsquatting targets.
NEW_PACKAGE_BLOCK_DAYS = 7

# Packages younger than 30 days with low/unknown downloads trigger a warning.
NEW_PACKAGE_WARN_DAYS = 30

# If a brand-new (< 7 days) npm package already has at least 10,000 weekly downloads,
# downgrade BLOCK -> WARN so legitimate viral/high-adoption launches aren't hard-blocked.
NPM_HIGH_DOWNLOADS_OVERRIDE = 10_000

# Weekly download count below this threshold is considered "low downloads" for < 30 day packages.
LOW_DOWNLOADS_THRESHOLD = 1_000


def evaluate_package(
    package: str,
    ecosystem: Ecosystem,
    registry: RegistryClient,
    *,
    allowlist: Allowlist | None = None,
    now: datetime | None = None,
    source: str | None = None,
) -> CheckResult:
    """Evaluate a package name against DepMoat's security rules."""
    current_time = now or datetime.now(timezone.utc)
    normalized = normalize_package_name(package, ecosystem)

    if allowlist is not None and allowlist.contains(normalized, ecosystem):
        return CheckResult(
            package=package,
            normalized_name=normalized,
            ecosystem=ecosystem,
            verdict=Verdict.PASS,
            reasons=(
                Reason(
                    code="ALLOWLISTED",
                    severity=Verdict.PASS,
                    message=f"Allowed by local allowlist ({allowlist.source or 'configured'}).",
                    evidence={"allowlist_source": allowlist.source},
                ),
            ),
            source=source,
        )

    if is_popular(normalized, ecosystem):
        return CheckResult(
            package=package,
            normalized_name=normalized,
            ecosystem=ecosystem,
            verdict=Verdict.PASS,
            reasons=(
                Reason(
                    code="POPULAR_PACKAGE",
                    severity=Verdict.PASS,
                    message=f"Matched built-in popular {ecosystem.value} package list (offline verified).",
                    evidence={"ecosystem": ecosystem.value, "normalized_name": normalized},
                ),
            ),
            source=source,
        )

    reasons: list[Reason] = []
    suggestions: list[str] = []

    typo_matches = find_typosquat_matches(normalized, ecosystem, max_distance=2, limit=3)
    if typo_matches:
        top_match = typo_matches[0]
        for match in typo_matches:
            if match.target not in suggestions:
                suggestions.append(match.target)

        if top_match.distance == 1:
            reasons.append(
                Reason(
                    code="TYPOSQUAT_DIST_1",
                    severity=Verdict.BLOCK,
                    message=(
                        f"Name '{normalized}' is edit distance 1 from popular {ecosystem.value} "
                        f"package '{top_match.target}' (likely typosquatting)."
                    ),
                    evidence={
                        "closest_popular": top_match.target,
                        "edit_distance": 1,
                        "matches": [
                            {"package": m.target, "distance": m.distance} for m in typo_matches
                        ],
                    },
                )
            )
        else:
            reasons.append(
                Reason(
                    code="TYPOSQUAT_DIST_2",
                    severity=Verdict.WARN,
                    message=(
                        f"Name '{normalized}' is edit distance 2 from popular {ecosystem.value} "
                        f"package '{top_match.target}' (possible typosquatting)."
                    ),
                    evidence={
                        "closest_popular": top_match.target,
                        "edit_distance": 2,
                        "matches": [
                            {"package": m.target, "distance": m.distance} for m in typo_matches
                        ],
                    },
                )
            )

    metadata: PackageMetadata = registry.fetch_metadata(normalized, ecosystem)

    if metadata.lookup_error is not None:
        err_lower = metadata.lookup_error.lower()
        if metadata.lookup_error == "offline_cache_miss":
            msg = (
                f"Offline mode: '{normalized}' is not in the built-in popular list or local cache; "
                "registry existence could not be verified."
            )
            code = "OFFLINE_UNVERIFIED"
        elif metadata.lookup_error.startswith("network_timeout") or "timed out" in err_lower:
            msg = (
                f"Network degradation: registry lookup timed out ({metadata.lookup_error}); "
                f"could not verify '{normalized}' online (not flagged as malicious)."
            )
            code = "NETWORK_DEGRADED_TIMEOUT"
        else:
            msg = (
                f"Network degradation: registry lookup failed ({metadata.lookup_error}); "
                f"could not verify '{normalized}' online (not flagged as malicious)."
            )
            code = "NETWORK_DEGRADED"
        reasons.append(
            Reason(
                code=code,
                severity=Verdict.WARN,
                message=msg,
                evidence={"lookup_error": metadata.lookup_error, "network_degraded": True},
            )
        )
    elif not metadata.exists:
        for candidate in suggest_closest_popular(normalized, ecosystem, max_distance=4, limit=3):
            if candidate not in suggestions:
                suggestions.append(candidate)

        reasons.append(
            Reason(
                code="NOT_FOUND_IN_REGISTRY",
                severity=Verdict.BLOCK,
                message=(
                    f"Package '{normalized}' does not exist on {ecosystem.value} "
                    "(suspected AI-hallucinated package / slopsquatting risk)."
                ),
                evidence={
                    "registry_exists": False,
                    "ecosystem": ecosystem.value,
                    "suggestions": suggestions,
                },
            )
        )
    else:
        age_days = metadata.age_days(current_time)
        downloads = metadata.weekly_downloads

        if age_days is not None and age_days < NEW_PACKAGE_BLOCK_DAYS:
            if (
                ecosystem == Ecosystem.NPM
                and downloads is not None
                and downloads >= NPM_HIGH_DOWNLOADS_OVERRIDE
            ):
                reasons.append(
                    Reason(
                        code="NEW_PACKAGE_HIGH_DOWNLOADS",
                        severity=Verdict.WARN,
                        message=(
                            f"Newly registered ({age_days}d old, < {NEW_PACKAGE_BLOCK_DAYS}d), "
                            f"but downgraded from BLOCK to WARN due to high npm downloads "
                            f"({downloads:,}/week >= {NPM_HIGH_DOWNLOADS_OVERRIDE:,})."
                        ),
                        evidence={
                            "age_days": age_days,
                            "created_at": metadata.created_at.isoformat() if metadata.created_at else None,
                            "weekly_downloads": downloads,
                            "high_downloads_threshold": NPM_HIGH_DOWNLOADS_OVERRIDE,
                        },
                    )
                )
            else:
                reasons.append(
                    Reason(
                        code="NEW_PACKAGE_UNDER_7D",
                        severity=Verdict.BLOCK,
                        message=(
                            f"Registered only {age_days} day(s) ago (< {NEW_PACKAGE_BLOCK_DAYS} days); "
                            "high risk of newly planted slopsquatting package."
                        ),
                        evidence={
                            "age_days": age_days,
                            "created_at": metadata.created_at.isoformat() if metadata.created_at else None,
                            "weekly_downloads": downloads,
                            "threshold_days": NEW_PACKAGE_BLOCK_DAYS,
                        },
                    )
                )
        elif age_days is not None and age_days < NEW_PACKAGE_WARN_DAYS:
            if downloads is None or downloads < LOW_DOWNLOADS_THRESHOLD:
                dl_desc = f"{downloads:,}/week" if downloads is not None else "unknown"
                reasons.append(
                    Reason(
                        code="NEW_PACKAGE_LOW_DOWNLOADS",
                        severity=Verdict.WARN,
                        message=(
                            f"Registered {age_days} day(s) ago (< {NEW_PACKAGE_WARN_DAYS} days) "
                            f"with low or unknown downloads ({dl_desc})."
                        ),
                        evidence={
                            "age_days": age_days,
                            "created_at": metadata.created_at.isoformat() if metadata.created_at else None,
                            "weekly_downloads": downloads,
                            "low_downloads_threshold": LOW_DOWNLOADS_THRESHOLD,
                        },
                    )
                )

        if ecosystem == Ecosystem.NPM and metadata.install_scripts:
            scripts_str = ", ".join(metadata.install_scripts)
            reasons.append(
                Reason(
                    code="NPM_INSTALL_SCRIPTS",
                    severity=Verdict.WARN,
                    message=(
                        f"npm package defines lifecycle install script(s): {scripts_str} "
                        "(executes arbitrary code during install)."
                    ),
                    evidence={
                        "install_scripts": list(metadata.install_scripts),
                        "version": metadata.latest_version,
                    },
                )
            )

        if metadata.degraded_reason is not None:
            reasons.append(
                Reason(
                    code="NETWORK_DEGRADED_METADATA",
                    severity=Verdict.WARN,
                    message=(
                        f"Network degradation: auxiliary metadata lookup failed ({metadata.degraded_reason}); "
                        "age or download checks are incomplete (not flagged as suspicious)."
                    ),
                    evidence={"degraded_reason": metadata.degraded_reason, "network_degraded": True},
                )
            )

    if not reasons:
        age_days = metadata.age_days(current_time)
        reasons.append(
            Reason(
                code="VERIFIED_PACKAGE",
                severity=Verdict.PASS,
                message=_format_pass_message(metadata, age_days),
                evidence={
                    "age_days": age_days,
                    "weekly_downloads": metadata.weekly_downloads,
                    "install_scripts": list(metadata.install_scripts),
                    "latest_version": metadata.latest_version,
                    "from_cache": metadata.from_cache,
                },
            )
        )

    final_verdict = Verdict.max(*(r.severity for r in reasons))
    return CheckResult(
        package=package,
        normalized_name=normalized,
        ecosystem=ecosystem,
        verdict=final_verdict,
        reasons=tuple(reasons),
        suggestions=tuple(suggestions),
        metadata=metadata,
        source=source,
    )


def _format_pass_message(metadata: PackageMetadata, age_days: int | None) -> str:
    parts: list[str] = ["Exists in registry"]
    if age_days is not None:
        parts.append(f"age {age_days}d")
    if metadata.weekly_downloads is not None:
        parts.append(f"{metadata.weekly_downloads:,} weekly downloads")
    if metadata.ecosystem == Ecosystem.NPM:
        parts.append("no install scripts")
    if metadata.from_cache:
        parts.append("cached")
    return ", ".join(parts) + "."
