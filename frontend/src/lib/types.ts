// Mirror of backend core/models.py — kept small and explicit.

export type { Artifact, ArtifactKind, TokenUsage } from "./blackboard";
export type {
  ModelSelectionPayload, StochasticResultPayload, PertEstimate, CrashResultPayload,
} from "./blackboard";
export type {
  Constraint, ConstraintKind, Preference, DecisionRecord, OpenQuestion, WorkingMemory,
} from "./memory";

export interface Person {
  id: string;
  name: string;
  skills: string[];
}

export interface Task {
  id: string;
  name: string;
  duration: number;
  dependencies: string[];
  resources?: Record<string, number> | null;
  required_skills?: string[];
  assigned_to?: string[] | null;
  duration_estimate?: import("./blackboard").PertEstimate | null;
}

export interface ScheduledTask extends Task {
  early_start: number;
  early_finish: number;
  late_start: number;
  late_finish: number;
  slack: number;
  is_critical: boolean;
}

export type SolverName = "cpm" | "rcpsp" | "cpm_fallback" | "crash" | "pert";

export interface ScheduleResult {
  tasks: ScheduledTask[];
  project_duration: number;
  critical_path: string[];
  solver: SolverName;
  resource_capacities?: Record<string, number> | null;
  people?: Person[] | null;
}

export type Severity = "high" | "medium" | "low";
export type RiskKind =
  | "zero_slack"
  | "long_crit_task"
  | "spof"
  | "overloaded"
  | "resource_peak";

export interface Risk {
  severity: Severity;
  kind: RiskKind;
  task_ids: string[];
  message: string;
  mitigation: string;
}

export type MutationOp =
  | "update_duration"
  | "add_task"
  | "remove_dependency"
  | "add_dependency"
  | "reassign"
  | "split"
  // Table edits an agent can ask for, e.g. a rename or removal requested in chat.
  | "rename"
  | "delete_task";

export interface TaskMutation {
  op: MutationOp;
  task_id: string;
  payload: Record<string, unknown>;
}

export interface ScheduleDiff {
  before: ScheduleResult | null;
  after: ScheduleResult | null;
  tasks_changed: string[];
}

export interface ImpactStats {
  duration_delta: number;
  cost_delta: number;
  critical_path_changed: boolean;
}

// "edit" is a change to the user's table asked for in chat — it goes through the
// same approval gate as Sprint Coach's optimisations.
export type ProposalKind = "parallelize" | "crash" | "rebalance" | "split" | "edit";

export interface Proposal {
  id: string;
  kind: ProposalKind;
  summary: string;
  rationale: string;
  mutations: TaskMutation[];
  diff: ScheduleDiff;
  impact: ImpactStats;
  provenance: Record<string, unknown>;
  revision_of?: string | null;
  round?: number;
}

export interface Decision {
  proposal_id: string;
  accepted: boolean;
}

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
  isStreaming?: boolean;
}

/** Mirror of backend core/models.py::AgentUsage. */
export interface AgentUsage {
  agent: string;
  calls: number;
  /** Lets a consumer tell "used no tokens" from "was never measured". */
  calls_missing_usage: number;
  input_tokens: number;
  output_tokens: number;
  reasoning_tokens: number;
  /** null when no call of this agent could be costed. */
  cost?: number | null;
}

/**
 * Mirror of backend core/models.py::TurnUsage — one turn's token total.
 * `output_tokens` includes `reasoning_tokens`. `calls_missing_usage` counts
 * calls the provider reported nothing for; when it is non-zero the totals are a
 * lower bound, not an estimate.
 */
export interface TurnUsage {
  calls: number;
  input_tokens: number;
  output_tokens: number;
  reasoning_tokens: number;
  calls_missing_usage: number;
  /** null when nothing could be costed. Never 0 standing in for "unknown". */
  cost?: number | null;
  currency?: string | null;
  /** Models seen this turn with no configured price, so a partial total shows. */
  unpriced_models?: string[];
  by_agent: AgentUsage[];
}

// Mirror of backend core/models.py::PhaseEvent. `phase` and `label` are
// user-facing; `node` is the internal LangGraph node name, kept for the trace
// and never shown as prose.
export type GraphPhase =
  | "planning"
  | "modelling"
  | "scheduling"
  | "auditing"
  | "proposing"
  | "awaiting_approval"
  | "done";

export interface PhaseEvent {
  phase: GraphPhase;
  node: string;
  label: string;
  is_terminal: boolean;
}

// Mirror of backend core/models.py::LLMErrorEvent. `message` is the only field
// meant to be shown as prose — the backend guarantees it is plain English with
// no provider strings, exception names or stack traces in it.
export type LLMErrorKind = "rate_limit" | "auth" | "unavailable" | "unknown";
export type LLMLimitKind = "per_minute" | "per_day" | "unknown";

export interface LLMErrorEvent {
  kind: LLMErrorKind;
  message: string;
  is_transient: boolean;
  failed_at_node: string;
  retry_after_seconds?: number | null;
  limit_kind?: LLMLimitKind | null;
  attempts: number;
}

// SSE event payloads
export type StreamEvent =
  | { type: "artifact"; artifact: import("./blackboard").Artifact }
  | {
      type: "awaiting_approval";
      thread_id: string;
      proposals: Proposal[];
      memory?: import("./memory").WorkingMemory;
      token_usage?: TurnUsage;
    }
  | {
      type: "complete";
      thread_id: string;
      reply: string;
      tasks: Task[];
      schedule: ScheduleResult | null;
      schedule_pre_edit: ScheduleResult | null;
      risks: Risk[];
      applied_proposals: string[];
      rejected_proposals: string[];
      people: Person[];
      memory?: import("./memory").WorkingMemory;
      model_selection?: import("./blackboard").ModelSelectionPayload | null;
      stochastic_result?: import("./blackboard").StochasticResultPayload | null;
      crash_result?: import("./blackboard").CrashResultPayload | null;
      token_usage?: TurnUsage;
    }
  | ({ type: "phase" } & PhaseEvent)
  | ({ type: "error" } & LLMErrorEvent);

export interface DemoResponse {
  tasks: Task[];
  resource_capacities: Record<string, number>;
}

/** One checked-in fixture offered as a replayable session. */
export interface DemoFixture {
  name: string;
  description: string;
  task_count: number;
}

/**
 * Mirror of backend core/models.py::DemoReplayResponse — a complete
 * pre-computed session produced with no model calls. `used_live_model` is part
 * of the contract: the point of the endpoint is that it is false.
 */
export interface DemoReplaySession {
  fixture: string;
  description: string;
  message: string;
  reply: string;
  thread_id: string;
  awaiting_approval: boolean;
  used_live_model: boolean;
  tasks: Task[];
  people: Person[];
  resource_capacities: Record<string, number>;
  schedule: ScheduleResult | null;
  schedule_pre_edit: ScheduleResult | null;
  risks: Risk[];
  proposals: Proposal[];
  artifacts: import("./blackboard").Artifact[];
  phases: PhaseEvent[];
  memory: import("./memory").WorkingMemory;
  model_selection?: import("./blackboard").ModelSelectionPayload | null;
  stochastic_result?: import("./blackboard").StochasticResultPayload | null;
  token_usage?: TurnUsage;
}

export interface Brief {
  id: string;
  filename: string;
  page_count: number | null;
}
