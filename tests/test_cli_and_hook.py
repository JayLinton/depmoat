"""Tests for CLI commands (check, scan, guard) and Claude Code PreToolUse hook."""

import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from hooks.claude_code_hook import process_hook_payload
from depmoat import cli
from depmoat.models import Ecosystem, PackageMetadata
from tests.conftest import FakeRegistryClient

NOW = datetime.now(timezone.utc)


def _make_registry() -> FakeRegistryClient:
    reg = FakeRegistryClient()
    # Clean non-popular package
    reg.add(
        PackageMetadata(
            name="bottle",
            ecosystem=Ecosystem.PYPI,
            exists=True,
            created_at=NOW - timedelta(days=3000),
            weekly_downloads=50000,
        )
    )
    # Warn package (npm install script)
    reg.add(
        PackageMetadata(
            name="custom-script-pkg",
            ecosystem=Ecosystem.NPM,
            exists=True,
            created_at=NOW - timedelta(days=400),
            weekly_downloads=12000,
            install_scripts=("postinstall",),
            latest_version="1.0.0",
        )
    )
    return reg


def test_check_cli_json_and_exit_codes(capsys) -> None:
    reg = _make_registry()

    rc_pass = cli.main(["check", "requests", "--ecosystem", "pypi", "--json"], registry=reg)
    assert rc_pass == 0
    out_pass = json.loads(capsys.readouterr().out)
    assert out_pass["verdict"] == "PASS"

    rc_warn = cli.main(["check", "custom-script-pkg", "--ecosystem", "npm", "--json"], registry=reg)
    assert rc_warn == 1
    out_warn = json.loads(capsys.readouterr().out)
    assert out_warn["verdict"] == "WARN"
    assert out_warn["reasons"][0]["code"] == "NPM_INSTALL_SCRIPTS"

    rc_block = cli.main(["check", "hallucinated-ai-pkg", "--ecosystem", "pypi"], registry=reg)
    assert rc_block == 2
    capsys.readouterr()


def test_scan_cli_on_examples_directory(capsys) -> None:
    reg = _make_registry()
    examples_dir = Path(__file__).resolve().parent.parent / "examples"
    rc = cli.main(["scan", str(examples_dir), "--json"], registry=reg)
    assert rc == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["pass"] == 3
    assert payload["summary"]["block"] == 6


def test_scan_cli_warn_behavior(tmp_path: Path, capsys) -> None:
    pkg_json = tmp_path / "package.json"
    pkg_json.write_text('{"dependencies": {"custom-script-pkg": "^1.0.0"}}', encoding="utf-8")
    reg = _make_registry()

    assert cli.main(["scan", str(pkg_json)], registry=reg) == 0
    capsys.readouterr()
    assert cli.main(["scan", str(pkg_json), "--fail-on-warn"], registry=reg) == 1
    capsys.readouterr()


def test_guard_cli_blocking_warning_and_exec(monkeypatch, capsys) -> None:
    reg = _make_registry()
    executed_cmds: list[list[str]] = []

    def fake_run(cmd, check=False):
        executed_cmds.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(cli.subprocess, "run", fake_run)

    # 1. BLOCK -> never executes, exit 2
    rc_block = cli.main(
        ["guard", "--exec", "--", "pip", "install", "requests", "reqeusts"],
        registry=reg,
    )
    assert rc_block == 2
    assert executed_cmds == []
    capsys.readouterr()

    # 2. WARN without --allow-warn -> never executes, exit 1
    rc_warn = cli.main(
        ["guard", "--exec", "--", "npm", "install", "custom-script-pkg"],
        registry=reg,
    )
    assert rc_warn == 1
    assert executed_cmds == []
    capsys.readouterr()

    # 3. WARN with --allow-warn (no --exec) -> exit 0, dry-run (not executed)
    rc_warn_dry = cli.main(
        ["guard", "--allow-warn", "--", "npm", "install", "custom-script-pkg"],
        registry=reg,
    )
    assert rc_warn_dry == 0
    assert executed_cmds == []
    capsys.readouterr()

    # 4. WARN with --allow-warn --exec -> executes
    rc_warn_exec = cli.main(
        ["guard", "--allow-warn", "--exec", "--", "npm", "install", "custom-script-pkg"],
        registry=reg,
    )
    assert rc_warn_exec == 0
    assert executed_cmds == [["npm", "install", "custom-script-pkg"]]
    capsys.readouterr()

    # 5. PASS without --exec -> dry-run, exit 0
    executed_cmds.clear()
    rc_pass_dry = cli.main(["guard", "--", "pip", "install", "requests"], registry=reg)
    assert rc_pass_dry == 0
    assert executed_cmds == []
    capsys.readouterr()

    # 6. PASS with --exec -> executes, exit 0
    rc_pass_exec = cli.main(
        ["guard", "--exec", "--", "pip", "install", "requests[security]==2.31.0"],
        registry=reg,
    )
    assert rc_pass_exec == 0
    assert executed_cmds == [["pip", "install", "requests[security]==2.31.0"]]


def test_claude_code_hook_blocks_and_allows() -> None:
    reg = _make_registry()

    # Non-Bash tool -> allow
    code, msg = process_hook_payload(
        {"tool_name": "Read", "tool_input": {"file_path": "README.md"}},
        registry=reg,
    )
    assert code == 0 and msg == ""

    # Non-install Bash command -> allow
    code, msg = process_hook_payload(
        {"tool_name": "Bash", "tool_input": {"command": "pytest -q"}},
        registry=reg,
    )
    assert code == 0 and msg == ""

    # Safe install -> allow
    code, msg = process_hook_payload(
        {"tool_name": "Bash", "tool_input": {"command": "pip install requests pydantic"}},
        registry=reg,
    )
    assert code == 0 and msg == ""

    # Hallucinated/typosquatted install -> block with exit 2 and suggestion on stderr
    code, msg = process_hook_payload(
        {"tool_name": "Bash", "tool_input": {"command": "pip install requests reqeusts"}},
        registry=reg,
    )
    assert code == 2
    assert "BLOCK" in msg
    assert "Did you mean: requests" in msg

    # Warn-only install -> allow (exit 0)
    code, msg = process_hook_payload(
        {"tool_name": "Bash", "tool_input": {"command": "npm install custom-script-pkg"}},
        registry=reg,
    )
    assert code == 0
