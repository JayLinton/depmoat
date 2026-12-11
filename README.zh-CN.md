<div align="center">

# DepMoat

### A moat between your AI and fake packages.

AI 编程时代的“幻觉包防火墙”——在 `pip install` / `npm install` 真正执行前拦截 **AI 幻觉包（*slopsquatting*）**、**仿冒热门包（*typosquatting*）** 与 **高风险新注册依赖**。

[![PyPI version](https://img.shields.io/pypi/v/depmoat?color=blue&label=PyPI)](https://pypi.org/project/depmoat/)
[![Python versions](https://img.shields.io/pypi/pyversions/depmoat?label=Python)](https://pypi.org/project/depmoat/)
[![CI](https://github.com/JayLinton/depmoat/actions/workflows/ci.yml/badge.svg)](https://github.com/JayLinton/depmoat/actions/workflows/ci.yml)
[![Runtime Dependencies](https://img.shields.io/badge/runtime%20deps-0%20(stdlib%20only)-brightgreen)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

[快速开始](#快速开始) · [工作原理](#工作原理) · [三种用法](#三种核心用法) · [Claude Code Hook](#claude-code-pretooluse-hook) · [判定规则](#判定规则) · [English](README.md)

</div>

---

```bash
pipx install depmoat              # 隔离全局安装
uvx depmoat check <pkg> -e pypi   # 或免安装直接运行
```

```console
$ depmoat check fastapi-py --ecosystem pypi
[BLOCK] fastapi-py (pypi)
  - [NOT_FOUND_IN_REGISTRY] Package 'fastapi-py' does not exist on pypi (suspected AI-hallucinated package / slopsquatting risk).
    evidence: registry_exists=False, ecosystem=pypi
  -> Did you mean: fastapi?
```

---

## 为什么需要 DepMoat？

AI 编程助手经常编造看似合理的包名（例如 `fastapi-gpt-auth-helper`），或写出细微拼写错误（例如 `reqeusts`、`expresss`）。攻击者专门监控常见 LLM 幻觉包名，抢先在 PyPI / npm 上注册并塞入恶意 `setup.py` 或 `postinstall` 脚本——只要你运行一次安装命令，恶意代码就会立即执行，这种攻击被称为 **Slopsquatting**。

**DepMoat** 在包安装执行与 PR 合入之前提供一层可解释的安全护城河：

| 风险类别 | DepMoat 检查内容 | 处理动作 |
| --- | --- | --- |
| **AI 幻觉包（Slopsquatting）** | PyPI / npm 注册表中不存在（`404`） | `BLOCK` + `"Did you mean?"` 修正建议 |
| **仿冒热门包（Typosquatting）** | 与内置热门名单（PyPI 151 个、npm 182 个）编辑距离为 `1` 或 `2` | `BLOCK` / `WARN`（完全支持离线） |
| **可疑新包与安装脚本** | 注册 `< 7` 天（`BLOCK`）、`< 30` 天且低/未知下载量（`WARN`）、npm `preinstall`/`install`/`postinstall` 脚本（`WARN`） | `BLOCK` / `WARN` 并附带原始证据 |
| **运行时零依赖** | 仅使用 Python 3.11+ 标准库（`0` 第三方依赖），本地 24 小时缓存 + `--offline` 模式 | `pipx` / `uvx` 开箱即用 |

---

## 工作原理

```mermaid
flowchart LR
    A["AI Agent / 终端 / CI PR"] --> B["DepMoat 防火墙"]
    B --> C{"命中白名单或热门名单?"}
    C -- 是 --> P["PASS (离线放行)"]
    C -- 否 --> D["编辑距离检测 + 轻量注册表查询"]
    D --> E{"是否命中风险?"}
    E -- "404 / 距离=1 / <7天" --> BL["BLOCK (退出码 2 + 修正建议)"]
    E -- "距离=2 / 脚本 / 新包 / 网络降级" --> W["WARN (退出码 1，可配 --allow-warn)"]
    E -- 正常 --> OK["PASS (退出码 0 -> 允许执行)"]
```

DepMoat 不使用黑盒分数，所有判定都附带**原始证据**（注册天数、周下载量、编辑距离、脚本名称），既方便开发者人工判断，也能让 AI Agent 在下一轮直接自我修正包名。

---

## 快速开始

使用 `pipx` 进行隔离安装，或通过 `uvx` 免安装直接试用：

```bash
pipx install depmoat
```

使用 `uvx` 零安装体验：

```bash
uvx depmoat check fastapi-py --ecosystem pypi
uvx depmoat check expresss --ecosystem npm
uvx depmoat check requests --ecosystem pypi
```

直接扫描仓库自带的 [`examples/`](examples/) 示例清单（包含 `requirements.txt`、`package.json`、`pyproject.toml`）：

```bash
depmoat scan examples
```

**或者直接把这段 Prompt 发给你的 AI 编程助手**（Claude Code / Cursor / Codex 等），让它自动装好并启用防护：

```text
帮我安装 depmoat（优先 `pipx install depmoat`，或使用 `uvx depmoat`），先对当前仓库运行 `depmoat scan .` 检查现有依赖；后续安装任何 Python / npm 新包前，都先通过 `depmoat guard --exec -- <安装命令>` 校验。如果你在 Claude Code 中运行，也请帮我把 `hooks/claude_code_hook.py` 配置到 Bash 的 PreToolUse hook。
```

---

## 三种核心用法

### 1. `check` — 检查单个包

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
<summary>查看结构化 <code>--json</code> 输出示例</summary>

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

### 2. `scan` — 扫描依赖清单（本地与 CI 门禁）

自动发现并解析：
- `requirements.txt`（含 `requirements-*.txt`、`requirements/*.txt`）
- `package.json`（`dependencies` + `devDependencies`）
- `pyproject.toml`（PEP 621 `[project]`、PEP 735 `[dependency-groups]`、Poetry）

```bash
depmoat scan .
depmoat scan examples/package.json --json
depmoat scan . --fail-on-warn
```

<details>
<summary>查看 <code>depmoat scan examples/requirements.txt</code> 真实输出</summary>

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

### 3. `guard` — 在执行 install 命令前进行拦截

支持 `pip`、`pip3`、`python -m pip`、`uv pip`、`uv add`、`poetry add`、`pipx` 与 `npm`、`yarn`、`pnpm`、`bun`。自动解析版本号、extras（如 `requests[security]`）、scoped 包（如 `@types/node`）和各类参数 flag，并自动跳过 URL、本地路径和 `-r` 文件引用。

```bash
# 仅检查不执行（dry-run）
depmoat guard -- pip install requests[security]==2.31.0

# 全部 PASS 时才真正执行安装命令
depmoat guard --exec -- npm install @types/node@^20 zod

# 仅存在 WARN 时，显式加 --allow-warn 才放行（BLOCK 始终强制阻断）
depmoat guard --exec --allow-warn -- npm install <pkg>
```

多包混合安装时的完整拦截输出示例：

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

### 退出码与通用参数速查

| 子命令 | `PASS` | `WARN` | `BLOCK` | 常用参数 |
| --- | --- | --- | --- | --- |
| `check` | `0` | `1`（加 `--allow-warn` 为 `0`） | `2` | `--json` · `--no-cache` · `--offline` · `--allowlist <path>` |
| `scan` | `0` | `0`（加 `--fail-on-warn` 为 `1`） | `2` | `--json` · `--no-cache` · `--offline` · `--allowlist <path>` |
| `guard` | `0` | `1`（加 `--allow-warn` 为 `0`） | `2` | `--exec` · `--allow-warn` · `--json` · `--offline` · `--no-cache` |

---

## 集成指南

### Claude Code `PreToolUse` Hook

[`hooks/claude_code_hook.py`](hooks/claude_code_hook.py) 会在 `Bash` 命令执行前拦截包安装请求。如果命中 `BLOCK`，脚本以退出码 `2` 阻断并把原因与 `"Did you mean?"` 建议写到 `stderr`，让 Claude Code 能直接据此自我修正包名后重试。

配置到 `~/.claude/settings.json`（或项目 `.claude/settings.json`）：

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

### GitHub Actions PR 门禁

将 [`examples/depmoat-pr.yml`](examples/depmoat-pr.yml) 复制到仓库 `.github/workflows/depmoat.yml`，即可在 PR 修改 `requirements*.txt`、`package.json` 或 `pyproject.toml` 时自动运行 `depmoat scan`，发现 `BLOCK` 时阻断合并。

### 白名单配置（处理内部包与新包误报）

可在项目根目录创建 `.depmoat.json`、`.depmoat.toml`，或在 `pyproject.toml` 中配置 `[tool.depmoat.allowlist]`：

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

## 判定规则

所有判定规则公开透明，多条命中时取最高风险等级（`BLOCK > WARN > PASS`）：

| 规则条件 | 判定结果 | 是否支持离线 | 附带证据 |
| --- | --- | --- | --- |
| 命中本地白名单 | `PASS` | 是 | 白名单来源路径 |
| 命中内置热门包名单（PyPI 151 个、npm 182 个真实热门包） | `PASS` | 是 | 生态、规范化包名 |
| PyPI / npm 注册表中不存在 | `BLOCK` | 否 | `registry_exists=False`、最相近热门包建议 |
| 与热门包 Levenshtein 编辑距离为 `1`（最短名 `>= 3`） | `BLOCK` | 是 | 最相近热门包、`edit_distance=1` |
| 与热门包 Levenshtein 编辑距离为 `2`（最短名 `>= 4`） | `WARN` | 是 | 最相近热门包、`edit_distance=2` |
| 注册时间 `< 7` 天 | `BLOCK` | 否 | 注册天数 `age_days`、创建时间、周下载量 |
| 注册时间 `< 7` 天（npm）且周下载量 `>= 10,000` | `WARN` | 否 | 注册天数、周下载量、降级阈值 `10,000` |
| 注册时间 `< 30` 天且周下载量 `< 1,000` 或未知 | `WARN` | 否 | 注册天数、周下载量、低下载阈值 `1,000` |
| npm 最新版本包含 `preinstall` / `install` / `postinstall` 脚本 | `WARN` | 否 | 具体生命周期脚本名、版本号 |
| 离线缓存未命中 / 网络超时或接口限流降级 | `WARN` | 是 | `lookup_error` 或 `degraded_reason`、`network_degraded=True` |
| 其余已存在且较成熟、无安装脚本的包 | `PASS` | 否 | 注册天数、周下载量、是否命中缓存 |

---

## 隐私与网络说明

- **零遥测**：DepMoat **不收集**任何遥测数据、使用统计、崩溃日志或用户身份信息。
- **仅发起公开只读查询**：仅向 `pypi.org`、`pypistats.org`、`registry.npmjs.org`、`api.npmjs.org` 与 `api.deps.dev` 发起带超时的只读 `GET` 请求查询公开包元数据，不上传任何本地项目信息。
- **本地缓存**：查询结果缓存在本地（TTL 24 小时，位于 `~/.cache/depmoat` 或 `%LOCALAPPDATA%\depmoat\cache`），支持 `--offline` 离线运行与 `--no-cache` 跳过缓存。

---

## 局限性说明

DepMoat 是安装前的启发式防火墙，**不能替代**完整的供应链安全体系：
- **不能替代**锁文件（`package-lock.json`、`uv.lock`、`poetry.lock`）、哈希校验（`pip install --require-hashes`）、已知漏洞扫描（`pip-audit`、`npm audit`）与人工代码审查。
- **可能误伤真正的新项目**：发布不足 7 天或 30 天的合法新开源包会触发 `BLOCK` / `WARN`，核实仓库与作者后可通过 `--allow-warn` 或项目白名单放行。
- **老牌包账号被盗**：若长期存在的包在多年后被劫持发布恶意版本，仅靠注册时间无法识别，仍需结合锁文件 diff 与版本审查。
- **私有源**：不会自动查询私有 PyPI 镜像或私有 npm registry，建议将内部私有包加入本地白名单。

---

## Roadmap

- 支持直接扫描锁文件（`package-lock.json`、`pnpm-lock.yaml`、`uv.lock`、`poetry.lock`）
- 可选的源码仓库与发布标签 provenance 校验
- 支持 pre-commit hook 与 GitHub Code Scanning SARIF 输出
- 基于公开注册表统计可复现地定期刷新内置热门包列表

---

## 参与贡献与开源协议

欢迎提交 Issue 与 PR！本地开发与离线测试说明请参阅 [CONTRIBUTING.md](CONTRIBUTING.md)。  
基于 [MIT License](LICENSE) 开源。
