"""Tests for install command parsing and dependency manifest scanning."""

from pathlib import Path

from depmoat.models import Ecosystem
from depmoat.parser import (
    parse_install_command,
    parse_npm_spec,
    parse_package_json,
    parse_pypi_spec,
    parse_pyproject_toml,
    parse_requirements_txt,
)


def test_parse_pypi_and_npm_specs() -> None:
    assert parse_pypi_spec("requests[security,socks]>=2.31.0; python_version >= '3.11'") == "requests"
    assert parse_pypi_spec("https://example.com/pkg.whl") is None
    assert parse_pypi_spec("./local_pkg") is None
    assert parse_pypi_spec("git+https://github.com/org/repo.git") is None

    assert parse_npm_spec("@types/node@^20.11.0") == "@types/node"
    assert parse_npm_spec("express@4.19.2") == "express"
    assert parse_npm_spec("my-alias@npm:chalk@^5.0.0") == "chalk"
    assert parse_npm_spec("file:../local-pkg") is None
    assert parse_npm_spec("workspace:*") is None


def test_parse_pip_family_commands_with_flags_urls_and_extras() -> None:
    cmds = [
        "pip install requests[security]==2.31.0 -U --no-cache-dir -i https://pypi.org/simple",
        "pip3 install -r requirements.txt ./local.whl git+https://github.com/a/b.git pydantic>=2.0",
        "python -m pip install --target /tmp/deps httpx==0.27.0",
        "uv pip install fastapi[all] --index-url https://pypi.org/simple",
        "poetry add --group dev pytest>=8.0",
        "pipx install ruff",
    ]
    extracted = []
    for cmd in cmds:
        parsed = parse_install_command(cmd)
        assert len(parsed) == 1
        assert parsed[0].is_install_command
        assert parsed[0].ecosystem == Ecosystem.PYPI
        extracted.append([p.package for p in parsed[0].packages])

    assert extracted == [
        ["requests"],
        ["pydantic"],
        ["httpx"],
        ["fastapi"],
        ["pytest"],
        ["ruff"],
    ]


def test_parse_npm_family_commands_with_scoped_packages_and_flags() -> None:
    cmds = [
        "npm install --save-dev @types/node@^20.0.0 zod@3.22.0 --registry https://registry.npmjs.org",
        "npm i -g typescript@latest",
        "yarn add @anthropic-ai/sdk@0.20.0",
        "pnpm add --filter web lucide-react",
        "bun add hono ./local-tarball.tgz",
    ]
    extracted = []
    for cmd in cmds:
        parsed = parse_install_command(cmd)
        assert len(parsed) == 1
        assert parsed[0].is_install_command
        assert parsed[0].ecosystem == Ecosystem.NPM
        extracted.append([p.package for p in parsed[0].packages])

    assert extracted == [
        ["@types/node", "zod"],
        ["typescript"],
        ["@anthropic-ai/sdk"],
        ["lucide-react"],
        ["hono"],
    ]


def test_parse_compound_shell_command() -> None:
    parsed = parse_install_command("cd backend && pip install requests reqeusts && pytest")
    assert len(parsed) == 3
    assert not parsed[0].is_install_command
    assert parsed[1].is_install_command
    assert [p.package for p in parsed[1].packages] == ["requests", "reqeusts"]
    assert not parsed[2].is_install_command


def test_parse_requirements_txt(tmp_path: Path) -> None:
    req = tmp_path / "requirements.txt"
    req.write_text(
        "\n".join(
            [
                "# comment",
                "-r base.txt",
                "--extra-index-url https://example.com/simple",
                "requests[security]>=2.31.0  # inline comment",
                "fastapi==0.110.0; python_version >= '3.11'",
                "git+https://github.com/org/repo.git",
                "./local-package",
            ]
        ),
        encoding="utf-8",
    )
    specs = parse_requirements_txt(req)
    assert [(s.package, s.ecosystem) for s in specs] == [
        ("requests", Ecosystem.PYPI),
        ("fastapi", Ecosystem.PYPI),
    ]


def test_parse_package_json(tmp_path: Path) -> None:
    pkg_json = tmp_path / "package.json"
    pkg_json.write_text(
        """
        {
          "name": "demo",
          "dependencies": {
            "express": "^4.19.0",
            "local-lib": "file:../local-lib",
            "alias-chalk": "npm:chalk@^5.3.0"
          },
          "devDependencies": {
            "@types/node": "^20.11.0",
            "shared-ui": "workspace:*"
          }
        }
        """,
        encoding="utf-8",
    )
    specs = parse_package_json(pkg_json)
    assert [s.package for s in specs] == ["express", "chalk", "@types/node"]
    assert all(s.ecosystem == Ecosystem.NPM for s in specs)


def test_parse_pyproject_toml(tmp_path: Path) -> None:
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(
        """
[project]
name = "demo"
dependencies = [
  "pydantic>=2.0",
  "httpx[http2]>=0.27.0",
]

[project.optional-dependencies]
dev = ["pytest>=8.0"]

[tool.poetry.dependencies]
python = "^3.11"
click = "^8.1"
local-pkg = { path = "../local" }
""",
        encoding="utf-8",
    )
    specs = parse_pyproject_toml(pyproject)
    assert [s.package for s in specs] == ["pydantic", "httpx", "pytest", "click"]
