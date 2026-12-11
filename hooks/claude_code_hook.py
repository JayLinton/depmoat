#!/usr/bin/env python3
"""Claude Code PreToolUse hook for DepMoat.

Reads hook JSON from stdin, inspects Bash tool commands for package installs,
blocks suspected AI-hallucinated or typosquatted packages with exit code 2,
and writes actionable feedback + suggestions to stderr so the agent can self-correct.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

# Allow running directly from a cloned repo without prior `pip install`.
_SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if _SRC_DIR.is_dir() and str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from depmoat.allowlist import load_allowlist  # noqa: E402
from depmoat.cli import format_result_text  # noqa: E402
from depmoat.evaluator import evaluate_package  # noqa: E402
from depmoat.models import CheckResult, Verdict  # noqa: E402
from depmoat.parser import parse_install_command  # noqa: E402
from depmoat.registry import LiveRegistryClient, RegistryClient  # noqa: E402


def process_hook_payload(
    payload: dict[str, Any],
    *,
    registry: RegistryClient | None = None,
    cwd: Path | None = None,
) -> tuple[int, str]:
    """Evaluate a Claude Code PreToolUse hook payload.

    Returns ``(exit_code, stderr_message)``.
    """
    tool_name = str(payload.get("tool_name", "")).strip().lower()
    if tool_name != "bash":
        return 0, ""

    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return 0, ""

    command = tool_input.get("command")
    if not isinstance(command, str) or not command.strip():
        return 0, ""

    segments = parse_install_command(command)
    install_segments = [seg for seg in segments if seg.is_install_command and seg.packages]
    if not install_segments:
        return 0, ""

    client = registry if registry is not None else LiveRegistryClient()
    allowlist = load_allowlist(cwd=cwd)

    blocked: list[CheckResult] = []
    for seg in install_segments:
        for spec in seg.packages:
            result = evaluate_package(
                spec.package,
                spec.ecosystem,
                client,
                allowlist=allowlist,
                source=spec.source,
            )
            if result.verdict == Verdict.BLOCK:
                blocked.append(result)

    if not blocked:
        return 0, ""

    lines = [
        "DepMoat BLOCKED this install command before execution:",
        "",
    ]
    for item in blocked:
        lines.append(format_result_text(item, color=False))
    lines.extend(
        [
            "",
            "Please verify the package name (see 'Did you mean' suggestions above) "
            "or remove the unverified dependency before retrying.",
        ]
    )
    return 2, "\n".join(lines)


def main() -> int:
    raw = sys.stdin.read().strip()
    if not raw:
        return 0
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return 0
    if not isinstance(payload, dict):
        return 0

    code, message = process_hook_payload(payload)
    if message:
        print(message, file=sys.stderr)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
