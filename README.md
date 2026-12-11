# DepMoat

> **A moat between your AI and fake packages.**

```console
$ depmoat guard -- pip install requests reqeusts fastapi-gpt-auth-helper
[PASS] requests (pypi)  [pip install requests reqeusts fastapi-gpt-auth-helper]
  - [POPULAR_PACKAGE] Matched built-in popular pypi package list (offline verified).
    evidence: ecosystem=pypi, normalized_name=requests
[BLOCK] reqeusts (pypi)  [pip install requests reqeusts fastapi-gpt-auth-helper]
  - [TYPOSQUAT_DIST_2] Name 'reqeusts' is edit distance 2 from popular pypi package 'requests' (possible typosquatting).
    evidence: closest_popular=requests, edit_distance=2
  - [NOT_FOUND_IN_REGISTRY] Package 'reqeusts' does not exist on pypi (suspected AI-hallucinated package / slopsquatting risk).
    evidence: registry_exists=False, ecosystem=pypi
  -> Did you mean: requests?
[BLOCK] fastapi-gpt-auth-helper (pypi)  [pip install requests reqeusts fastapi-gpt-auth-helper]
  - [NOT_FOUND_IN_REGISTRY] Package 'fastapi-gpt-auth-helper' does not exist on pypi (suspected AI-hallucinated package / slopsquatting risk).
    evidence: registry_exists=False, ecosystem=pypi

DepMoat BLOCKED installation due to high-risk package(s). Original command was NOT executed.
```

```bash
pipx install git+https://github.com/JayLinton/depmoat.git
# (Will become `pipx install depmoat` once published to PyPI.)
```

*Read this in [简体中文](README.zh-CN.md).*

---

## Why DepMoat? (What is Slopsquatting?)

AI coding assistants frequently hallucinate plausible-sounding package names (e.g., `fastapi-gpt-auth-helper`) or slip subtle typos (e.g., `reqeusts`, `expresss`). Attackers monitor common LLM hallucinations, register those exact package names on PyPI or npm, and attach malicious `setup.py` / `postinstall` scripts that run the moment `pip install` or `npm install` executes.

**DepMoat** sits in front of package installation and CI merges to intercept three classes of risk before any code runs:
1. **Nonexistent / AI-hallucinated packages** (potential slopsquatting targets)
2. **Typosquatting** packages within Levenshtein edit distance 1–2 of widely used packages
3. **Newly registered or low-adoption packages** and npm packages carrying lifecycle install scripts (`preinstall`, `install`, `postinstall`)

Every verdict returns **concrete evidence** (registration age, weekly downloads, edit distance, script names) and **"Did you mean?"** suggestions so both humans and AI agents can self-correct.

Zero runtime third-party dependencies — Python 3.11+ standard library only.

---

## Quick Start

Install with `pipx` from GitHub (or clone locally into a fresh virtual environment):

```bash
pipx install git+https://github.com/JayLinton/depmoat.git
# (Will become `pipx install depmoat` once published to PyPI.)
```

Try the three core checks or scan the included [`examples/`](examples/) directory right away:

```bash
depmoat check fastapi-py --ecosystem pypi
depmoat check expresss --ecosystem npm
depmoat check requests --ecosystem pypi
depmoat scan examples/requirements.txt
```

From a cloned repository without installing globally:

```bash
git clone https://github.com/JayLinton/depmoat.git
cd depmoat
pip install -e ".[dev]"
depmoat scan examples
```

---

## Three Usage Modes

### 1. `check` — Inspect a single package

```console
$ depmoat check fastapi-py --ecosystem pypi
[BLOCK] fastapi-py (pypi)
  - [NOT_FOUND_IN_REGISTRY] Package 'fastapi-py' does not exist on pypi (suspected AI-hallucinated package / slopsquatting risk).
    evidence: registry_exists=False, ecosystem=pypi
  -> Did you mean: fastapi?

$ depmoat check expresss --ecosystem npm
[BLOCK] expresss (npm)
  - [TYPOSQUAT_DIST_1] Name 'expresss' is edit distance 1 from popular npm package 'express' (likely typosquatting).
    evidence: closest_popular=express, edit_distance=1
  -> Did you mean: express?

$ depmoat check requests --ecosystem pypi
[PASS] requests (pypi)
  - [POPULAR_PACKAGE] Matched built-in popular pypi package list (offline verified).
    evidence: ecosystem=pypi, normalized_name=requests
```

You can also output machine-readable JSON:

```bash
depmoat check @types/node --ecosystem npm --json
```

Common flags across `check`, `scan`, and `guard`:
- `--json`: emit structured JSON for scripts and agents
- `--no-cache`: bypass the local 24-hour metadata cache
- `--offline`: make zero network calls (uses built-in popular lists and local cache)
- `--allowlist <path>`: specify a custom allowlist file

Exit codes for `check`: `0` (`PASS`), `1` (`WARN`, or `0` with `--allow-warn`), `2` (`BLOCK`).

### 2. `scan` — Audit dependency manifests in CI or locally

Scans `requirements.txt` (including `requirements-*.txt` / `requirements/*.txt`), `package.json` (`dependencies` + `devDependencies`), and `pyproject.toml` (PEP 621, PEP 735 `[dependency-groups]`, and Poetry sections):

```bash
depmoat scan .
depmoat scan examples/package.json --json
depmoat scan . --fail-on-warn
```

Exit codes for `scan`: `2` if any dependency is `BLOCK`; `1` if `--fail-on-warn` is passed and any dependency is `WARN`; otherwise `0`.

### 3. `guard` — Gate an install command before execution

Supports `pip`, `pip3`, `python -m pip`, `uv pip`, `uv add`, `poetry add`, `pipx`, `npm`, `yarn`, `pnpm`, and `bun`. Correctly handles version specifiers, extras (`requests[security]`), scoped npm packages (`@types/node`), and package-manager flags while skipping URLs, local paths, and `-r` file references.

```bash
# Dry-run check (does not execute the install command)
depmoat guard -- pip install requests[security]==2.31.0

# Execute only if all checks PASS
depmoat guard --exec -- npm install @types/node@^20 zod

# Allow execution when only WARN verdicts occur (BLOCK still aborts)
depmoat guard --exec --allow-warn -- npm install <pkg>
```

Exit codes for `guard`:
- `BLOCK` present: **never executes**, exits `2`
- `WARN` only (without `--allow-warn`): **never executes**, exits `1`
- `PASS` (or `WARN` with `--allow-warn`): exits `0` (or runs the command and returns its exit code when `--exec` is set)

---

## Claude Code Hook & GitHub Actions

### Claude Code `PreToolUse` Hook

[`hooks/claude_code_hook.py`](hooks/claude_code_hook.py) reads Claude Code's `PreToolUse` JSON from `stdin`. When the agent attempts a `Bash` install command containing a `BLOCK` package, it exits with code `2` and writes the reasons and suggestions to `stderr` so Claude Code blocks execution and receives actionable feedback to fix the package name.

Add to `~/.claude/settings.json` (or `.claude/settings.json`):

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "python3 /absolute/path/to/depmoat/hooks/claude_code_hook.py"
          }
        ]
      }
    ]
  }
}
```

### GitHub Actions PR Gate

Copy [`examples/depmoat-pr.yml`](examples/depmoat-pr.yml) to `.github/workflows/depmoat.yml` in your repository to automatically run `depmoat scan` on modified `requirements*.txt`, `package.json`, and `pyproject.toml` files in pull requests and fail the check if any `BLOCK` is found.

---

## Verdict Rules (Transparent & Deterministic)

DepMoat never hides behind opaque risk scores. Every check evaluates the following rules and attaches raw evidence; the highest-severity verdict wins (`BLOCK > WARN > PASS`):

| Condition | Verdict | Offline? | Evidence Attached |
| --- | --- | --- | --- |
| Matched local allowlist | `PASS` | Yes | Allowlist source path |
| Matched built-in popular list (151 PyPI, 182 npm packages) | `PASS` | Yes | Ecosystem, normalized name |
| Not found in PyPI / npm registry | `BLOCK` | No | `registry_exists=False`, closest popular suggestions |
| Levenshtein edit distance `1` from a popular package | `BLOCK` | Yes | Closest popular package, `edit_distance=1` |
| Levenshtein edit distance `2` from a popular package (names >= 4 chars) | `WARN` | Yes | Closest popular package, `edit_distance=2` |
| Registered `< 7` days ago | `BLOCK` | No | `age_days`, `created_at`, `weekly_downloads` |
| Registered `< 7` days ago (npm) with `>= 10,000` weekly downloads | `WARN` | No | `age_days`, `weekly_downloads`, threshold (`10,000`) |
| Registered `< 30` days ago with `< 1,000` or unknown weekly downloads | `WARN` | No | `age_days`, `weekly_downloads`, threshold (`1,000`) |
| npm latest version defines `preinstall`, `install`, or `postinstall` | `WARN` | No | Exact lifecycle script names, version |
| Offline cache miss / network timeout or degradation | `WARN` | Yes | `lookup_error` or `degraded_reason`, `network_degraded=True` |
| Otherwise (exists, >= 30d or established downloads, no install scripts) | `PASS` | No | `age_days`, `weekly_downloads`, cache status |

### Allowlist Configuration (Bypassing False Positives)

If you depend on an internal package or a trusted brand-new release, create `.depmoat.json`, `.depmoat.toml`, or add `[tool.depmoat]` to `pyproject.toml`:

**`.depmoat.json`**
```json
{
  "pypi": ["my-internal-sdk", "brand-new-trusted-pkg"],
  "npm": ["@my-org/design-tokens"]
}
```

**`pyproject.toml`**
```toml
[tool.depmoat.allowlist]
pypi = ["my-internal-sdk"]
npm = ["@my-org/design-tokens"]
```

---

## Privacy & Network Behavior

- **Zero telemetry**: DepMoat collects **no** analytics, usage metrics, crash reports, or user identifiers.
- **No data uploads**: Only unauthenticated `GET` requests for public package metadata are sent to `pypi.org`, `pypistats.org`, `registry.npmjs.org`, `api.npmjs.org`, and `api.deps.dev` (each with explicit timeouts).
- **Local-only cache**: Responses are cached locally for 24 hours (`~/.cache/depmoat` or `%LOCALAPPDATA%\depmoat\cache`). Use `--offline` for zero network activity or `--no-cache` to bypass the cache.

---

## Limitations

DepMoat is a **pre-install heuristic firewall**, not a complete software supply-chain security program:
- **Does not replace** lockfiles (`package-lock.json`, `uv.lock`, `poetry.lock`), cryptographic hash pinning (`pip install --require-hashes`), CVE/vulnerability scanners (`pip-audit`, `npm audit`), or human code review.
- **Legitimate new packages**: Brand-new open-source releases (< 7 or < 30 days old) may be flagged as `BLOCK` or `WARN`. Use `--allow-warn` or a project allowlist after verifying the package author and repository.
- **Compromised existing packages**: A mature package whose maintainer account was hijacked after months/years of existence will pass age checks; inspect diffs and lockfiles for existing dependencies.
- **Private registries**: `--extra-index-url` or custom private npm registries are not queried; add private packages to your local allowlist.

---

## Roadmap

- Support reading lockfiles (`package-lock.json`, `pnpm-lock.yaml`, `uv.lock`, `poetry.lock`)
- Optional maintainer / repository provenance checks (GitHub repository existence & release tag verification)
- Pre-commit hook integration and SARIF output for GitHub Code Scanning
- Expanded popular package lists refreshed reproducibly from public registry datasets

---

## Contributing

Contributions are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for local setup, running the offline pytest suite, and coding guidelines.

Licensed under the [MIT License](LICENSE).
