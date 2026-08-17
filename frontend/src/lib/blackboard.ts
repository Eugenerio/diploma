export type ArtifactKind =
  | "Thought"
  | "ToolCall" | "ToolResult"
  | "Draft" | "ConstraintExtraction"
  | "ModelSelection"
  | "Schedule" | "CrashResult" | "StochasticResult"
  | "WhatIf"
  | "Risk" | "RiskSummary" | "Proposal" | "Rebuttal" | "Concern"
  | "Decision" | "Reply" | "ApplyResult"
  | "Warning" | "Error" | "Message";

/**
 * Mirror of backend core/blackboard.py::TokenUsage — the token cost of the one
 * model call that produced an artefact.
 *
 * `output_tokens` ALREADY INCLUDES `reasoning_tokens`; the provider counts and
 * bills thinking tokens as output. Do not add them together.
 *
 * Every count is nullable and is null — never 0 — when the provider reported no
 * usage metadata for that call. `reported: false` marks exactly that case.
 * A retried call is one record: `attempts` is the number of provider
 * round-trips folded into it.
 */
export interface TokenUsage {
  agent: string;
  node?: string | null;
  model?: string | null;
  input_tokens?: number | null;
  output_tokens?: number | null;
  reasoning_tokens?: number | null;
  cached_input_tokens?: number | null;
  total_tokens?: number | null;
  round_kind: string;
  duration_ms: number;
  attempts: number;
  reported: boolean;
  /**
   * Money for this call, from backend/pricing.json. `null` — never 0 — when the
   * model has no configured price or the provider reported no tokens: "unknown"
   * and "free" are different claims.
   */
  cost?: number | null;
  currency?: string | null;
}

export interface Artifact<P = Record<string, unknown>> {
  step_id: string;
  agent: string;           // "planner" | "modeler" | "scheduler" | "quality" | "sprint_coach" | "explainer" | "apply_edits"
  kind: ArtifactKind;
  payload: P;
  triggered_by?: string | null;
  ts: number;
  elapsed_ms: number;
  usage?: TokenUsage | null;
}

// Typed payload accessors — each narrowing to the known shape for a given kind.
export interface ToolCallPayload { tool: string; args?: Record<string, unknown>; }
export interface ToolResultPayload { tool: string; result?: Record<string, unknown>; error?: string; }
export interface MessagePayload { text: string; }
export interface ErrorPayload { message: string; }
export interface ReplyPayload { text: string; provenance?: string | null; }
export interface WarningPayload { message: string; }
export interface ApplyResultPayload { applied: string[]; rejected: string[]; warnings: string[]; }

export interface RiskDeltaPayload {
  before_total?: number;
  after_total?: number;
  total_delta?: number;
  before_by_severity?: Record<string, number>;
  after_by_severity?: Record<string, number>;
  delta_by_severity?: Record<string, number>;
}

export interface WhatIfPayload {
  error?: string;
  matches?: string[];
  available_task_ids?: string[];
  task_id?: string;
  op?: string;
  payload?: Record<string, unknown>;
  before_project_duration?: number;
  after_project_duration?: number;
  duration_delta?: number;
  before_task_duration?: number;
  after_task_duration?: number;
  risk_delta?: RiskDeltaPayload;
  critical_changed?: boolean;
  before_critical_path?: string[];
  after_critical_path?: string[];
  tasks_changed?: string[];
  committed_schedule_mutated?: boolean;
}

export interface ModelSelectionPayload {
  kind: "cpm" | "rcpsp" | "crash" | "pert";
  why: string[];
  alternatives_considered: Array<{ kind: string; why_rejected: string }>;
}

export interface StochasticResultPayload {
  expected_project_duration: number;
  variance: number;
  std_dev: number;
  p_by_day: Record<string, number>;
  critical_path_expected: string[];
  distribution_samples?: number[] | null;
}

export interface PertEstimate {
  optimistic: number;
  most_likely: number;
  pessimistic: number;
}

export interface CrashResultPayload {
  original: number;
  optimized: number;
  crashed: Record<string, number>;
  cost: number;
}

// Narrowers: `Artifact<T>` is a structural type; these helpers cast the payload
// for readability at call sites. They're typed escape hatches — the runtime
// payload shape is defined by the backend (core.blackboard + per-agent posts).
export interface ConcernPayload {
  id: string;
  proposal_id: string;
  severity: "high" | "medium" | "low";
  rule: string;
  message: string;
  round: number;
}

export interface RebuttalPayload {
  id: string;
  concern_id: string;
  proposal_id: string;
  argument: string;
  round: number;
}

export const payloadAs = <P>(a: Artifact): P => a.payload as unknown as P;
