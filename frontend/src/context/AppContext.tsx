"use client";

import {
  createContext, useCallback, useContext, useMemo, useState, type ReactNode,
} from "react";

import type {
  Artifact, Brief, ChatMessage, Decision, DemoReplaySession, LLMErrorEvent,
  PhaseEvent, Person, Proposal, Risk, ScheduleResult, Task, TurnUsage,
} from "@/lib/types";
import type { WorkingMemory } from "@/lib/memory";
import type { CrashResultPayload, ModelSelectionPayload, StochasticResultPayload } from "@/lib/blackboard";
import { getUserKey } from "@/lib/userKey";
import { clearAllMemory as apiClearAllMemory } from "@/lib/api";

interface AppState {
  // Identity
  userKey: string;

  // Domain
  tasks: Task[];
  deletedTaskIds: string[];
  people: Person[];
  resourceCapacities: Record<string, number> | null;
  schedule: ScheduleResult | null;
  schedulePreEdit: ScheduleResult | null;
  risks: Risk[];
  brief: Brief | null;

  // Chat
  messages: ChatMessage[];

  // Agent trace
  artifacts: Artifact[];

  // Approval lifecycle
  threadId: string | null;
  awaitingApproval: boolean;
  proposals: Proposal[];
  decisions: Record<string, boolean>;
  previewProposalId: string | null;
  appliedProposalIds: string[];
  rejectedProposalIds: string[];

  // Working memory
  memory: WorkingMemory | null;

  // Model selection + stochastic result (PERT)
  modelSelection: ModelSelectionPayload | null;
  stochasticResult: StochasticResultPayload | null;

  // Crash optimisation summary
  crashResult: CrashResultPayload | null;

  // Which stage of the turn the graph is in, per the latest `phase` frame
  phase: PhaseEvent | null;

  // What the current turn cost, once it has finished or paused
  turnUsage: TurnUsage | null;

  // Last model-provider failure of the current turn, if any
  llmError: LLMErrorEvent | null;

  // UI
  hoodOpen: boolean;
  isStreaming: boolean;

  // User-set crash budget (PLN). Sent on every chat turn so Sprint Coach
  // sizes proposals against a real number instead of guessing defaults.
  budgetPln: number | null;
}

interface AppActions {
  // Setters
  setTasks: (t: Task[]) => void;
  // A deletion the backend has not been told about yet. The server cannot
  // infer one — a missing id may just mean this client is out of date — so it
  // rides along with the next turn and is forgotten once that turn lands.
  noteTaskDeleted: (id: string) => void;
  // Only the ids that turn carried: a row deleted while it was running has not
  // been sent yet and must wait for the next one.
  forgetDeletedTaskIds: (ids: string[]) => void;
  clearDeletedTaskIds: () => void;
  setPeople: (p: Person[]) => void;
  setResourceCapacities: (c: Record<string, number> | null) => void;
  setSchedule: (s: ScheduleResult | null) => void;
  setSchedulePreEdit: (s: ScheduleResult | null) => void;
  setRisks: (r: Risk[]) => void;
  setBrief: (b: Brief | null) => void;
  clearBrief: () => void;

  // Chat
  appendMessage: (m: ChatMessage) => void;
  updateLastMessage: (patch: Partial<ChatMessage>) => void;

  // Trace
  appendArtifact: (a: Artifact) => void;
  clearArtifacts: () => void;

  // Approval
  setThreadId: (id: string | null) => void;
  setAwaitingApproval: (b: boolean) => void;
  setProposals: (p: Proposal[]) => void;
  toggleDecision: (proposalId: string, accepted: boolean) => void;
  clearDecisions: () => void;
  getDecisionsList: () => Decision[];
  setAppliedRejected: (applied: string[], rejected: string[]) => void;
  setPreviewProposalId: (id: string | null) => void;

  // Working memory
  setMemory: (m: WorkingMemory | null) => void;
  clearMemory: () => void;
  clearAllMemory: () => Promise<void>;

  // Model selection + stochastic result (PERT)
  setModelSelection: (m: ModelSelectionPayload | null) => void;
  clearModelSelection: () => void;
  setStochasticResult: (r: StochasticResultPayload | null) => void;
  clearStochasticResult: () => void;

  // Crash optimisation summary
  setCrashResult: (r: CrashResultPayload | null) => void;
  clearCrashResult: () => void;

  // Graph phase
  setPhase: (p: PhaseEvent | null) => void;

  // Token usage
  setTurnUsage: (u: TurnUsage | null) => void;

  // Model-provider failures
  setLlmError: (e: LLMErrorEvent | null) => void;

  // UI
  setHoodOpen: (b: boolean) => void;
  setIsStreaming: (b: boolean) => void;

  // Crash budget
  setBudgetPln: (n: number | null) => void;

  // Load a complete pre-computed session (the zero-quota demo replay)
  applyDemoSession: (session: DemoReplaySession) => void;

  // Reset
  resetAll: () => void;
}

const AppContext = createContext<(AppState & AppActions) | null>(null);

export function AppProvider({ children }: { children: ReactNode }) {
  const [userKey] = useState<string>(() => getUserKey());
  const [tasks, setTasks] = useState<Task[]>([]);
  const [deletedTaskIds, setDeletedTaskIds] = useState<string[]>([]);
  const [people, setPeople] = useState<Person[]>([]);
  const [resourceCapacities, setResourceCapacities] = useState<Record<string, number> | null>(null);
  const [schedule, setSchedule] = useState<ScheduleResult | null>(null);
  const [schedulePreEdit, setSchedulePreEdit] = useState<ScheduleResult | null>(null);
  const [risks, setRisks] = useState<Risk[]>([]);
  const [brief, setBrief] = useState<Brief | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [artifacts, setArtifacts] = useState<Artifact[]>([]);
  const [threadId, setThreadId] = useState<string | null>(null);
  const [awaitingApproval, setAwaitingApproval] = useState(false);
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [decisions, setDecisions] = useState<Record<string, boolean>>({});
  const [previewProposalId, setPreviewProposalId] = useState<string | null>(null);
  const [appliedProposalIds, setAppliedProposalIds] = useState<string[]>([]);
  const [rejectedProposalIds, setRejectedProposalIds] = useState<string[]>([]);
  const [memory, setMemory] = useState<WorkingMemory | null>(null);
  const [modelSelection, setModelSelection] = useState<ModelSelectionPayload | null>(null);
  const [stochasticResult, setStochasticResult] = useState<StochasticResultPayload | null>(null);
  const [crashResult, setCrashResult] = useState<CrashResultPayload | null>(null);
  const [phase, setPhase] = useState<PhaseEvent | null>(null);
  const [turnUsage, setTurnUsage] = useState<TurnUsage | null>(null);
  const [llmError, setLlmError] = useState<LLMErrorEvent | null>(null);
  const [hoodOpen, setHoodOpen] = useState(true);
  const [isStreaming, setIsStreaming] = useState(false);
  const [budgetPln, _setBudgetPln] = useState<number | null>(() => {
    if (typeof window === "undefined") return null;
    const saved = Number(localStorage.getItem("scheduler.budget_pln") || 0);
    return saved > 0 ? saved : null;
  });
  const setBudgetPln = useCallback((n: number | null) => {
    _setBudgetPln(n);
    try {
      if (n && n > 0) {
        localStorage.setItem("scheduler.budget_pln", String(n));
      } else {
        localStorage.removeItem("scheduler.budget_pln");
      }
    } catch { /* ignore quota */ }
  }, []);

  const clearBrief = useCallback(() => setBrief(null), []);

  const appendMessage = useCallback((m: ChatMessage) => {
    setMessages(prev => [...prev, m]);
  }, []);
  const updateLastMessage = useCallback((patch: Partial<ChatMessage>) => {
    setMessages(prev => {
      if (prev.length === 0) return prev;
      const copy = [...prev];
      copy[copy.length - 1] = { ...copy[copy.length - 1], ...patch };
      return copy;
    });
  }, []);

  const noteTaskDeleted = useCallback((id: string) => {
    setDeletedTaskIds(prev => prev.includes(id) ? prev : [...prev, id]);
  }, []);
  const forgetDeletedTaskIds = useCallback((ids: string[]) => {
    setDeletedTaskIds(prev => {
      const kept = prev.filter(id => !ids.includes(id));
      return kept.length === prev.length ? prev : kept;
    });
  }, []);
  const clearDeletedTaskIds = useCallback(() => setDeletedTaskIds([]), []);

  const appendArtifact = useCallback((a: Artifact) => setArtifacts(prev => [...prev, a]), []);
  const clearArtifacts = useCallback(() => setArtifacts([]), []);

  const toggleDecision = useCallback((proposalId: string, accepted: boolean) => {
    setDecisions(prev => ({ ...prev, [proposalId]: accepted }));
  }, []);
  const clearDecisions = useCallback(() => setDecisions({}), []);
  const getDecisionsList = useCallback((): Decision[] => {
    return Object.entries(decisions).map(([proposal_id, accepted]) => ({
      proposal_id, accepted,
    }));
  }, [decisions]);
  const setAppliedRejected = useCallback(
    (applied: string[], rejected: string[]) => {
      setAppliedProposalIds(applied);
      setRejectedProposalIds(rejected);
    },
    [],
  );

  const clearMemory = useCallback(() => setMemory(null), []);
  const clearAllMemory = useCallback(async () => {
    try {
      await apiClearAllMemory(userKey);
    } catch (e) {
      console.error("clearAllMemory failed", e);
    }
    setMemory(null);
  }, [userKey]);
  const clearModelSelection = useCallback(() => setModelSelection(null), []);
  const clearStochasticResult = useCallback(() => setStochasticResult(null), []);
  const clearCrashResult = useCallback(() => setCrashResult(null), []);

  const resetAll = useCallback(() => {
    setTasks([]);
    setDeletedTaskIds([]);
    setPeople([]);
    setResourceCapacities(null);
    setSchedule(null);
    setSchedulePreEdit(null);
    setRisks([]);
    setMessages([]);
    setArtifacts([]);
    setThreadId(null);
    setAwaitingApproval(false);
    setProposals([]);
    setDecisions({});
    setPreviewProposalId(null);
    setAppliedProposalIds([]);
    setRejectedProposalIds([]);
    setBrief(null);
    setMemory(null);
    setModelSelection(null);
    setStochasticResult(null);
    setCrashResult(null);
    setPhase(null);
    setTurnUsage(null);
    setLlmError(null);
    setIsStreaming(false);
  }, []);

  /**
   * Drop a whole replayed session into the app as if the user had just run it:
   * the turn's messages, its artifacts, and — when the fixture pauses there —
   * the open approval gate. Everything arrives in one payload, so this is a
   * wholesale replace rather than an incremental update.
   */
  const applyDemoSession = useCallback((session: DemoReplaySession) => {
    setTasks(session.tasks);
    // A replayed session starts clean: deletions from the table it replaces
    // belong to another thread and must not ride along with its next turn.
    setDeletedTaskIds([]);
    setPeople(session.people);
    setResourceCapacities(
      Object.keys(session.resource_capacities || {}).length
        ? session.resource_capacities
        : null,
    );
    setSchedule(session.schedule);
    setSchedulePreEdit(session.schedule_pre_edit);
    setRisks(session.risks);
    setArtifacts(session.artifacts);
    setMemory(session.memory ?? null);
    setModelSelection(session.model_selection ?? null);
    setStochasticResult(session.stochastic_result ?? null);
    setCrashResult(null);
    setThreadId(session.thread_id);
    setProposals(session.proposals);
    setDecisions({});
    setAppliedProposalIds([]);
    setRejectedProposalIds([]);
    setPreviewProposalId(null);
    setAwaitingApproval(session.awaiting_approval);
    setPhase(session.phases.at(-1) ?? null);
    setTurnUsage(session.token_usage ?? null);
    setLlmError(null);
    setIsStreaming(false);
    setMessages([
      { role: "user", content: session.message },
      { role: "assistant", content: session.reply },
    ]);
  }, []);

  const value = useMemo(() => ({
    userKey,
    tasks, deletedTaskIds, people, resourceCapacities, schedule, schedulePreEdit, risks, brief,
    messages, artifacts,
    threadId, awaitingApproval, proposals, decisions, previewProposalId,
    appliedProposalIds, rejectedProposalIds,
    memory,
    modelSelection, stochasticResult,
    crashResult,
    phase, turnUsage, llmError,
    hoodOpen, isStreaming, budgetPln,
    setTasks, noteTaskDeleted, forgetDeletedTaskIds, clearDeletedTaskIds,
    setPeople, setResourceCapacities, setSchedule, setSchedulePreEdit,
    setRisks, setBrief, clearBrief,
    appendMessage, updateLastMessage, appendArtifact, clearArtifacts,
    setThreadId, setAwaitingApproval, setProposals, toggleDecision,
    clearDecisions, getDecisionsList, setAppliedRejected, setPreviewProposalId,
    setMemory, clearMemory, clearAllMemory,
    setModelSelection, clearModelSelection, setStochasticResult, clearStochasticResult,
    setCrashResult, clearCrashResult,
    setPhase, setTurnUsage, setLlmError,
    setHoodOpen, setIsStreaming, setBudgetPln, applyDemoSession, resetAll,
  }), [
    userKey,
    tasks, deletedTaskIds, people, resourceCapacities, schedule, schedulePreEdit, risks, brief,
    messages, artifacts,
    threadId, awaitingApproval, proposals, decisions, previewProposalId,
    appliedProposalIds, rejectedProposalIds,
    memory,
    modelSelection, stochasticResult,
    crashResult,
    phase, turnUsage, llmError,
    hoodOpen, isStreaming, budgetPln,
    clearBrief, noteTaskDeleted, forgetDeletedTaskIds, clearDeletedTaskIds,
    appendMessage, updateLastMessage, appendArtifact, clearArtifacts,
    toggleDecision,
    clearDecisions, getDecisionsList, setAppliedRejected,
    clearMemory, clearAllMemory,
    clearModelSelection, clearStochasticResult,
    clearCrashResult,
    setBudgetPln, applyDemoSession, resetAll,
  ]);

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
}

export function useApp() {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error("useApp must be used within AppProvider");
  return ctx;
}
