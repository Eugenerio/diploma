// Single source of agent identity (label + color) for the chat pills and the
// under-the-hood trace panel. Colors mirror the --agent-* tokens in
// globals.css; keep the two in sync if either changes.

export interface AgentInfo {
  label: string;
  color: string;
}

export const AGENT_INFO: Record<string, AgentInfo> = {
  planner:      { label: "Planner",      color: "#5b8def" },
  modeler:      { label: "Modeler",      color: "#9b7fd4" },
  scheduler:    { label: "Scheduler",    color: "#e8845a" },
  quality:      { label: "Quality",      color: "#e06b8a" },
  sprint_coach: { label: "Sprint Coach", color: "#59b89d" },
  explainer:    { label: "Explainer",    color: "#c9c6be" },
  apply_edits:  { label: "Apply edits",  color: "#d4c44e" },
};

/** Lookup with a neutral fallback for agent names we don't know about. */
export function agentInfo(agent: string): AgentInfo {
  return AGENT_INFO[agent] ?? { label: agent, color: "#888" };
}
