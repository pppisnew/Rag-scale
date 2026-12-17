export interface HealthInfo {
  service: string;
  tier: string;
  readonly: boolean;
  baseline_run_id: string | null;
}

export interface RunEntry {
  run_id: string;
  status: string;
  offline_mode?: boolean;
  config_sha256_8?: string;
  created_at?: string;
  stage?: string;
  progress?: number;
  heartbeat_at?: string;
  exp?: string;
  is_baseline?: boolean;
}

export interface ConfigItem {
  name: string;
  path: string;
  budgets: number[];
  rerank_pool: number;
  models: { embed?: string; rerank?: string; generate?: string };
}

export interface MetricRow {
  experiment_id: string;
  strategy: string;
  chunk_budget: string;
  k: string;
  recall: string;
  mrr: string;
  ndcg: string;
  n: string;
  index_p50_ms: string;
  e2e_p50_ms: string;
  e2e_p95_ms: string;
  theory_cost_per_1k: string;
}

export interface E2Row {
  experiment_id: string;
  rerank_pool: string;
  chunk_budget: string;
  "ndcg@10": string;
  e2e_p95_ms: string;
  theory_cost_per_1k: string;
  n: string;
}

export interface StatRow {
  experiment_id: string;
  strategy_a: string;
  strategy_b: string;
  mean_diff: string;
  ci_low: string;
  ci_high: string;
  p_value: string;
  n: string;
  verdict: string;
}

export interface SliceRow {
  slice: string;
  strategy: string;
  chunk_budget: string;
  "ndcg@10": string;
  n: string;
}

export interface RunSummary {
  run_id: string;
  state: Record<string, unknown>;
  manifest: {
    offline_mode?: boolean;
    s3_degraded?: boolean;
    corpus_sha256_8?: string;
    queries_manual_sha256_8?: string;
    queries_synthetic_sha256_8?: string;
    config_sha256_8?: string;
    tokenizer?: string;
    segmenter?: string;
    os?: string;
    cpu?: string;
    models?: { embed?: string; rerank?: string; generate?: string };
  };
  e1_k10: MetricRow[];
  stats_e1: StatRow[];
  e2: E2Row[];
  e5_k10: MetricRow[];
  stats_e5: StatRow[];
  has_report: boolean;
  has_figure: boolean;
}

export interface RunEstimate {
  exp: string;
  budgets: number[];
  rerank_pool: number;
  offline_mode: boolean;
  embed_total: number;
  embed_cached: number;
  embed_missing: number;
  cache_hit_rate: number;
  rerank_requests_estimated: number;
  estimated_cost_cny: number;
  summary_markdown: string;
}

export interface DiffResult {
  run_a: string;
  run_b: string;
  budget: number;
  k: number;
  primary_strategy: string;
  manifest_diff: {
    config_changed: boolean;
    corpus_changed: boolean;
    models_a: Record<string, string>;
    models_b: Record<string, string>;
  };
  strategy_deltas: Array<{
    strategy: string;
    ndcg_a: number | null;
    ndcg_b: number | null;
    ndcg_delta: number | null;
    e2e_p95_a: number | null;
    e2e_p95_b: number | null;
    e2e_p95_delta_ms: number | null;
  }>;
  win_tie_loss: { wins: number; ties: number; losses: number };
  regressions: QueryDiffItem[];
  improvements: QueryDiffItem[];
  all_query_diffs: QueryDiffItem[];
  summary_markdown: string;
}

export interface QueryDiffItem {
  qid: string;
  strategy: string;
  query: string;
  style: string;
  category: string;
  ndcg_a: number;
  ndcg_b: number;
  delta: number;
}

export interface BadCaseItem {
  qid: string;
  query: string;
  gold: string[];
  category: string;
  lang: string;
  style: string;
  root_cause: string;
  target_ndcg10: number;
  scores: Record<string, { "recall@10": number; "mrr@10": number; "ndcg@10": number }>;
}

export interface BadCasesResult {
  run_id: string;
  budget: number;
  strategy: string;
  total: number;
  cause_counts: Record<string, number>;
  items: BadCaseItem[];
  summary_markdown: string;
}

export interface HitChunk {
  chunk_id: string;
  rank: number;
  score: number;
  matched_golds: number[];
  doc_id: string;
  title_path: string;
  text: string;
}

export interface QueryHitsDetail {
  run_id: string;
  qid: string;
  budget: number;
  source: string;
  root_cause: string;
  query: string;
  category: string;
  lang: string;
  style: string;
  gold: string[];
  scores: Record<string, { "recall@10": number; "mrr@10": number; "ndcg@10": number }>;
  strategies: Record<string, { available: boolean; reason?: string; hits: HitChunk[] }>;
  gold_chunks: Array<{
    chunk_id: string;
    doc_id: string;
    title_path: string;
    matched_golds: number[];
    text: string;
  }>;
  summary_markdown: string;
}

export type RouteTab = "overview" | "analysis" | "compare" | "badcases" | "runs" | "docs";

export interface HashRoute {
  tab: RouteTab;
  runId?: string;
  qid?: string;
  budget?: number;
  a?: string;
  b?: string;
  docSection?: "guide" | "qa";
}

export interface QaItem {
  id: string;
  question: string;
  answer: string;
  category: string;
  created_at: string;
  updated_at: string;
}

export interface QaListResponse {
  items: QaItem[];
  categories: string[];
}
