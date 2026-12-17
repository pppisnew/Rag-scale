---
name: retrieval-bench
description: Use when diagnosing, validating, running, or inspecting the retrieval-bench RAG evaluation pipeline via headless CLI (--json) or stdio MCP tools.
---

# retrieval-bench Agent Skill

## When to Use

- Checking environment readiness, package versions, and redacted API key status (`rb doctor --json` / `rb_doctor`).
- Initializing a clean workspace idempotently without overwriting existing user configs (`rb init --json` / `rb_init`).
- Running dataset AC checks (`rb verify --corpus / --chunks / --strict-manual / --synthetic --json`).
- Estimating cache hit rate and cost before running (`rb estimate --json` / `rb_estimate_run`).
- Launching experiments asynchronously (`rb run --async --no-publish --json` / `rb_start_experiment`), polling progress (`rb status` / `rb_get_status`), or cancelling (`rb cancel` / `rb_cancel_run`).
- Comparing runs and drilling into bad cases with automatic root-cause tags (`rb diff` / `rb_diff_runs`, `rb inspect` / `rb_inspect_badcase`).
- Verifying DoD compliance (`rb_verify_ac` / `rb_get_summary`).
- Starting the local Phase 2 Workbench UI (`rb serve --host 127.0.0.1 --port 8765`, or `--readonly`).

## Standard Workflow

1. Read `docs/AGENT_GUIDE.md` first for exit codes and safety rules.
2. Run `rb doctor --json` (or `rb_doctor`) to inspect Python `>= 3.12`, optional packages, and key state.
3. Run `rb init --json` (or `rb_init`) when bootstrapping an empty directory; never overwrite user-edited `configs/default.json` or `.env`.
4. For long benchmark runs, always use `rb run --config configs/default.json --async --json` (or `rb_start_experiment`) and poll `rb status --run-id <id> --json` (or `rb_get_status`) until `status` becomes `completed`, `failed`, or `failed_stale`.
5. Validate the finished run via `rb_verify_ac` and summarize metrics from `rb_get_summary`.

## Guardrails

- Never run blocking synchronous full benchmarks inside short-timeout tool calls when `--async` is appropriate.
- Never kill or restart host IDE/agent processes.
- Never print or persist raw API keys.
- Never report `|mean_diff| < 0.03` comparisons as "显著提升".
