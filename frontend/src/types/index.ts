export type AgentStatus = "IDLE" | "RUNNING" | "PAUSED" | "PAUSED_AUTH" | "STOPPED" | "COMPLETED" | "ERROR";
export type ActionKind = "CLICK" | "TYPE" | "PRESS_KEY" | "WAIT" | "PAUSE_AUTH" | "STOP";

export interface SafeVisualElement {
  visual_id: string;
  safe_text: string;
  role: string;
  element_type?: string;
  label: string;
  filled: boolean;
  confidence: number;
}

export interface SafeAgentContext {
  goal: string;
  privacy: {
    raw_pii_included: false;
    masked_count: number;
    masked_categories: string[];
    raw_image_bytes_uploaded: 0;
  };
  elements: SafeVisualElement[];
  redaction_legend: string[];
}

export interface UIElement extends SafeVisualElement {
  text: string;
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface PlannerAction {
  kind: ActionKind;
  visual_id: string | null;
  value?: string | null;
  reason: string;
}

export interface RunMetrics {
  perception_ms: number;
  privacy_ms: number;
  planner_ms: number;
  verification_ms: number;
  capture_ms?: number;
  ocr_ms?: number;
  ui_detection_ms?: number;
  privacy_mask_ms?: number;
  planning_ms?: number;
  action_ms?: number;
  total_step_ms?: number;
  baseline_rss_mb?: number;
  peak_rss_mb?: number;
  inference_memory_delta_mb?: number;
  tracemalloc_peak_mb?: number;
  process_cpu_mean_percent?: number;
  process_cpu_peak_percent?: number;
  system_cpu_mean_percent?: number;
  system_cpu_peak_percent?: number;
  raw_image_bytes_uploaded: 0;
  raw_dom_bytes_uploaded?: 0;
  outbound_context_bytes?: number;
}

export interface AgentEvent {
  type: string;
  run_id: string;
  timestamp: number;
  status?: AgentStatus;
  step?: number;
  observation_id?: string;
  before_observation_id?: string;
  after_observation_id?: string;
  action?: PlannerAction;
  metrics?: RunMetrics;
  details: Record<string, unknown>;
  safe_context?: SafeAgentContext;
  planner_payload_json?: string;
  masked_screenshot?: string;
  elements?: UIElement[];
}

export interface BenchmarkResult {
  schema_version: 1;
  benchmark_id: string;
  created_at: string;
  environment: string;
  metrics: Record<string, number>;
  cases: Array<Record<string, unknown>>;
  details?: Record<string, unknown>;
}