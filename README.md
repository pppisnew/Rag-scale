# retrieval-bench (`rb`)

> **在公开技术文档语料上，用一组控制变量实验，量化四种检索策略（S0 BM25 / S1 稠密 / S2 RRF 融合 / S3 重排）在三种分块粒度（256 / 512 / 1024）下的准确率、双口径延迟与理论/实付成本，产出一份可执行的选型决策表。**

- 核心检索、RRF、指标（去重首次命中增益）与配对 bootstrap 全部基于 **Python 3.12 标准库 + NumPy** 手写，无外部向量库或检索框架依赖。
- 当前状态：**MVP（M1–M6，`v1.0`）与 Phase 2 工程评测台已全部完成**，主基线实验数据已于 M5 冻结（`Run ID: 20261213T081458_77de01`），交付人机双通道：**React + ECharts 工程评测台（B 档交互 + SSE 实时日志 + 跨 Run Diff + Bad Case 缓存回放下钻，预编译 `dist/` 零 Node 运行）**、无头 CLI `--json` 与 **12 工具 stdio MCP Server**。

---

## 核心实测结论（`v0.5` / `v1.0` 冻结数据，`Run ID: 20261213T081458_77de01`）

- **主结论（512 档，`n=50` 手工集 / `n=25` 分层切片）**：
  - 在 **术语密集型提问**（`n=25`）上，零成本 `S0`（BM25）已达到 `nDCG@10 = 0.690118`，叠加 `S1` 稠密检索仅高出 `0.028555`（`0.718673`）。
  - 在 **口语化提问**（`n=25`）下，`S1` 将 `nDCG@10` 从 `S0` 的 `0.371743` 提升至 `0.505298`（全量 `e2e P95 = 661.173 ms`，理论千次成本 `0.0023 元`）；叠加 `S3` 重排可升至 `0.588646`。
  - 全量 `E1-512` 下，`S3 vs S2` 的 `nDCG@10` 均值差为 `0.106268`（95% CI `[0.042073, 0.173984]`，`p = 0.001000`，`n = 50`，`verdict = significant`），代价为 `e2e P95 = 1316.658 ms`、理论千次成本 `0.2874 元`。
- **假设检验**：**H1 证伪**（手工集三档 `S2 vs S1` 均落入 `equivalent` 且方向不一致）；**H2 成立**（512 档重排池在 `P50` 达峰 `0.708527` 后于 `P100` 回落至 `0.702139`，单位延迟性价比拐点在 `P10`）；**H3 成立**（术语类与口语类四策略排序翻转）。
- 核心报告与归档：[docs/report.md](docs/report.md) · [docs/decisions.md](docs/decisions.md) · [docs/releases/v1.0.md](docs/releases/v1.0.md) · [docs/releases/v2.0.md](docs/releases/v2.0.md)

---

## 快速开始（一条命令复现）

### 1. 环境准备

要求 **Python >= 3.12**，推荐使用 [`uv`](https://docs.astral.sh/uv/) 同步完整依赖（含核心、NLP 可选分词与只读看板/MCP 适配层）：

```bash
uv sync --extra nlp --extra adapters --extra dev
```

也可使用标准 `venv` + `pip`：

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[nlp,adapters,dev]"
```

### 2. 一条命令复现完整报告（含无密钥降级模式）

无需配置任何 API 密钥即可直接复现完整链路（离线占位模式下退出码仍为 `0`，报告顶部会自动标注占位警告，S3 标记为 `N/A`）：

```bash
.venv/bin/python -m rb.report --config configs/default.json
```

执行后会在 `out/runs/<run_id>/` 生成不可变快照，并原子同步至 `out/*.csv`、`out/manifest.json`、`out/figures/quality_latency_cost.svg` 与 `docs/report.md`。

### 3. 运行实网全量评测（可选）

如需调用真实 Embedding / Rerank / DeepSeek 模型，复制环境变量模板并填入密钥：

```bash
cp .env.example .env
# 在 .env 中填入 SILICONFLOW_API_KEY 与 DEEPSEEK_API_KEY
```

运行前可先执行只读环境体检（零副作用）：

```bash
.venv/bin/rb doctor --json
.venv/bin/python -m rb.report --config configs/default.json
```

---

## 人机双通道使用指南

### 人类通道：Phase 2 工程评测台（预编译前端，零 Node 运行依赖）

```bash
.venv/bin/rb serve --host 127.0.0.1 --port 8765
# 如需严格只读演示模式（禁用写接口，POST 返回 405）：
.venv/bin/rb serve --host 127.0.0.1 --port 8765 --readonly
```

浏览器打开 `http://127.0.0.1:8765`，提供 6 大视图（支持浅/深色切换）：
- **Overview**：KPI 卡片、H1–H3 假设判定、ECharts 交互式气泡图（点击气泡下钻）与 E1 主表。
- **Analysis**：E1/E5 配对 Bootstrap 置信区间森林图、E2 重排池双轴拐点图、E4 切片柱状图。
- **Compare (Diff)**：跨 Run 对比全局指标 Δ、胜/平/负分布条及逐条变化明细。
- **Bad Cases**：自动根因归类（`召回遗漏` / `重排掉分` / `RRF 拖累` / `排序靠后`）与 S0–S3 Top-10 召回下钻（旧 `v1.0` 快照自动从本地 SQLite 缓存零费回放）。
- **Runs & Logs**：快照管理、新建实验抽屉（含运行前缓存命中与费用预估）、SSE 实时进度/日志流与手动「设为基线」。
- **Docs & QA**：交互式使用引导（4 步快速上手、5 大视图导览、策略/指标速查与可复制 CLI 命令）与常见 QA（基于 `docs/qa.json` 与 `/api/v1/qa` 持久化读写，支持搜索、分类筛选、轻量 Markdown 渲染与抽屉式增删改，`--readonly` 自动只读）。

> 开发者若修改了 `web/src/`，在 `web/` 下执行 `npm install && npm run build` 即可重新生成 `adapters/web/dist/`。

### AI 通道：无头异步 CLI 与 12 工具 stdio MCP Server

- 面向外部 Agent 的完整接入契约、工具说明与错误自愈树请见 [docs/AGENT_GUIDE.md](docs/AGENT_GUIDE.md) 与 [skills/retrieval-bench/SKILL.md](skills/retrieval-bench/SKILL.md)。
- 预估、异步启动、状态轮询、对比与下钻：
  ```bash
  .venv/bin/rb estimate --config configs/default.json --json
  .venv/bin/rb run --config configs/default.json --exp all --async --no-publish --json
  .venv/bin/rb status --run-id <run_id> --json
  .venv/bin/rb diff --run-a <run_a> --run-b <run_b> --json
  .venv/bin/rb inspect --run-id <run_id> --qid q01 --json
  ```
- 启动 stdio MCP Server（暴露 12 个白名单工具，诊断/控制工具附带 `summary_markdown`、`next_actions` 与看板 Deep-Link `dashboard_url`）：
  ```bash
  .venv/bin/rb-mcp
  # 或 .venv/bin/python -m adapters.mcp.server
  ```

---

## 工程门禁与一键自检

```bash
.venv/bin/python scripts/selftest.py    # 串联 AST 门禁 + 交付物/快照 AC + 全量 pytest
.venv/bin/python scripts/arch_check.py  # 10 层单向依赖、env 隔离、单函数 <= 60 行 AST 检查
.venv/bin/ruff check .                  # 代码风格静态检查
```

数据集分步验收命令：

```bash
.venv/bin/rb verify --corpus --json
.venv/bin/rb verify --chunks --json
.venv/bin/rb verify --strict-manual --json
.venv/bin/rb verify --synthetic --json
```

---

## 仓库结构

```text
configs/       # 实验配置 (default.json, m05_sample.json) 与商业单价表 (pricing.json)
data/          # 35 篇语料、256/512/1024 三档分块、50 条手工集、113 条合成集与标注质检
rb/            # 核心引擎 (errors -> config -> clients -> corpus -> index -> retrieve -> eval -> report -> services)
adapters/      # 人机双通道适配层 (cli/, http/, web/, mcp/)
out/           # 不可变运行快照 (out/runs/<run_id>/) 及最新实验 CSV / manifest / SVG
docs/          # 主报告 (report.md)、决策表 (decisions.md)、Agent 指南 (AGENT_GUIDE.md) 与 releases/
skills/        # Agent Skill 描述文件 (retrieval-bench/SKILL.md)
tests/         # 单元测试、数据质检、热缓存回归与双通道契约测试
scripts/       # AST 门禁 (arch_check.py) 与一键全量自检 (selftest.py)
```
