"""Parsers for install commands and dependency manifests (requirements.txt, package.json, pyproject.toml)."""

from __future__ import annotations

import json
import re
import shlex
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from depmoat.models import Ecosystem

_URL_PREFIXES = (
    "http://",
    "https://",
    "git+",
    "hg+",
    "svn+",
    "bzr+",
    "git://",
    "ssh://",
    "file://",
    "file:",
    "link:",
    "workspace:",
    "github:",
    "gitlab:",
    "bitbucket:",
)

_ARCHIVE_SUFFIXES = (".whl", ".tar.gz", ".tgz", ".zip", ".egg", ".tar.bz2")
_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:[/\\]")
_PIP_NAME_RE = re.compile(r"^pip(?:\d+(?:\.\d+)?)?$")
_PYTHON_NAME_RE = re.compile(r"^python(?:\d+(?:\.\d+)?)?$|^py$")
_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$")

_PYPI_VALUE_FLAGS = frozenset(
    {
        "-r",
        "--requirement",
        "-c",
        "--constraint",
        "-e",
        "--editable",
        "-i",
        "--index-url",
        "--extra-index-url",
        "-f",
        "--find-links",
        "-t",
        "--target",
        "--platform",
        "--python-version",
        "--implementation",
        "--abi",
        "--prefix",
        "--root",
        "--cache-dir",
        "--timeout",
        "--retries",
        "--trusted-host",
        "--cert",
        "--client-cert",
        "-G",
        "--group",
        "--python",
        "--no-binary",
        "--only-binary",
        "--config-settings",
        "-C",
        "--src",
        "--log",
        "--proxy",
        "--exists-action",
        "--build-constraint",
    }
)

_NPM_VALUE_FLAGS = frozenset(
    {
        "--registry",
        "--prefix",
        "-C",
        "--dir",
        "--cwd",
        "--filter",
        "--tag",
        "--cache",
        "--store-dir",
        "--loglevel",
        "--workspace",
        "-w",
        "--otp",
        "--os",
        "--cpu",
        "--libc",
        "--fetch-timeout",
        "--fetch-retries",
    }
)


@dataclass(frozen=True, slots=True)
class DependencySpec:
    """A parsed package dependency extracted from a command or manifest."""

    raw: str
    package: str
    ecosystem: Ecosystem
    source: str


@dataclass(frozen=True, slots=True)
class ParsedInstallCommand:
    """Result of parsing a shell install command."""

    is_install_command: bool
    ecosystem: Ecosystem | None
    manager: str | None
    packages: tuple[DependencySpec, ...] = ()
    skipped: tuple[str, ...] = ()


def is_url_or_local_path(token: str) -> bool:
    """Return True if token represents a URL, VCS ref, or local filesystem path."""
    lower = token.strip().lower()
    if not lower:
        return True
    if lower in {".", ".."}:
        return True
    if lower.startswith(_URL_PREFIXES):
        return True
    if "://" in lower:
        return True
    if lower.startswith(("./", "../", ".\\", "..\\", "/", "\\", "~/")):
        return True
    if _WINDOWS_DRIVE_RE.match(token):
        return True
    if lower.endswith(_ARCHIVE_SUFFIXES):
        return True
    return False


def parse_pypi_spec(spec: str) -> str | None:
    """Extract the bare PyPI package name from a PEP 508 / pip requirement string."""
    cleaned = spec.strip()
    if not cleaned or cleaned.startswith("#") or cleaned.startswith("-"):
        return None
    if is_url_or_local_path(cleaned):
        return None

    # Strip environment markers (`; python_version < "3.12"`).
    cleaned = cleaned.split(";", 1)[0].strip()
    if not cleaned:
        return None

    # PEP 508 direct URL (`pkg @ https://...`): skip URL-based installs.
    if "@" in cleaned:
        _, rhs = cleaned.split("@", 1)
        if is_url_or_local_path(rhs.strip()) or "://" in rhs:
            return None
        cleaned = cleaned.split("@", 1)[0].strip()

    # Strip inline pip options like `--hash=...`
    cleaned = re.split(r"\s+--", cleaned, maxsplit=1)[0].strip()

    # Strip version operators.
    name_part = re.split(r"(?:===|==|>=|<=|!=|~=|>(?!=)|<(?!=))", cleaned, maxsplit=1)[0].strip()

    # Strip extras `[security,socks]`.
    if "[" in name_part:
        name_part = name_part.split("[", 1)[0].strip()

    if not name_part or is_url_or_local_path(name_part):
        return None
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]*$", name_part):
        return None
    return name_part


def parse_npm_spec(spec: str) -> str | None:
    """Extract the bare npm package name (including ``@scope/name``) from a CLI spec."""
    cleaned = spec.strip()
    if not cleaned or cleaned.startswith("-"):
        return None
    if is_url_or_local_path(cleaned):
        return None

    # Handle `alias@npm:real-pkg@^1.0.0`
    if "@npm:" in cleaned:
        _, target = cleaned.split("@npm:", 1)
        cleaned = target.strip()
    elif cleaned.startswith("npm:"):
        cleaned = cleaned[4:].strip()

    if cleaned.startswith("@"):
        # Scoped package: @scope/name or @scope/name@version
        slash_idx = cleaned.find("/")
        if slash_idx == -1:
            return None
        at_version_idx = cleaned.find("@", slash_idx + 1)
        pkg = cleaned[:at_version_idx] if at_version_idx != -1 else cleaned
    else:
        at_version_idx = cleaned.find("@")
        pkg = cleaned[:at_version_idx] if at_version_idx != -1 else cleaned

    pkg = pkg.strip()
    if not pkg or is_url_or_local_path(pkg):
        return None
    if pkg.startswith("@"):
        if not re.match(r"^@[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$", pkg):
            return None
    elif not re.match(r"^[A-Za-z0-9._-]+$", pkg):
        return None
    return pkg


def _bin_name(token: str) -> str:
    name = Path(token.replace("\\", "/")).name.lower()
    if name.endswith(".exe"):
        name = name[:-4]
    return name


def _split_shell_segments(tokens: list[str]) -> list[list[str]]:
    segments: list[list[str]] = []
    current: list[str] = []
    for tok in tokens:
        if tok in {"&&", "||", ";", "|"}:
            if current:
                segments.append(current)
                current = []
        else:
            current.append(tok)
    if current:
        segments.append(current)
    return segments


def _tokenize_command(command: str) -> list[str]:
    # Insert spaces around unquoted shell separators so shlex splits them cleanly.
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|")
        lexer.whitespace_split = True
        return list(lexer)
    except ValueError:
        return command.split()


def parse_install_command(command: str | Iterable[str]) -> list[ParsedInstallCommand]:
    """Parse an install command (or compound shell command) into package specs."""
    if isinstance(command, str):
        tokens = _tokenize_command(command)
    else:
        tokens = [str(t) for t in command]

    segments = _split_shell_segments(tokens)
    results: list[ParsedInstallCommand] = []
    for seg in segments:
        parsed = _parse_single_command(seg, raw_cmd=" ".join(seg))
        results.append(parsed)
    return results


def _parse_single_command(tokens: list[str], *, raw_cmd: str) -> ParsedInstallCommand:
    idx = 0
    while idx < len(tokens) and _ENV_ASSIGN_RE.match(tokens[idx]):
        idx += 1
    if idx >= len(tokens):
        return ParsedInstallCommand(False, None, None)

    # Optional `sudo` or `env` wrapper
    while idx < len(tokens) and _bin_name(tokens[idx]) in {"sudo", "env"}:
        idx += 1
        while idx < len(tokens) and _ENV_ASSIGN_RE.match(tokens[idx]):
            idx += 1
    if idx >= len(tokens):
        return ParsedInstallCommand(False, None, None)

    cmd_name = _bin_name(tokens[idx])
    rest = tokens[idx + 1 :]

    ecosystem: Ecosystem | None = None
    manager: str | None = None
    arg_start = 0

    if _PIP_NAME_RE.match(cmd_name):
        if rest and rest[0] == "install":
            ecosystem = Ecosystem.PYPI
            manager = f"{cmd_name} install"
            arg_start = 1
    elif _PYTHON_NAME_RE.match(cmd_name):
        if len(rest) >= 3 and rest[0] == "-m" and _PIP_NAME_RE.match(rest[1]) and rest[2] == "install":
            ecosystem = Ecosystem.PYPI
            manager = f"{cmd_name} -m {rest[1]} install"
            arg_start = 3
    elif cmd_name == "uv":
        if len(rest) >= 2 and rest[0] == "pip" and rest[1] == "install":
            ecosystem = Ecosystem.PYPI
            manager = "uv pip install"
            arg_start = 2
        elif rest and rest[0] == "add":
            ecosystem = Ecosystem.PYPI
            manager = "uv add"
            arg_start = 1
    elif cmd_name == "poetry":
        if rest and rest[0] == "add":
            ecosystem = Ecosystem.PYPI
            manager = "poetry add"
            arg_start = 1
    elif cmd_name == "pipx":
        if rest and rest[0] == "install":
            ecosystem = Ecosystem.PYPI
            manager = "pipx install"
            arg_start = 1
    elif cmd_name == "npm":
        if rest and rest[0] in {"install", "i", "add"}:
            ecosystem = Ecosystem.NPM
            manager = f"npm {rest[0]}"
            arg_start = 1
    elif cmd_name == "yarn":
        if rest and rest[0] == "add":
            ecosystem = Ecosystem.NPM
            manager = "yarn add"
            arg_start = 1
    elif cmd_name in {"pnpm", "bun"}:
        if rest and rest[0] in {"add", "install", "i"}:
            ecosystem = Ecosystem.NPM
            manager = f"{cmd_name} {rest[0]}"
            arg_start = 1

    if ecosystem is None:
        return ParsedInstallCommand(False, None, None)

    value_flags = _PYPI_VALUE_FLAGS if ecosystem == Ecosystem.PYPI else _NPM_VALUE_FLAGS
    parse_spec = parse_pypi_spec if ecosystem == Ecosystem.PYPI else parse_npm_spec

    packages: list[DependencySpec] = []
    skipped: list[str] = []
    seen: set[str] = set()

    args = rest[arg_start:]
    i = 0
    while i < len(args):
        tok = args[i]
        if tok == "--":
            i += 1
            continue
        if tok.startswith("-"):
            # Handle attached short flags like -rrequirements.txt or -erepo
            if ecosystem == Ecosystem.PYPI and len(tok) > 2 and tok[:2] in {"-r", "-c", "-e", "-i", "-f", "-t"}:
                skipped.append(tok)
                i += 1
                continue
            if "=" not in tok and tok in value_flags and i + 1 < len(args):
                skipped.append(f"{tok} {args[i + 1]}")
                i += 2
                continue
            i += 1
            continue

        if is_url_or_local_path(tok):
            skipped.append(tok)
            i += 1
            continue

        pkg = parse_spec(tok)
        if pkg is None:
            skipped.append(tok)
        elif pkg.lower() not in seen:
            seen.add(pkg.lower())
            packages.append(
                DependencySpec(
                    raw=tok,
                    package=pkg,
                    ecosystem=ecosystem,
                    source=raw_cmd,
                )
            )
        i += 1

    return ParsedInstallCommand(
        is_install_command=True,
        ecosystem=ecosystem,
        manager=manager,
        packages=tuple(packages),
        skipped=tuple(skipped),
    )


def parse_requirements_txt(path: Path) -> list[DependencySpec]:
    """Parse a requirements.txt file into PyPI DependencySpec entries."""
    lines = path.read_text(encoding="utf-8").splitlines()
    joined_lines: list[tuple[int, str]] = []
    buffer = ""
    start_line = 1
    for lineno, raw_line in enumerate(lines, start=1):
        stripped = raw_line.rstrip()
        if not buffer:
            start_line = lineno
        if stripped.endswith("\\"):
            buffer += stripped[:-1] + " "
        else:
            joined_lines.append((start_line, buffer + stripped))
            buffer = ""
    if buffer:
        joined_lines.append((start_line, buffer))

    specs: list[DependencySpec] = []
    seen: set[str] = set()
    for lineno, line in joined_lines:
        # Strip inline comments preceded by whitespace or at line start.
        clean = re.sub(r"(?:^|\s+)#.*$", "", line).strip()
        if not clean:
            continue
        if clean.startswith("-"):
            continue
        pkg = parse_pypi_spec(clean)
        if pkg and pkg.lower() not in seen:
            seen.add(pkg.lower())
            specs.append(
                DependencySpec(
                    raw=clean,
                    package=pkg,
                    ecosystem=Ecosystem.PYPI,
                    source=f"{path}:{lineno}",
                )
            )
    return specs


def parse_package_json(path: Path) -> list[DependencySpec]:
    """Parse dependencies and devDependencies from a package.json file."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return []

    specs: list[DependencySpec] = []
    seen: set[str] = set()
    for section in ("dependencies", "devDependencies"):
        deps = data.get(section)
        if not isinstance(deps, dict):
            continue
        for pkg_name, ver_spec in deps.items():
            if not isinstance(pkg_name, str) or not isinstance(ver_spec, str):
                continue
            ver_trimmed = ver_spec.strip()
            if is_url_or_local_path(ver_trimmed):
                continue
            if ver_trimmed.startswith("npm:"):
                parsed = parse_npm_spec(ver_trimmed)
            else:
                parsed = parse_npm_spec(pkg_name)
            if parsed and parsed.lower() not in seen:
                seen.add(parsed.lower())
                specs.append(
                    DependencySpec(
                        raw=f"{pkg_name}@{ver_spec}",
                        package=parsed,
                        ecosystem=Ecosystem.NPM,
                        source=f"{path} ({section})",
                    )
                )
    return specs


def parse_pyproject_toml(path: Path) -> list[DependencySpec]:
    """Parse dependencies from PEP 621, PEP 735, and Poetry sections of pyproject.toml."""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return []

    specs: list[DependencySpec] = []
    seen: set[str] = set()

    def _add_pep508(entries: object, section_label: str) -> None:
        if not isinstance(entries, list):
            return
        for item in entries:
            if not isinstance(item, str):
                continue
            pkg = parse_pypi_spec(item)
            if pkg and pkg.lower() not in seen:
                seen.add(pkg.lower())
                specs.append(
                    DependencySpec(
                        raw=item,
                        package=pkg,
                        ecosystem=Ecosystem.PYPI,
                        source=f"{path} ({section_label})",
                    )
                )

    project = data.get("project")
    if isinstance(project, dict):
        _add_pep508(project.get("dependencies"), "project.dependencies")
        opt = project.get("optional-dependencies")
        if isinstance(opt, dict):
            for group_name, group_deps in opt.items():
                _add_pep508(group_deps, f"project.optional-dependencies.{group_name}")

    dep_groups = data.get("dependency-groups")
    if isinstance(dep_groups, dict):
        for group_name, group_deps in dep_groups.items():
            _add_pep508(group_deps, f"dependency-groups.{group_name}")

    poetry = data.get("tool", {}).get("poetry") if isinstance(data.get("tool"), dict) else None
    if isinstance(poetry, dict):
        _add_poetry_dict(poetry.get("dependencies"), "tool.poetry.dependencies", path, specs, seen)
        _add_poetry_dict(
            poetry.get("dev-dependencies"), "tool.poetry.dev-dependencies", path, specs, seen
        )
        groups = poetry.get("group")
        if isinstance(groups, dict):
            for group_name, group_body in groups.items():
                if isinstance(group_body, dict):
                    _add_poetry_dict(
                        group_body.get("dependencies"),
                        f"tool.poetry.group.{group_name}.dependencies",
                        path,
                        specs,
                        seen,
                    )

    return specs


def _add_poetry_dict(
    deps: object,
    section_label: str,
    path: Path,
    specs: list[DependencySpec],
    seen: set[str],
) -> None:
    if not isinstance(deps, dict):
        return
    for name, value in deps.items():
        if not isinstance(name, str) or name.lower() == "python":
            continue
        if isinstance(value, dict) and any(k in value for k in ("path", "git", "url")):
            continue
        pkg = parse_pypi_spec(name)
        if pkg and pkg.lower() not in seen:
            seen.add(pkg.lower())
            specs.append(
                DependencySpec(
                    raw=f"{name}={value!r}",
                    package=pkg,
                    ecosystem=Ecosystem.PYPI,
                    source=f"{path} ({section_label})",
                )
            )


def discover_and_parse_manifests(target: Path) -> tuple[list[Path], list[DependencySpec]]:
    """Discover dependency manifests at ``target`` (file or directory) and parse all dependencies."""
    if target.is_file():
        files = [target]
    elif target.is_dir():
        files = []
        for name in ("requirements.txt", "package.json", "pyproject.toml"):
            candidate = target / name
            if candidate.is_file():
                files.append(candidate)
        # Also pick up requirements-*.txt or requirements/*.txt if present
        for extra in sorted(target.glob("requirements-*.txt")):
            if extra.is_file() and extra not in files:
                files.append(extra)
        req_dir = target / "requirements"
        if req_dir.is_dir():
            for extra in sorted(req_dir.glob("*.txt")):
                if extra.is_file() and extra not in files:
                    files.append(extra)
    else:
        raise FileNotFoundError(f"Path not found: {target}")

    all_specs: list[DependencySpec] = []
    for file_path in files:
        fname = file_path.name.lower()
        if fname == "package.json":
            all_specs.extend(parse_package_json(file_path))
        elif fname == "pyproject.toml":
            all_specs.extend(parse_pyproject_toml(file_path))
        elif fname.endswith(".txt"):
            all_specs.extend(parse_requirements_txt(file_path))
        else:
            raise ValueError(f"Unsupported manifest file: {file_path}")
    return files, all_specs
