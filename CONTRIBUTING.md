# Contributing to DepMoat

Thank you for your interest in contributing to DepMoat!

## Design Principles

1. **Zero runtime third-party dependencies**: Keep everything in `src/depmoat/` strictly using the Python 3.11+ standard library so `pipx` / `uvx` installs stay instant and minimal.
2. **Explainable verdicts**: Every `PASS`, `WARN`, or `BLOCK` reason must include concrete evidence (age, downloads, edit distance, script names) rather than opaque scores.
3. **Offline-testable**: All unit tests must run without live network calls by injecting a mock `RegistryClient` (see `tests/conftest.py`).

## Local Setup

```bash
git clone https://github.com/JayLinton/depmoat.git
cd depmoat
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

## Running Tests

```bash
pytest -v
```

## Project Layout

- `src/depmoat/models.py`: Data models (`Ecosystem`, `Verdict`, `Reason`, `PackageMetadata`, `CheckResult`)
- `src/depmoat/popular.py`: Package name normalization and built-in popular lists
- `src/depmoat/similarity.py`: Levenshtein distance and typosquatting suggestion matching
- `src/depmoat/allowlist.py`: Allowlist loader (`.depmoat.json`, `.depmoat.toml`, `pyproject.toml`)
- `src/depmoat/cache.py`: 24-hour local file cache
- `src/depmoat/registry.py`: Injectable `RegistryClient` + stdlib HTTP `LiveRegistryClient`
- `src/depmoat/evaluator.py`: Core verdict rules engine
- `src/depmoat/parser.py`: Install command parser and manifest scanners
- `src/depmoat/cli.py`: `check`, `scan`, and `guard` CLI subcommands
- `hooks/claude_code_hook.py`: Claude Code `PreToolUse` hook
- `examples/`: Demo manifests and copyable GitHub Actions PR workflow
- `tests/`: Pytest suite

## Submitting Pull Requests

- Add tests for any new rule, parser edge case, or CLI flag.
- Run `pytest -v` before opening a PR.
- Keep documentation (`README.md` / `README.zh-CN.md`) in sync when adding user-facing options or rules.
