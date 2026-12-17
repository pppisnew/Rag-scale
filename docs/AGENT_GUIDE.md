# Agent 接入与编排指南 (`docs/AGENT_GUIDE.md`)

本文档为外部 AI Agent（Cursor、Claude Code、Antigravity 等）接入 `retrieval-bench`（命令 `rb` / `rb-mcp`）提供确定性无头操作契约。

---

## 1. 环境探测与无破坏安装

1. **前置条件**：Python `>= 3.12`，推荐 `uv` 或标准 `venv`。
2. **安装依赖**（在仓库根目录执行，切勿重装或强杀宿主进程）：
   ```bash
   uv sync --extra nlp --extra adapters --extra dev
   ```
3. **零副作用体检**（只读，不修改任何文件或配置）：
   ```bash
   .venv/bin/rb doctor --json
   ```
   - 正常输出为单一 JSON 信封（`schema_version: "1.0"`、`status`、`code`、`data`、`warnings`、`trace_id`）。
   - 若返回 `code: "OK_OFFLINE_FALLBACK"`，表示未配置 `SILICONFLOW_API_KEY`，仍可安全执行离线占位全流程，且退出码为 `0`。

---

## 2. 环境变量与离线降级规则

所有环境变量**仅**由 `rb/config.py` 读取（支持 `.env` 文件与系统环境覆盖）：

| 变量名 | 用途 | 缺失时行为 |
|:--|:--|:--|
| `SILICONFLOW_API_KEY` | Embedding (`BAAI/bge-m3`) 与 Rerank (`BAAI/bge-reranker-v2-m3`) | 退出码仍为 `0`；`S1`/`S2` 切为确定性 SHA-256 占位向量，`S3` 标记 `N/A`，报告顶部输出警告 |
| `DEEPSEEK_API_KEY` | 合成口语 query（`rb synthesize`） | `rb synthesize` 不可用；主评测链路 `rb run` / `rb report` 可正常跳过或复用已有 `queries_synthetic.jsonl` |
| `EMBED_MODEL` / `RERANK_MODEL` / `GENERATE_MODEL` | 覆盖 `configs/*.json` 中的模型名 | 回退至配置文件声明 |
| `CACHE_DIR` | SQLite 缓存目录覆盖 | 默认 `~/.cache/retrieval-bench` |

---

## 3. 标准工作流状态机

外部 Agent 必须按以下确定性状态机编排，**严禁阻塞等待长耗时同步全量命令**：

```text
rb doctor --json
   └─(ok)─▶ rb init --json (幂等，不覆盖已有自定义配置)
               └─▶ rb verify --corpus / --chunks / --strict-manual / --synthetic --json
                      └─▶ rb run --config configs/default.json --async --json  (1秒内返回 run_id)
                             └─▶ 轮询 rb status --run-id <run_id> --json
                                    ├─ status == "running"      -> 间隔等待后继续轮询
                                    ├─ status == "failed_stale" -> 查看 error_code，直接重跑命中 cache.sqlite 续跑
                                    └─ status == "completed"    -> rb_verify_ac / rb_get_summary 验收并汇报
```

### 无头 CLI 与 stdio MCP 白名单对照表（12 工具）

MCP Server 启动命令：`rb-mcp`（或 `.venv/bin/python -m adapters.mcp.server`），采用 `stdio` 传输，暴露以下 12 个白名单工具（均返回与 CLI `--json` 同构的信封；诊断与控制工具额外附带 `summary_markdown`、`next_actions` 与 Web 看板 Deep-Link `dashboard_url`）：

| 能力 | CLI (`--json`) | stdio MCP 工具 | 说明 |
|:--|:--|:--|:--|
| 环境体检 | `rb doctor --json [--probe]` | `rb_doctor(config_path, probe, root)` | 零副作用探测依赖与密钥 |
| 幂等初始化 | `rb init --json` | `rb_init(root)` | 创建目录与模板，跳过已存在文件 |
| 原子分步 | `rb fetch/clean/chunk/verify/report --json` | `rb_run_step(step, config_path, root)` | 仅限白名单 5 步 |
| 运行前预估 | `rb estimate [--config] [--exp]` | `rb_estimate_run(config_path, exp, budgets, rerank_pool, fresh_latency, root)` | 只读统计缓存命中率、重排调用与费用 |
| 异步启动实验 | `rb run [--exp all\|e1\|e2\|e4\|e5] --async [--no-publish] --json` | `rb_start_experiment(config_path, pricing_path, root, fresh_latency, exp, budgets, rerank_pool, publish_top)` | 互斥保护，立即写 `state.json` 并返回 `run_id` |
| 非阻塞状态轮询 | `rb status --run-id <id> --json` | `rb_get_status(run_id, root)` | 含 PID 存活与心跳超时 `failed_stale` 自检 |
| 中止运行 | `rb cancel --run-id <id> --json` | `rb_cancel_run(run_id, root)` | 向后台 worker 发送 `SIGTERM` 并标记 `cancelled` |
| 历史快照列表 | `rb list --json` | `rb_list_runs(root)` | 列出全部快照并标记当前基线 |
| 跨运行对比 | `rb diff --run-a <a_id> --run-b <b_id> --json` | `rb_diff_runs(run_a, run_b, budget, k, root)` | 全局 ΔnDCG、胜/平/负统计与回退列表 |
| Bad Case 下钻 | `rb inspect --run-id <id> [--qid q01] --json` | `rb_inspect_badcase(run_id, qid, budget, strategy, root_cause, limit, root)` | 含自动根因归类与 Top-10 召回/缓存回放 |
| DoD / AC 验收 | `rb verify --json` + `scripts/selftest.py` | `rb_verify_ac(run_id, root)` | 校验产物、SHA-256 指纹、5 条局限与 DoD-6 |
| 结果摘要 | 读取 `out/runs/<run_id>/` | `rb_get_summary(run_id, root)` | 返回 E1/E2/E5、配对显著性与 manifest |

### MCP 客户端配置片段示例

```json
{
  "mcpServers": {
    "retrieval-bench": {
      "command": "/Users/pengchao/projects/rag-scale/.venv/bin/python",
      "args": ["-m", "adapters.mcp.server"]
    }
  }
}
```

---

## 4. 退出码与错误自愈决策树

| 退出码 | 错误码前缀 | 含义 | Agent 自愈动作 |
|:--:|:--|:--|:--|
| `0` | `OK` / `OK_OFFLINE_FALLBACK` | 执行成功（含无密钥降级） | 读取 `data` 继续；若含 `OK_OFFLINE_FALLBACK`，明确告知用户 S1/S2 为占位分数 |
| `2` | `ERR_CONFIG_*` | 配置缺失字段、未知字段或类型错误 | 读取报错信息中的精确字段路径修复 JSON 后重试 |
| `3` | `ERR_API_*` | 外部 API 超时、429 耗尽或连接重置 | 告知用户检查网络/密钥或移除密钥走离线验证，勿盲目高频死循环重试 |
| `4` | `ERR_VALIDATION_*` | 语料/分块/gold/AC 校验失败 | 向用户报告 `details.issues`，**终止**后续实验 |
| `5` | `ERR_STATE_*` | `run_id` 不存在、`ERR_STATE_BUSY`（已有运行中任务）或 `failed_stale` | 若 `BUSY` 可调用 `rb_list_runs`/`rb_cancel_run`；若 `failed_stale` 可重新触发命中缓存续跑 |

---

## 5. 安全铁律（严禁违反）

1. **严禁强杀或重启宿主进程**：不得调用 `kill`/`pkill` 关闭编辑器或外部 Agent 宿主进程。
2. **严禁覆盖用户自定义配置**：`rb init` 与任何自动化脚本不得覆写已存在的 `configs/default.json` 或 `.env`。
3. **严禁绕过白名单执行任意 shell**：MCP 通道仅暴露 7 个固定服务工具。
4. **严禁泄露或回显密钥**：所有日志、`trace.jsonl` 与汇报中只允许出现脱敏布尔值（`*_api_key_set`）。
5. **严禁在实验已冻结后篡改指标**：M5 之后仅允许只读看板、验收校验与文档修正。
