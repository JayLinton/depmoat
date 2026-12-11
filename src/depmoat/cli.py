"""Command-line interface for DepMoat."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from depmoat import __version__
from depmoat.allowlist import Allowlist, load_allowlist
from depmoat.evaluator import evaluate_package
from depmoat.models import CheckResult, Ecosystem, Verdict
from depmoat.parser import (
    DependencySpec,
    discover_and_parse_manifests,
    parse_install_command,
    parse_npm_spec,
    parse_pypi_spec,
)
from depmoat.registry import LiveRegistryClient, RegistryClient


def _supports_color(stream: object) -> bool:
    if os.environ.get("NO_COLOR"):
        return False
    isatty = getattr(stream, "isatty", None)
    return bool(isatty and isatty())


def _colorize(text: str, verdict: Verdict, *, color: bool) -> str:
    if not color:
        return text
    codes = {
        Verdict.PASS: "\033[32m",   # green
        Verdict.WARN: "\033[33m",   # yellow
        Verdict.BLOCK: "\033[31m",  # red
    }
    reset = "\033[0m"
    return f"{codes[verdict]}{text}{reset}"


def _format_badge(verdict: Verdict, *, color: bool) -> str:
    return _colorize(f"[{verdict.value}]", verdict, color=color)


def format_result_text(result: CheckResult, *, color: bool = False) -> str:
    """Render a single CheckResult into human- and agent-readable lines."""
    lines: list[str] = []
    badge = _format_badge(result.verdict, color=color)
    header = f"{badge} {result.package} ({result.ecosystem.value})"
    if result.source:
        header += f"  [{result.source}]"
    lines.append(header)

    for reason in result.reasons:
        lines.append(f"  - [{reason.code}] {reason.message}")
        evidence_summary = _format_evidence(reason.evidence)
        if evidence_summary:
            lines.append(f"    evidence: {evidence_summary}")

    if result.suggestions:
        joined = ", ".join(result.suggestions)
        lines.append(f"  -> Did you mean: {joined}?")
    return "\n".join(lines)


def _format_evidence(evidence: dict) -> str:
    if not evidence:
        return ""
    parts: list[str] = []
    for key, value in evidence.items():
        if value is None or value == [] or value == {}:
            continue
        if key in {"suggestions", "matches"}:
            continue
        if isinstance(value, list):
            parts.append(f"{key}={','.join(str(v) for v in value)}")
        else:
            parts.append(f"{key}={value}")
    return ", ".join(parts)


def _build_registry(no_cache: bool, offline: bool, registry: RegistryClient | None) -> RegistryClient:
    if registry is not None:
        return registry
    return LiveRegistryClient(use_cache=not no_cache, offline=offline)


def _load_allowlist_safe(allowlist_path: str | None, cwd: Path | None = None) -> Allowlist:
    path = Path(allowlist_path) if allowlist_path else None
    return load_allowlist(path=path, cwd=cwd)


def _add_common_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", action="store_true", help="Output machine-readable JSON.")
    parser.add_argument("--no-cache", action="store_true", help="Bypass the local 24h metadata cache.")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Do not make network requests; rely on built-in popular lists and local cache.",
    )
    parser.add_argument(
        "--allowlist",
        default=None,
        help="Path to allowlist file (.depmoat.json, .depmoat.toml, or pyproject.toml).",
    )


def _run_check(args: argparse.Namespace, registry: RegistryClient | None) -> int:
    ecosystem = Ecosystem.parse(args.ecosystem)
    if ecosystem == Ecosystem.PYPI:
        pkg_name = parse_pypi_spec(args.package) or args.package.strip()
    else:
        pkg_name = parse_npm_spec(args.package) or args.package.strip()

    try:
        allowlist = _load_allowlist_safe(args.allowlist)
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error loading allowlist: {exc}", file=sys.stderr)
        return 2

    client = _build_registry(args.no_cache, args.offline, registry)
    now = datetime.now(timezone.utc)
    result = evaluate_package(pkg_name, ecosystem, client, allowlist=allowlist, now=now)

    if args.json:
        print(json.dumps(result.to_dict(now=now), indent=2, ensure_ascii=False))
    else:
        color = _supports_color(sys.stdout)
        print(format_result_text(result, color=color))

    if result.verdict == Verdict.BLOCK:
        return 2
    if result.verdict == Verdict.WARN and not args.allow_warn:
        return 1
    return 0


def _run_scan(args: argparse.Namespace, registry: RegistryClient | None) -> int:
    target = Path(args.path)
    cwd_for_allowlist = target if target.is_dir() else target.parent
    try:
        allowlist = _load_allowlist_safe(args.allowlist, cwd=cwd_for_allowlist)
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error loading allowlist: {exc}", file=sys.stderr)
        return 2

    try:
        files, specs = discover_and_parse_manifests(target)
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        print(f"Error scanning {target}: {exc}", file=sys.stderr)
        return 2

    client = _build_registry(args.no_cache, args.offline, registry)
    now = datetime.now(timezone.utc)
    results: list[CheckResult] = [
        evaluate_package(
            spec.package,
            spec.ecosystem,
            client,
            allowlist=allowlist,
            now=now,
            source=spec.source,
        )
        for spec in specs
    ]

    counts = {
        Verdict.PASS: sum(1 for r in results if r.verdict == Verdict.PASS),
        Verdict.WARN: sum(1 for r in results if r.verdict == Verdict.WARN),
        Verdict.BLOCK: sum(1 for r in results if r.verdict == Verdict.BLOCK),
    }

    if args.json:
        payload = {
            "target": str(target),
            "files": [str(f) for f in files],
            "summary": {
                "total": len(results),
                "pass": counts[Verdict.PASS],
                "warn": counts[Verdict.WARN],
                "block": counts[Verdict.BLOCK],
            },
            "results": [r.to_dict(now=now) for r in results],
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        color = _supports_color(sys.stdout)
        if not files:
            print(f"No supported dependency files found in {target}.")
            return 0
        print(f"Scanned {len(files)} file(s), {len(results)} package(s):")
        for result in results:
            print(format_result_text(result, color=color))
        print(
            f"\nSummary: {counts[Verdict.PASS]} PASS, "
            f"{counts[Verdict.WARN]} WARN, {counts[Verdict.BLOCK]} BLOCK"
        )

    if counts[Verdict.BLOCK] > 0:
        return 2
    if counts[Verdict.WARN] > 0 and args.fail_on_warn:
        return 1
    return 0


def _run_guard(raw_args: Sequence[str], registry: RegistryClient | None) -> int:
    guard_parser = argparse.ArgumentParser(prog="depmoat guard")
    guard_parser.add_argument(
        "--exec",
        dest="execute",
        action="store_true",
        help="Execute the wrapped command if all checks pass (or only WARN with --allow-warn).",
    )
    guard_parser.add_argument(
        "--allow-warn",
        action="store_true",
        help="Allow execution/exit-0 when warnings are present (BLOCK still fails).",
    )
    _add_common_flags(guard_parser)

    if "--" in raw_args:
        sep_idx = list(raw_args).index("--")
        own_args = list(raw_args[:sep_idx])
        cmd_tokens = list(raw_args[sep_idx + 1 :])
        args = guard_parser.parse_args(own_args)
    else:
        guard_parser.add_argument("command", nargs=argparse.REMAINDER)
        args = guard_parser.parse_args(list(raw_args))
        cmd_tokens = list(args.command)

    if not cmd_tokens:
        print("Error: no command provided to guard (expected `depmoat guard -- <command>`).", file=sys.stderr)
        return 2

    try:
        allowlist = _load_allowlist_safe(args.allowlist)
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error loading allowlist: {exc}", file=sys.stderr)
        return 2

    parsed_segments = parse_install_command(cmd_tokens)
    install_segments = [seg for seg in parsed_segments if seg.is_install_command]
    all_specs: list[DependencySpec] = []
    skipped_items: list[str] = []
    for seg in install_segments:
        all_specs.extend(seg.packages)
        skipped_items.extend(seg.skipped)

    client = _build_registry(args.no_cache, args.offline, registry)
    now = datetime.now(timezone.utc)
    results = [
        evaluate_package(
            spec.package,
            spec.ecosystem,
            client,
            allowlist=allowlist,
            now=now,
            source=spec.source,
        )
        for spec in all_specs
    ]

    overall = Verdict.max(*(r.verdict for r in results)) if results else Verdict.PASS
    should_execute = False
    if overall == Verdict.PASS:
        should_execute = args.execute
    elif overall == Verdict.WARN and args.allow_warn:
        should_execute = args.execute

    if args.json:
        payload = {
            "command": cmd_tokens,
            "is_install_command": bool(install_segments),
            "managers": [seg.manager for seg in install_segments if seg.manager],
            "skipped": skipped_items,
            "verdict": overall.value,
            "allowed": overall == Verdict.PASS or (overall == Verdict.WARN and args.allow_warn),
            "executed": False,
            "results": [r.to_dict(now=now) for r in results],
        }
        if should_execute:
            proc = subprocess.run(cmd_tokens, check=False)
            payload["executed"] = True
            payload["exec_returncode"] = proc.returncode
            print(json.dumps(payload, indent=2, ensure_ascii=False))
            return proc.returncode
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        color = _supports_color(sys.stdout)
        if not install_segments:
            print("No supported package install command detected; nothing blocked.")
        elif not results:
            print("Install command has no positional registry packages to check (local/URL/-r refs skipped).")
        else:
            for result in results:
                print(format_result_text(result, color=color))
            if skipped_items:
                print(f"Skipped non-registry arguments: {', '.join(skipped_items)}")

        if overall == Verdict.BLOCK:
            sys.stdout.flush()
            print(
                "\nDepMoat BLOCKED installation due to high-risk package(s). Original command was NOT executed.",
                file=sys.stderr,
            )
            return 2

        if overall == Verdict.WARN and not args.allow_warn:
            sys.stdout.flush()
            print(
                "\nDepMoat halted installation due to warning(s). Re-run with --allow-warn to proceed.",
                file=sys.stderr,
            )
            return 1

        if should_execute:
            print(f"\nDepMoat passed. Executing: {' '.join(cmd_tokens)}")
            proc = subprocess.run(cmd_tokens, check=False)
            return proc.returncode
        if install_segments:
            print("\nDepMoat check passed (dry-run; pass --exec to run the command).")

    if overall == Verdict.BLOCK:
        return 2
    if overall == Verdict.WARN and not args.allow_warn:
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="depmoat",
        description="Pre-install firewall against AI-hallucinated packages (slopsquatting) and typosquatting.",
    )
    parser.add_argument("--version", action="version", version=f"depmoat {__version__}")
    subparsers = parser.add_subparsers(dest="subcommand", required=True)

    check_parser = subparsers.add_parser("check", help="Check a single package against a registry.")
    check_parser.add_argument("package", help="Package name (version/extras optional).")
    check_parser.add_argument(
        "--ecosystem",
        "-e",
        required=True,
        choices=["pypi", "npm"],
        help="Target package ecosystem.",
    )
    check_parser.add_argument(
        "--allow-warn",
        action="store_true",
        help="Exit 0 instead of 1 when the verdict is WARN.",
    )
    _add_common_flags(check_parser)

    scan_parser = subparsers.add_parser(
        "scan",
        help="Scan requirements.txt, package.json, and pyproject.toml files.",
    )
    scan_parser.add_argument(
        "path",
        nargs="?",
        default=".",
        help="File or directory to scan (default: current directory).",
    )
    scan_parser.add_argument(
        "--fail-on-warn",
        action="store_true",
        help="Exit non-zero (1) if any dependency produces WARN.",
    )
    _add_common_flags(scan_parser)

    subparsers.add_parser(
        "guard",
        help="Check an install command before running it: depmoat guard [--exec] -- <cmd>",
        add_help=False,
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    registry: RegistryClient | None = None,
) -> int:
    """CLI entry point."""
    arg_list = list(sys.argv[1:] if argv is None else argv)

    # Handle `depmoat guard ...` directly so `--` and wrapped flags aren't mangled.
    if arg_list and arg_list[0] == "guard":
        if len(arg_list) == 2 and arg_list[1] in {"-h", "--help"}:
            return _run_guard(["--help"], registry)
        return _run_guard(arg_list[1:], registry)

    parser = build_parser()
    args = parser.parse_args(arg_list)

    if args.subcommand == "check":
        return _run_check(args, registry)
    if args.subcommand == "scan":
        return _run_scan(args, registry)
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
