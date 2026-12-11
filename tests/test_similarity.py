"""Tests for package normalization, built-in popular lists, and edit distance."""

from depmoat.models import Ecosystem
from depmoat.popular import POPULAR_NPM, POPULAR_PYPI, is_popular, normalize_package_name
from depmoat.similarity import (
    find_typosquat_matches,
    levenshtein_distance,
    suggest_closest_popular,
)


def test_popular_lists_meet_minimum_size() -> None:
    assert len(POPULAR_PYPI) >= 80
    assert len(POPULAR_NPM) >= 80


def test_pypi_pep503_normalization() -> None:
    assert normalize_package_name("Typing_Extensions", Ecosystem.PYPI) == "typing-extensions"
    assert normalize_package_name("scikit.learn", Ecosystem.PYPI) == "scikit-learn"
    assert normalize_package_name("PyYAML", Ecosystem.PYPI) == "pyyaml"
    assert is_popular("BeautifulSoup4", Ecosystem.PYPI)
    assert is_popular("typing_extensions", Ecosystem.PYPI)


def test_npm_normalization() -> None:
    assert normalize_package_name("  @Types/Node ", Ecosystem.NPM) == "@types/node"
    assert normalize_package_name("Chalk", Ecosystem.NPM) == "chalk"
    assert is_popular("@types/node", Ecosystem.NPM)
    assert is_popular("express", Ecosystem.NPM)


def test_levenshtein_distance_cases() -> None:
    assert levenshtein_distance("requests", "requests") == 0
    assert levenshtein_distance("", "abc") == 3
    assert levenshtein_distance("abc", "") == 3
    assert levenshtein_distance("requests", "requestss") == 1
    assert levenshtein_distance("express", "expres") == 1
    assert levenshtein_distance("requests", "reqeusts") == 2


def test_typosquat_matching_and_short_name_guard() -> None:
    dist1 = find_typosquat_matches("expresss", Ecosystem.NPM)
    assert dist1 and dist1[0].target == "express" and dist1[0].distance == 1

    dist2 = find_typosquat_matches("reqeusts", Ecosystem.PYPI)
    assert dist2 and dist2[0].target == "requests" and dist2[0].distance == 2

    # Ultra-short 2-char names should not collide falsely with unrelated 2-char/4-char names
    assert find_typosquat_matches("ms", Ecosystem.NPM, max_distance=2) == []
    assert find_typosquat_matches("ai", Ecosystem.NPM, max_distance=2) == []


def test_suggest_closest_popular() -> None:
    suggestions = suggest_closest_popular("fastapii", Ecosystem.PYPI)
    assert "fastapi" in suggestions
