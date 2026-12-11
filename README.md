<div align="center">

# DepMoat

### A moat between your AI and fake packages.

Pre-install firewall that blocks **AI-hallucinated packages (*slopsquatting*)**, **typosquatting**, and **suspicious newly registered dependencies** before `pip install` or `npm install` ever executes.

[![PyPI version](https://img.shields.io/pypi/v/depmoat?color=blue&label=PyPI)](https://pypi.org/project/depmoat/)
[![Python versions](https://img.shields.io/pypi/pyversions/depmoat?label=Python)](https://pypi.org/project/depmoat/)
[![CI](https://github.com/JayLinton/depmoat/actions/workflows/ci.yml/badge.svg)](https://github.com/JayLinton/depmoat/actions/workflows/ci.yml)
[![Runtime Dependencies](https://img.shields.io/badge/runtime%20deps-0%20(stdlib%20only)-brightgreen)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

[Quick Start](#quick-start) · [How It Works](#how-it-works) · [Usage](#three-usage-modes) · [Claude Code Hook](#claude-code-pretooluse-hook) · [Verdict Rules](#verdict-rules) · [简体中文](README.zh-CN.md)

</div>

---

```bash
pipx install depmoat              # isolated global install
uvx depmoat check <pkg> -e pypi   # or zero-install trial
```

```console
$ depmoat check fastapi-py --ecosystem pypi
[BLOCK] fastapi-py (pypi)
  - [NOT_FOUND_IN_REGISTRY] Package 'fastapi-py' does not exist on pypi (suspected AI-hallucinated package / slopsquatting risk).
    evidence: registry_exists=False, ecosystem=pypi
  -> Did you mean: fastapi?
```

---

## Why DepMoat?

AI coding assistants regularly invent plausible-sounding package names (`fastapi-gpt-auth-helper`) or slip one-letter typos (`reqeusts`, `expresss`). Attackers monitor common LLM hallucinations, register those exact names on PyPI or npm, and attach malicious `setup.py` or `postinstall` scripts that execute the instant you install them—a supply-chain attack known as **slopsquatting**.

**DepMoat** gives both humans and AI agents a deterministic gate before any install script runs:

| Threat Class | What DepMoat Checks | Action |
| --- | --- | --- |
| **AI Hallucinations (Slopsquatting)** | Package missing (`404`) from PyPI or npm | `BLOCK` + `"Did you mean?"` suggestions |
| **Typosquatting** | Levenshtein distance `1` (`BLOCK`) or `2` (`WARN`) from curated popular lists (151 PyPI, 182 npm) | `BLOCK` / `WARN` (works offline) |
| **Risky New / Scripted Packages** | Registered `< 7` days ago (`BLOCK`), `< 30` days with low/unknown downloads (`WARN`), or npm `preinstall`/`install`/`postinstall` scripts (`WARN`) | `BLOCK` / `WARN` with raw evidence |
| **Zero-Dependency Runtime** | Python 3.11+ standard library only (`0` third-party packages), 24h local cache, `--offline` mode | Fast `pipx` / `uvx` startup |

---

## How It Works

```mermaid
flowchart LR
    A["AI Agent / Terminal / CI PR"] --> B["DepMoat Gate"]
    B --> C{"Allowlist or Popular List?"}
    C -- Yes --> P["PASS (Offline)"]
    C -- No --> D["Edit Distance + Lightweight Registry Check"]
    D --> E{"Risk Found?"}
    E -- "404 / Dist=1 / Age < 7d" --> BL["BLOCK (Exit 2 + Suggestions)"]
    E -- "Dist=2 / Scripts / New / Net Degraded" --> W["WARN (Exit 1 unless --allow-warn)"]
    E -- Clean --> OK["PASS (Exit 0 -> Safe to Execute)"]
```

Every verdict outputs **raw evidence** (registration age, weekly downloads, edit distance, lifecycle script names) rather than opaque black-box scores—so developers can audit quickly and AI agents can self-correct on the next turn.

---

## Quick Start

Install globally in an isolated environment with `pipx`, or run directly without installing via `uvx`:

```bash
pipx install depmoat
```

Try it immediately with `uvx`:

```bash
uvx depmoat check fastapi-py --ecosystem pypi
uvx depmoat check expresss --ecosystem npm
uvx depmoat check requests --ecosystem pypi
```

Or scan the sample manifests in [`examples/`](examples/) (`requirements.txt`, `package.json`, `pyproject.toml`):

```bash
depmoat scan examples
```

**Or copy-paste this prompt to your AI coding agent** (Claude Code, Cursor, Codex, etc.) to install and enable DepMoat automatically:

```text
Install depmoat (`pipx install depmoat`, or use `uvx depmoat`), run `depmoat scan .` to audit existing dependencies in this repo, and check all new Python/npm packages with `depmoat guard --exec -- <install command>` before installing them. If this is Claude Code, also wire `hooks/claude_code_hook.py` into PreToolUse for Bash.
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

<details>
<summary>View structured <code>--json</code> output example</summary>

```console
$ depmoat check fastapi-py --ecosystem pypi --json
{
  "package": "fastapi-py",
  "normalized_name": "fastapi-py",
  "ecosystem": "pypi",
  "verdict": "BLOCK",
  "reasons": [
    {
      "code": "NOT_FOUND_IN_REGISTRY",
      "severity": "BLOCK",
      "message": "Package 'fastapi-py' does not exist on pypi (suspected AI-hallucinated package / slopsquatting risk).",
      "evidence": {
        "registry_exists": false,
        "ecosystem": "pypi",
        "suggestions": [
          "fastapi"
        ]
      }
    }
  ],
  "suggestions": [
    "fastapi"
  ],
  "metadata": {
    "exists": false,
    "created_at": null,
    "age_days": null,
    "weekly_downloads": null,
    "install_scripts": [],
    "latest_version": null,
    "from_cache": false,
    "lookup_error": null,
    "degraded_reason": null
  }
}
```

</details>

### 2. `scan` — Audit dependency manifests locally or in CI

Automatically discovers and parses:
- `requirements.txt` (`requirements-*.txt`, `requirements/*.txt`)
- `package.json` (`dependencies` + `devDependencies`)
- `pyproject.toml` (PEP 621 `[project]`, PEP 735 `[dependency-groups]`, and Poetry sections)

```bash
depmoat scan .
depmoat scan examples/package.json --json
depmoat scan . --fail-on-warn
```

<details>
<summary>View real <code>depmoat scan examples/requirements.txt</code> output</summary>

```console
$ depmoat scan examples/requirements.txt
Scanned 1 file(s), 3 package(s):
[PASS] requests (pypi)  [examples\requirements.txt:2]
  - [POPULAR_PACKAGE] Matched built-in popular pypi package list (offline verified).
    evidence: ecosystem=pypi, normalized_name=requests
[BLOCK] reqeusts (pypi)  [examples\requirements.txt:5]
  - [TYPOSQUAT_DIST_2] Name 'reqeusts' is edit distance 2 from popular pypi package 'requests' (possible typosquatting).
    evidence: closest_popular=requests, edit_distance=2
  - [NOT_FOUND_IN_REGISTRY] Package 'reqeusts' does not exist on pypi (suspected AI-hallucinated package / slopsquatting risk).
    evidence: registry_exists=False, ecosystem=pypi
  -> Did you mean: requests?
[BLOCK] fastapi-gpt-auth-helper (pypi)  [examples\requirements.txt:8]
  - [NOT_FOUND_IN_REGISTRY] Package 'fastapi-gpt-auth-helper' does not exist on pypi (suspected AI-hallucinated package / slopsquatting risk).
    evidence: registry_exists=False, ecosystem=pypi

Summary: 1 PASS, 0 WARN, 2 BLOCK
```

</details>

### 3. `guard` — Gate an install command before execution

Supports `pip`, `pip3`, `python -m pip`, `uv pip`, `uv add`, `poetry add`, `pipx`, `npm`, `yarn`, `pnpm`, and `bun`. Handles version specifiers, extras (`requests[security]`), scoped packages (`@types/node`), and CLI flags while skipping URLs, local paths, and `-r` file references.

```bash
# Dry-run check (never runs the wrapped command)
depmoat guard -- pip install requests[security]==2.31.0

# Execute only when all packages PASS
depmoat guard --exec -- npm install @types/node@^20 zod

# Proceed when only WARN verdicts occur (BLOCK always aborts)
depmoat guard --exec --allow-warn -- npm install <pkg>
```

Full multi-package interception output:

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

### Exit Codes & Common Flags

| Command | `PASS` | `WARN` | `BLOCK` | Common Flags |
| --- | --- | --- | --- | --- |
| `check` | `0` | `1` (`0` with `--allow-warn`) | `2` | `--json` · `--no-cache` · `--offline` · `--allowlist <path>` |
| `scan` | `0` | `0` (`1` with `--fail-on-warn`) | `2` | `--json` · `--no-cache` · `--offline` · `--allowlist <path>` |
| `guard` | `0` | `1` (`0` with `--allow-warn`) | `2` | `--exec` · `--allow-warn` · `--json` · `--offline` · `--no-cache` |

---

## Integrations

### Claude Code `PreToolUse` Hook

[`hooks/claude_code_hook.py`](hooks/claude_code_hook.py) intercepts `Bash` tool calls before execution. If an install command contains a `BLOCK` package, it exits with code `2` and writes the evidence + `"Did you mean?"` suggestions to `stderr`, allowing Claude Code to self-correct automatically.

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

Copy [`examples/depmoat-pr.yml`](examples/depmoat-pr.yml) to `.github/workflows/depmoat.yml` in your repository to automatically run `depmoat scan` on modified `requirements*.txt`, `package.json`, and `pyproject.toml` files in pull requests.

### Allowlist Configuration (Bypassing False Positives)

For internal private packages or trusted brand-new releases, create `.depmoat.json`, `.depmoat.toml`, or configure `[tool.depmoat.allowlist]` in `pyproject.toml`:

```json
// .depmoat.json
{
  "pypi": ["my-internal-sdk", "brand-new-trusted-pkg"],
  "npm": ["@my-org/design-tokens"]
}
```

```toml
# pyproject.toml
[tool.depmoat.allowlist]
pypi = ["my-internal-sdk"]
npm = ["@my-org/design-tokens"]
```

---

## Verdict Rules

Rules are evaluated deterministically and transparently; the highest-severity verdict wins (`BLOCK > WARN > PASS`):

| Condition | Verdict | Offline? | Evidence Attached |
| --- | --- | --- | --- |
| Matched local allowlist | `PASS` | Yes | Allowlist source path |
| Matched built-in popular list (151 PyPI, 182 npm packages) | `PASS` | Yes | Ecosystem, normalized name |
| Not found in PyPI / npm registry | `BLOCK` | No | `registry_exists=False`, closest popular suggestions |
| Levenshtein edit distance `1` from a popular package (min len `>= 3`) | `BLOCK` | Yes | Closest popular package, `edit_distance=1` |
| Levenshtein edit distance `2` from a popular package (min len `>= 4`) | `WARN` | Yes | Closest popular package, `edit_distance=2` |
| Registered `< 7` days ago | `BLOCK` | No | `age_days`, `created_at`, `weekly_downloads` |
| Registered `< 7` days ago (npm) with `>= 10,000` weekly downloads | `WARN` | No | `age_days`, `weekly_downloads`, threshold (`10,000`) |
| Registered `< 30` days ago with `< 1,000` or unknown weekly downloads | `WARN` | No | `age_days`, `weekly_downloads`, threshold (`1,000`) |
| npm latest version defines `preinstall`, `install`, or `postinstall` | `WARN` | No | Exact lifecycle script names, version |
| Offline cache miss / network timeout or API rate limit | `WARN` | Yes | `lookup_error` or `degraded_reason`, `network_degraded=True` |
| Established clean package | `PASS` | No | `age_days`, `weekly_downloads`, cache status |

---

## Privacy & Network Behavior

- **Zero telemetry**: DepMoat collects **no** analytics, usage metrics, crash reports, or user identifiers.
- **Public read-only queries only**: Only unauthenticated `GET` requests for package metadata are sent to `pypi.org`, `pypistats.org`, `registry.npmjs.org`, `api.npmjs.org`, and `api.deps.dev` (with explicit timeouts).
- **Local-only cache**: Responses are cached locally for 24 hours (`~/.cache/depmoat` or `%LOCALAPPDATA%\depmoat\cache`). Use `--offline` for zero network activity or `--no-cache` to bypass the cache.

---

## Limitations

DepMoat is a **pre-install heuristic firewall**, not a complete software supply-chain security program:
- **Does not replace** lockfiles (`package-lock.json`, `uv.lock`, `poetry.lock`), cryptographic hash pinning (`pip install --require-hashes`), CVE scanners (`pip-audit`, `npm audit`), or human code review.
- **Legitimate new packages**: Brand-new open-source releases (`< 7` or `< 30` days old) may trigger `BLOCK` or `WARN`. Verify the author/repository and use `--allow-warn` or a local allowlist.
- **Compromised existing packages**: Mature packages whose maintainer accounts are hijacked after months or years will pass age checks; inspect lockfile diffs and release provenance.
- **Private registries**: `--extra-index-url` and private npm registries are not queried automatically; add private package names to your allowlist.

---

## Roadmap

- Lockfile scanning (`package-lock.json`, `pnpm-lock.yaml`, `uv.lock`, `poetry.lock`)
- Optional repository / release provenance checks
- Pre-commit hook integration and SARIF output for GitHub Code Scanning
- Reproducibly refreshed popular package lists from public registry datasets

---

## Contributing & License

Contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md) for local setup and offline testing instructions.  
Released under the [MIT License](LICENSE).
