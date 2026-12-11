# DepMoat

> **A moat between your AI and fake packages.** — 在 AI 编程助手与虚假/投毒包之间筑起一道护城河。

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
# （待发布至 PyPI 后将切换为 `pipx install depmoat`。）
```

*English documentation: [README.md](README.md)*

---

## 为什么需要 DepMoat？（什么是 Slopsquatting？）

AI 编程助手经常编造看似合理的包名（例如 `fastapi-gpt-auth-helper`），或者写出细微拼写错误（例如 `reqeusts`、`expresss`）。攻击者会监控高频 AI 幻觉包名，抢先在 PyPI / npm 上注册并在 `setup.py` 或 `postinstall` 脚本中植入恶意代码。一旦执行 `pip install` 或 `npm install`，恶意脚本就会立即运行。

**DepMoat** 在包安装和 PR 合入之前拦截三类风险：
1. **注册表中不存在的包**（疑似 AI 幻觉包 / slopsquatting 目标）
2. **仿冒热门包的包**（与热门包编辑距离为 1–2 的 typosquatting）
3. **刚注册、低下载量或带安装脚本的可疑包**（npm `preinstall` / `install` / `postinstall`）

每条判定都会输出**可验证的证据数据**（注册天数、周下载量、编辑距离、脚本名称）以及 **“Did you mean?”** 修正建议，让人类开发者和 AI Agent 都能直接自我修正。

运行时**零第三方依赖**，仅使用 Python 3.11+ 标准库。

---

## 快速开始

从 GitHub 通过 `pipx` 安装（或在隔离虚拟环境中本地源码安装）：

```bash
pipx install git+https://github.com/JayLinton/depmoat.git
# （待发布至 PyPI 后将切换为 `pipx install depmoat`。）
```

立即运行三条核心拦截演示，或扫描仓库自带的 [`examples/`](examples/) 示例文件：

```bash
depmoat check fastapi-py --ecosystem pypi
depmoat check expresss --ecosystem npm
depmoat check requests --ecosystem pypi
depmoat scan examples/requirements.txt
```

本地源码运行：

```bash
git clone https://github.com/JayLinton/depmoat.git
cd depmoat
pip install -e ".[dev]"
depmoat scan examples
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

也支持结构化 JSON 输出：

```bash
depmoat check @types/node --ecosystem npm --json
```

通用参数（`check` / `scan` / `guard` 均支持）：
- `--json`：输出结构化 JSON，便于脚本或 Agent 解析
- `--no-cache`：跳过本地 24 小时元数据缓存
- `--offline`：完全离线模式，不发起任何网络请求（依赖内置热门名单与本地缓存）
- `--allowlist <path>`：指定自定义白名单文件

`check` 退出码：`0`（`PASS`）、`1`（`WARN`，加 `--allow-warn` 时为 `0`）、`2`（`BLOCK`）。

### 2. `scan` — 扫描依赖清单（适用于本地与 CI 门禁）

支持扫描 `requirements.txt`（含 `requirements-*.txt` / `requirements/*.txt`）、`package.json`（`dependencies` + `devDependencies`）以及 `pyproject.toml`（PEP 621、PEP 735 `[dependency-groups]`、Poetry）：

```bash
depmoat scan .
depmoat scan examples/package.json --json
depmoat scan . --fail-on-warn
```

`scan` 退出码：发现任意 `BLOCK` 返回 `2`；指定 `--fail-on-warn` 且存在 `WARN` 时返回 `1`；否则返回 `0`。

### 3. `guard` — 在执行 install 命令前进行拦截检查

支持 `pip`、`pip3`、`python -m pip`、`uv pip`、`uv add`、`poetry add`、`pipx` 与 `npm`、`yarn`、`pnpm`、`bun`。自动解析版本号、extras（如 `requests[security]`）、scoped 包（如 `@types/node`）和各类参数 flag，并跳过 URL、本地路径和 `-r` 文件引用。

```bash
# 仅做检查，不实际执行命令
depmoat guard -- pip install requests[security]==2.31.0

# 全部 PASS 时才真正执行原命令
depmoat guard --exec -- npm install @types/node@^20 zod

# 仅存在 WARN 时，需显式加 --allow-warn 才放行（BLOCK 仍强制拦截）
depmoat guard --exec --allow-warn -- npm install <pkg>
```

`guard` 退出码与行为：
- 存在 `BLOCK`：**不执行原命令**，退出码 `2`
- 只有 `WARN`（未加 `--allow-warn`）：**不执行原命令**，退出码 `1`
- 全部 `PASS`（或 `WARN` 且加了 `--allow-warn`）：加 `--exec` 时执行原命令并返回其退出码；不加 `--exec` 时仅报告检查结果并返回 `0`

---

## Claude Code Hook 与 GitHub Actions

### Claude Code `PreToolUse` Hook

[`hooks/claude_code_hook.py`](hooks/claude_code_hook.py) 从 `stdin` 读取 Claude Code 的 `PreToolUse` JSON。当检测到 `Bash` 工具试图执行含 `BLOCK` 风险包的安装命令时，脚本以退出码 `2` 阻断执行，并将拦截原因与修正建议写入 `stderr`，直接反馈给 Agent 进行自我修正。

在 `~/.claude/settings.json`（或项目 `.claude/settings.json`）中配置：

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

将 [`examples/depmoat-pr.yml`](examples/depmoat-pr.yml) 复制到仓库的 `.github/workflows/depmoat.yml`，即可在 Pull Request 修改 `requirements*.txt`、`package.json` 或 `pyproject.toml` 时自动运行 `depmoat scan`，命中 `BLOCK` 时使检查失败。

---

## 判定规则（完全公开、可解释）

DepMoat 不使用黑盒分数，所有判定均基于以下透明规则并附带原始证据（多条命中时取最高风险等级：`BLOCK > WARN > PASS`）：

| 规则条件 | 判定结果 | 是否支持离线 | 附带证据 |
| --- | --- | --- | --- |
| 命中本地白名单 | `PASS` | 是 | 白名单来源路径 |
| 命中内置热门包名单（PyPI 151 个、npm 182 个真实热门包） | `PASS` | 是 | 生态、规范化包名 |
| PyPI / npm 注册表中不存在 | `BLOCK` | 否 | `registry_exists=False`、最相近热门包建议 |
| 与热门包 Levenshtein 编辑距离为 `1`（且自身不在热门名单） | `BLOCK` | 是 | 最相近热门包、`edit_distance=1` |
| 与热门包 Levenshtein 编辑距离为 `2`（包名长度 >= 4） | `WARN` | 是 | 最相近热门包、`edit_distance=2` |
| 注册时间 `< 7` 天 | `BLOCK` | 否 | 注册天数 `age_days`、创建时间、周下载量 |
| 注册时间 `< 7` 天（npm）且周下载量 `>= 10,000` | `WARN` | 否 | 注册天数、周下载量、降级阈值 `10,000` |
| 注册时间 `< 30` 天且周下载量 `< 1,000` 或未知 | `WARN` | 否 | 注册天数、周下载量、低下载阈值 `1,000` |
| npm 最新版本包含 `preinstall` / `install` / `postinstall` 脚本 | `WARN` | 否 | 具体生命周期脚本名、版本号 |
| 离线缓存未命中 / 网络超时或降级 | `WARN` | 是 | `lookup_error` 或 `degraded_reason`、`network_degraded=True` |
| 其余已存在且较成熟、无安装脚本的包 | `PASS` | 否 | 注册天数、周下载量、是否命中缓存 |

### 白名单机制（处理新包误报与内部私有包）

在项目根目录创建 `.depmoat.json`、`.depmoat.toml`，或在 `pyproject.toml` 中配置 `[tool.depmoat]`：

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

## 隐私与网络说明

- **零遥测**：DepMoat **不收集**任何遥测数据、使用统计、崩溃日志或用户身份信息。
- **不上传用户数据**：仅向官方公共数据源（`pypi.org`、`pypistats.org`、`registry.npmjs.org`、`api.npmjs.org`、`api.deps.dev`）发起带超时的只读 `GET` 请求查询公开包元数据。
- **本地缓存**：查询结果缓存在本地（TTL 24 小时），可通过 `--no-cache` 跳过缓存，或通过 `--offline` 完全禁用网络请求。

---

## 局限性说明

DepMoat 是安装前的启发式防火墙，**不能替代**完整的供应链安全实践：
- **不能替代**锁文件（`package-lock.json`、`uv.lock`、`poetry.lock`）、哈希校验（`pip install --require-hashes`）、已知漏洞扫描（`pip-audit`、`npm audit`）以及人工代码审查。
- **可能误伤真正的新项目**：刚发布不久（< 7 天或 < 30 天）的合法新包会触发 `BLOCK` 或 `WARN`。核实作者与源码仓库后，可通过 `--allow-warn` 或项目白名单放行。
- **已存在老包被盗号**：若一个老牌包在多年后被攻击者劫持维护者账号，仅凭注册年龄无法识别，仍需结合锁文件与版本 diff 审查。
- **私有源**：不会自动查询私有 PyPI 镜像或私有 npm registry，建议将内部私有包加入项目白名单。

---

## Roadmap

- 支持直接扫描锁文件（`package-lock.json`、`pnpm-lock.yaml`、`uv.lock`、`poetry.lock`）
- 可选的源码仓库与发布标签 provenance 检查
- 支持 pre-commit hook 与 GitHub Code Scanning SARIF 输出
- 基于公开注册表统计定期可复现地更新内置热门包列表

---

## 参与贡献

欢迎提交 Issue 与 PR！请参阅 [CONTRIBUTING.md](CONTRIBUTING.md) 了解本地开发环境配置、离线测试方法与代码规范。

基于 [MIT License](LICENSE) 开源。
