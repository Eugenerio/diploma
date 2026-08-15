export type ConstraintKind =
  | "budget" | "deadline" | "resource_cap"
  | "no_overtime_weekends" | "custom";

export interface Constraint {
  id: string;
  kind: ConstraintKind;
  value: Record<string, unknown>;
  source_step_id: string;
  confidence: number;
}

export interface Preference {
  id: string;
  statement: string;
  evidence_step_ids: string[];
  weight: number;
  source: "derived_this_thread" | "prior_sessions" | "user_pinned";
}

export interface DecisionRecord {
  proposal_id: string;
  accepted: boolean;
  reason: string | null;
  applied_at_turn: number;
  impact_recorded: Record<string, number>;
}

export interface OpenQuestion {
  id: string;
  text: string;
  raised_by_agent: string;
  turn_raised: number;
  resolved: boolean;
}

export interface WorkingMemory {
  constraints: Constraint[];
  preferences: Preference[];
  decisions: DecisionRecord[];
  open_questions: OpenQuestion[];
  summary: string;
  last_summary_at_turn: number;
}
