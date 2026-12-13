const state = {
  runId: null,
  summary: null,
  metrics: { e1: [], e2: [], e5: [] },
  stats: { e1: [], e5: [] },
  slices: [],
};

async function apiGet(path) {
  const res = await fetch(path);
  const body = await res.json();
  if (!res.ok || body.status !== "ok") {
    throw new Error(body?.data?.message || `Request failed: ${path}`);
  }
  return body.data;
}

function escapeHtml(val) {
  return String(val ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

function renderTable(el, headers, rows) {
  const thead = `<thead><tr>${headers.map((h) => `<th>${escapeHtml(h)}</th>`).join("")}</tr></thead>`;
  const tbody = rows.length
    ? rows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")
    : `<tr><td colspan="${headers.length}" class="muted">暂无数据</td></tr>`;
  el.innerHTML = `${thead}<tbody>${tbody}</tbody>`;
}

function renderHeaderKpis() {
  const m = state.summary.manifest || {};
  const st = state.summary.state || {};
  const badge = document.getElementById("statusBadge");
  badge.textContent = st.status || "unknown";
  badge.className = `badge ${st.status === "completed" ? "completed" : "warn"}`;

  const banner = document.getElementById("bannerArea");
  banner.innerHTML = m.offline_mode
    ? `<div class="banner">⚠️ 离线占位模式：当前快照未接入真实 API，S1/S2 数值仅用于链路验证，S3 标记为 N/A。</div>`
    : "";

  const kpis = [
    ["Run ID", state.runId],
    ["模型 (Embed / Rerank)", `${m.models?.embed || "-"} / ${m.models?.rerank || "-"}`],
    ["SHA-256 (语料 / 手工 / 配置)", `${m.corpus_sha256_8 || "-"} / ${m.queries_manual_sha256_8 || "-"} / ${m.config_sha256_8 || "-"}`],
    ["分词器 / Tokenizer", `${m.segmenter || "-"} / ${m.tokenizer || "-"}`],
  ];
  document.getElementById("kpiGrid").innerHTML = kpis
    .map(([label, val]) => `<div class="kpi-card"><div class="kpi-label">${escapeHtml(label)}</div><div class="kpi-value">${escapeHtml(val)}</div></div>`)
    .join("");
}

function renderE1() {
  const budget = document.getElementById("budgetFilter").value;
  const k = document.getElementById("kFilter").value;
  const rows = state.metrics.e1.filter(
    (r) => String(r.k) === k && (budget === "all" || String(r.chunk_budget) === budget)
  );
  renderTable(
    document.getElementById("e1Table"),
    ["实验ID", "策略", "分块", "n", "Recall", "MRR", "nDCG", "index P50(ms)", "e2e P95(ms)", "理论千次成本(元)"],
    rows.map((r) => [
      escapeHtml(r.experiment_id),
      escapeHtml(r.strategy),
      escapeHtml(r.chunk_budget),
      escapeHtml(r.n),
      escapeHtml(r.recall),
      escapeHtml(r.mrr),
      `<strong>${escapeHtml(r.ndcg)}</strong>`,
      escapeHtml(r.index_p50_ms),
      escapeHtml(r.e2e_p95_ms),
      escapeHtml(r.theory_cost_per_1k),
    ])
  );
}

function renderStatsAndE2() {
  const verdictCell = (v) => `<span class="badge ${escapeHtml(v)}">${escapeHtml(v)}</span>`;
  renderTable(
    document.getElementById("statsE1Table"),
    ["实验ID", "对比", "均值差", "95% 区间", "p 值", "n", "判定"],
    state.stats.e1.map((r) => [
      escapeHtml(r.experiment_id),
      `${escapeHtml(r.strategy_a)} vs ${escapeHtml(r.strategy_b)}`,
      escapeHtml(r.mean_diff),
      `[${escapeHtml(r.ci_low)}, ${escapeHtml(r.ci_high)}]`,
      escapeHtml(r.p_value),
      escapeHtml(r.n),
      verdictCell(r.verdict),
    ])
  );

  renderTable(
    document.getElementById("e2Table"),
    ["实验ID", "重排池", "nDCG@10", "e2e P95(ms)", "理论千次成本(元)", "n"],
    state.metrics.e2.map((r) => [
      escapeHtml(r.experiment_id),
      escapeHtml(r.rerank_pool),
      `<strong>${escapeHtml(r["ndcg@10"])}</strong>`,
      escapeHtml(r.e2e_p95_ms),
      escapeHtml(r.theory_cost_per_1k),
      escapeHtml(r.n),
    ])
  );

  renderTable(
    document.getElementById("e5Table"),
    ["实验ID", "策略", "n", "Recall@10", "nDCG@10"],
    state.metrics.e5
      .filter((r) => String(r.k) === "10")
      .map((r) => [escapeHtml(r.experiment_id), escapeHtml(r.strategy), escapeHtml(r.n), escapeHtml(r.recall), escapeHtml(r.ndcg)])
  );

  renderTable(
    document.getElementById("statsE5Table"),
    ["实验ID", "对比", "均值差", "95% 区间", "p 值", "n", "判定"],
    state.stats.e5.map((r) => [
      escapeHtml(r.experiment_id),
      `${escapeHtml(r.strategy_a)} vs ${escapeHtml(r.strategy_b)}`,
      escapeHtml(r.mean_diff),
      `[${escapeHtml(r.ci_low)}, ${escapeHtml(r.ci_high)}]`,
      escapeHtml(r.p_value),
      escapeHtml(r.n),
      verdictCell(r.verdict),
    ])
  );
}

function renderSlices() {
  const field = document.getElementById("sliceFieldFilter").value;
  const rows = state.slices.filter((r) => field === "all" || String(r.slice).startsWith(`${field}:`));
  renderTable(
    document.getElementById("slicesTable"),
    ["切片", "策略", "分块", "nDCG@10", "n"],
    rows.map((r) => [escapeHtml(r.slice), escapeHtml(r.strategy), escapeHtml(r.chunk_budget), escapeHtml(r["ndcg@10"]), escapeHtml(r.n)])
  );
}

async function loadQueries() {
  if (!state.runId) return;
  const params = new URLSearchParams({ limit: "100" });
  const s = document.getElementById("qStrategy").value;
  const b = document.getElementById("qBudget").value;
  const st = document.getElementById("qStyle").value;
  if (s) params.set("strategy", s);
  if (b) params.set("chunk_budget", b);
  if (st) params.set("style", st);
  const data = await apiGet(`/api/v1/runs/${encodeURIComponent(state.runId)}/queries?${params}`);
  document.getElementById("queryTotal").textContent = `匹配 ${data.total} 条记录（当前显示前 ${data.items.length} 条）`;
  renderTable(
    document.getElementById("queriesTable"),
    ["qid", "策略", "分块", "category", "lang", "style", "Recall@10", "MRR@10", "nDCG@10"],
    data.items.map((r) => [
      escapeHtml(r.qid), escapeHtml(r.strategy), escapeHtml(r.chunk_budget),
      escapeHtml(r.category), escapeHtml(r.lang), escapeHtml(r.style),
      escapeHtml(r["recall@10"]), escapeHtml(r["mrr@10"]), escapeHtml(r["ndcg@10"]),
    ])
  );
}

async function selectRun(runId) {
  state.runId = runId;
  const enc = encodeURIComponent(runId);
  const [summary, metrics, stats, slices] = await Promise.all([
    apiGet(`/api/v1/runs/${enc}/summary`),
    apiGet(`/api/v1/runs/${enc}/metrics`),
    apiGet(`/api/v1/runs/${enc}/stats`),
    apiGet(`/api/v1/runs/${enc}/slices`),
  ]);
  state.summary = summary;
  state.metrics = metrics;
  state.stats = stats;
  state.slices = slices.slices || [];
  renderHeaderKpis();
  renderE1();
  renderStatsAndE2();
  renderSlices();
  document.getElementById("figureBox").innerHTML = summary.has_figure
    ? `<img src="/api/v1/runs/${enc}/figures/quality_latency_cost.svg" alt="质量-延迟-成本气泡图" />`
    : `<p class="muted">当前快照暂无气泡图</p>`;
  await loadQueries();
}

async function bootstrap() {
  const data = await apiGet("/api/v1/runs");
  const select = document.getElementById("runSelect");
  const runs = data.runs || [];
  select.innerHTML = runs
    .map((r) => `<option value="${escapeHtml(r.run_id)}">${escapeHtml(r.run_id)} (${escapeHtml(r.status)})</option>`)
    .join("");
  select.addEventListener("change", (e) => selectRun(e.target.value));
  document.getElementById("budgetFilter").addEventListener("change", renderE1);
  document.getElementById("kFilter").addEventListener("change", renderE1);
  document.getElementById("sliceFieldFilter").addEventListener("change", renderSlices);
  ["qStrategy", "qBudget", "qStyle"].forEach((id) => document.getElementById(id).addEventListener("change", loadQueries));
  if (runs.length > 0) {
    await selectRun(runs[0].run_id);
  } else {
    document.getElementById("statusBadge").textContent = "无运行快照";
  }
}

bootstrap().catch((err) => {
  document.getElementById("bannerArea").innerHTML = `<div class="banner">加载失败：${escapeHtml(err.message)}</div>`;
});
