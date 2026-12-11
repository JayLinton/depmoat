"""String distance and typosquatting suggestion utilities."""

from __future__ import annotations

from dataclasses import dataclass

from depmoat.models import Ecosystem
from depmoat.popular import get_popular_packages, normalize_package_name


@dataclass(frozen=True, slots=True)
class SimilarityMatch:
    """A nearby popular package matched by edit distance."""

    target: str
    distance: int


def levenshtein_distance(a: str, b: str) -> int:
    """Compute classic Levenshtein edit distance between two strings."""
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)

    # Keep the shorter string in the inner row for lower memory usage.
    if len(a) < len(b):
        a, b = b, a

    previous = list(range(len(b) + 1))
    for i, char_a in enumerate(a, start=1):
        current = [i]
        for j, char_b in enumerate(b, start=1):
            cost = 0 if char_a == char_b else 1
            current.append(
                min(
                    current[j - 1] + 1,      # insertion
                    previous[j] + 1,         # deletion
                    previous[j - 1] + cost,  # substitution
                )
            )
        previous = current
    return previous[-1]


def find_typosquat_matches(
    name: str,
    ecosystem: Ecosystem,
    *,
    max_distance: int = 2,
    limit: int = 3,
) -> list[SimilarityMatch]:
    """Find popular packages within ``max_distance`` Levenshtein edits of ``name``.

    To avoid spurious collisions on ultra-short package names (e.g. ``ms`` vs ``qs``/``ws``
    at distance 1, or ``ai`` vs ``chai`` at distance 2):
    - distance-1 matches require ``min(len(normalized), len(popular)) >= 3``
    - distance-2 matches require ``min(len(normalized), len(popular)) >= 4``
    """
    normalized = normalize_package_name(name, ecosystem)
    popular = get_popular_packages(ecosystem)
    if normalized in popular:
        return []

    matches: list[SimilarityMatch] = []
    for candidate in popular:
        if abs(len(candidate) - len(normalized)) > max_distance:
            continue
        dist = levenshtein_distance(normalized, candidate)
        if 1 <= dist <= max_distance:
            if dist == 1 and min(len(normalized), len(candidate)) < 3:
                continue
            if dist == 2 and min(len(normalized), len(candidate)) < 4:
                continue
            matches.append(SimilarityMatch(target=candidate, distance=dist))

    matches.sort(key=lambda m: (m.distance, m.target))
    return matches[:limit]


def suggest_closest_popular(
    name: str,
    ecosystem: Ecosystem,
    *,
    max_distance: int = 4,
    limit: int = 3,
) -> list[str]:
    """Return closest popular package names for 'Did you mean ...?' suggestions."""
    normalized = normalize_package_name(name, ecosystem)
    popular = get_popular_packages(ecosystem)
    if normalized in popular:
        return []

    scored: list[tuple[int, str]] = []
    for candidate in popular:
        if abs(len(candidate) - len(normalized)) > max_distance:
            continue
        dist = levenshtein_distance(normalized, candidate)
        if 1 <= dist <= max_distance:
            # Guard ultra-short noise for distant matches
            if dist >= 2 and min(len(normalized), len(candidate)) < 4:
                continue
            scored.append((dist, candidate))

    scored.sort(key=lambda item: (item[0], item[1]))
    return [pkg for _, pkg in scored[:limit]]
