"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useApp } from "@/context/AppContext";
import { chatResume, chatStream } from "@/lib/api";
import { useDragResize } from "@/hooks/useDragResize";
import { rebaseTasks } from "@/lib/tasks";
import type { StreamEvent, Task } from "@/lib/types";
import { ChatInput } from "./ChatInput";
import { MessageList } from "./MessageList";
import { WelcomeScreen } from "./WelcomeScreen";
import { LoadedBriefView } from "./LoadedBriefView";
import { ProvenanceGraph } from "./ProvenanceGraph";
import { PhaseStrip } from "./PhaseStrip";
import { SidePanel } from "@/components/layout/SidePanel";
import { TopBar } from "@/components/layout/TopBar";
import { DecisionLog } from "@/components/memory/DecisionLog";
import { ArtifactColumn } from "@/components/artifacts/ArtifactColumn";

/**
 * Why the composer is locked at the approval gate. This matches what the graph
 * actually does: sending a new message on a thread parked at `await_approval`
 * restarts it from the Planner and drops the pending proposals without applying
 * any of them. Rather than let the UI imply the message would be queued, the
 * composer stays shut and says how to get out — decide, or reject all.
 */
const AWAITING_APPROVAL_NOTE =
  "Paused for your approval. Decide on the proposals above (rejecting all is " +
  "fine) to carry on — starting a new message here would discard them.";

/**
 * What the server was told when a turn went out: the table and the deletions
 * it posted. Its `complete` frame is computed from exactly this, so this is
 * what the user's edits since then are measured against. `threadId` ties it to
 * the thread it is running on, once the server has named one.
 */
interface SentTurn {
  threadId: string | null;
  tasks: Task[];
  deletedTaskIds: string[];
}

export default function ChatView() {
  const [decisionLogOpen, setDecisionLogOpen] = useState(false);
  const [provChain, setProvChain] = useState<string>("");
  const [provOpen, setProvOpen] = useState(false);

  // Artifact-column resize — shares SidePanel's drag pattern so users can
  // widen the charts zone for long Gantts / Resource histograms.
  const ARTIFACT_MIN = 340;
  const { width: artifactW, onDragStart: onArtifactDragStart } = useDragResize({
    storageKey: "artifactcol.width",
    min: ARTIFACT_MIN,
    defaultWidth: 420,
    computeMax: () => Math.max(ARTIFACT_MIN, window.innerWidth - 400),
    // Dragging LEFT grows the artifacts column (handle sits on its left edge).
    computeWidth: (e, s) => s.startWidth + (s.startX - e.clientX),
  });

  const openProv = (text: string) => {
    setProvChain(text);
    setProvOpen(true);
  };

  const {
    tasks, deletedTaskIds, people, resourceCapacities, schedule, messages, threadId, brief,
    appendMessage, updateLastMessage, appendArtifact, clearArtifacts,
    setTasks, forgetDeletedTaskIds,
    setPeople, setResourceCapacities, setSchedule, setSchedulePreEdit, setRisks,
    setThreadId, setProposals, setAwaitingApproval, clearDecisions,
    getDecisionsList, setAppliedRejected, setPreviewProposalId,
    setIsStreaming, isStreaming, awaitingApproval,
    setModelSelection, setStochasticResult,
    setCrashResult,
    setMemory,
    setPhase, setLlmError, setTurnUsage,
    budgetPln, setBudgetPln,
  } = useApp();

  // The table keeps taking edits while a turn runs. handleEvent is memoised,
  // so it reads the table as it is now through a ref, not a stale closure.
  const tasksRef = useRef(tasks);
  useEffect(() => { tasksRef.current = tasks; }, [tasks]);
  const sentRef = useRef<SentTurn | null>(null);

  const handleEvent = useCallback((e: StreamEvent) => {
    if (e.type === "artifact") {
      appendArtifact(e.artifact);
    } else if (e.type === "phase") {
      setPhase({
        phase: e.phase, node: e.node, label: e.label, is_terminal: e.is_terminal,
      });
    } else if (e.type === "awaiting_approval") {
      setThreadId(e.thread_id);
      if (sentRef.current) sentRef.current.threadId = e.thread_id;
      setProposals(e.proposals);
      setMemory(e.memory ?? null);
      // A paused turn has already spent its tokens, so report them now.
      setTurnUsage(e.token_usage ?? null);
      setAwaitingApproval(true);
      // Update the streaming placeholder so "thinking…" goes away and the
      // ProposalList renders beneath a short intro.
      updateLastMessage({
        content: `Sprint Coach proposed ${e.proposals.length} edit${e.proposals.length === 1 ? "" : "s"} — approve or reject below.`,
        isStreaming: false,
      });
      setIsStreaming(false);
    } else if (e.type === "complete") {
      setThreadId(e.thread_id);
      const sent = sentRef.current;
      sentRef.current = null;
      // The server's list knows nothing of edits made since the turn went out;
      // replay them on top of it rather than overwrite them.
      setTasks(sent ? rebaseTasks(e.tasks, sent.tasks, tasksRef.current) : e.tasks);
      // The thread now remembers the deletions this turn carried; keeping them
      // would re-send them. Any made since have not been sent yet, so they stay.
      if (sent) forgetDeletedTaskIds(sent.deletedTaskIds);
      setPeople(e.people);
      setSchedule(e.schedule);
      if (e.schedule) {
        setResourceCapacities(e.schedule.resource_capacities ?? null);
      }
      setSchedulePreEdit(e.schedule_pre_edit);
      setRisks(e.risks);
      setAppliedRejected(e.applied_proposals, e.rejected_proposals);
      setModelSelection(e.model_selection ?? null);
      setStochasticResult(e.stochastic_result ?? null);
      setCrashResult(e.crash_result ?? null);
      setMemory(e.memory ?? null);
      setTurnUsage(e.token_usage ?? null);
      // Mirror the agent's view of budget into the TopBar badge. Backend
      // convention (modeler / scheduler / sprint_coach) is latest-wins on
      // memory.constraints, so .at(-1) of the budget-filtered list is the
      // canonical value. Skip if the agent didn't touch budget this turn
      // (keeps whatever the user typed locally intact).
      const latestBudget = (e.memory?.constraints ?? [])
        .filter((c) => c.kind === "budget")
        .at(-1);
      const amount = Number(
        (latestBudget?.value as { amount?: unknown } | undefined)?.amount,
      );
      if (Number.isFinite(amount) && amount > 0) {
        setBudgetPln(amount);
      }
      setAwaitingApproval(false);
      if (e.applied_proposals.length === 0 && e.rejected_proposals.length === 0) {
        setProposals([]);
      }
      setPreviewProposalId(null);
      updateLastMessage({ content: e.reply, isStreaming: false });
      setIsStreaming(false);
    } else if (e.type === "error") {
      // A typed model-provider failure. It is rendered as its own card, not as
      // the assistant's answer — and the turn may still continue, because the
      // graph carries on with its deterministic fallbacks and can reach
      // `awaiting_approval` or `complete` afterwards. So only stop the
      // "thinking…" placeholder; never overwrite the message content.
      setLlmError({
        kind: e.kind,
        message: e.message,
        is_transient: e.is_transient,
        failed_at_node: e.failed_at_node,
        retry_after_seconds: e.retry_after_seconds ?? null,
        limit_kind: e.limit_kind ?? null,
        attempts: e.attempts,
      });
      updateLastMessage({ isStreaming: false });
      setIsStreaming(false);
    }
  }, [
    appendArtifact, updateLastMessage, setTasks, forgetDeletedTaskIds,
    setPeople, setSchedule, setSchedulePreEdit,
    setRisks, setAppliedRejected, setAwaitingApproval, setProposals,
    setThreadId, setPreviewProposalId, setIsStreaming,
    setModelSelection, setStochasticResult, setCrashResult, setMemory,
    setPhase, setLlmError, setTurnUsage, setBudgetPln, setResourceCapacities,
  ]);

  const onSend = useCallback(async (text: string) => {
    if (isStreaming || awaitingApproval) return;
    clearArtifacts();
    setLlmError(null);
    setPhase(null);
    setTurnUsage(null);
    appendMessage({ role: "user", content: text });
    appendMessage({ role: "assistant", content: "", isStreaming: true });
    setIsStreaming(true);
    sentRef.current = { threadId, tasks, deletedTaskIds };

    try {
      let sawTerminal = false;
      for await (const e of chatStream({
        message: text,
        history: messages,
        current_tasks: tasks,
        deleted_task_ids: deletedTaskIds,
        schedule,
        resource_capacities: resourceCapacities,
        people,
        thread_id: threadId,
        brief_id: brief?.id ?? null,
        budget_pln: budgetPln,
      })) {
        handleEvent(e);
        if (e.type === "complete" || e.type === "awaiting_approval" || e.type === "error") {
          sawTerminal = true;
        }
      }
      if (!sawTerminal) {
        // Stream closed cleanly without a terminal frame (proxy timeout,
        // dropped frame) — without this the UI stays on "thinking…" forever.
        updateLastMessage({ content: "Connection lost — please retry.", isStreaming: false });
        setIsStreaming(false);
      }
    } catch {
      // Transport-level failure reaching our own API — not a model problem.
      updateLastMessage({
        content: "Could not reach the server. Please check it is running and retry.",
        isStreaming: false,
      });
      setIsStreaming(false);
    }
  }, [
    isStreaming, awaitingApproval, messages, tasks, deletedTaskIds, schedule,
    resourceCapacities, people,
    threadId, brief, budgetPln, handleEvent, clearArtifacts, appendMessage,
    updateLastMessage, setIsStreaming, setLlmError, setPhase, setTurnUsage,
  ]);

  const onApproveSubmit = useCallback(async () => {
    if (!threadId) return;
    const decisions = getDecisionsList();
    // Resuming posts only the decisions: the server finishes from the table the
    // paused turn posted, so edits made while it ran or waited are measured
    // against that. With no such turn on this thread (a replayed demo parks
    // its own gate), the table as it stands is what the server holds.
    if (sentRef.current?.threadId !== threadId) {
      sentRef.current = { threadId, tasks: tasksRef.current, deletedTaskIds: [] };
    }
    clearArtifacts();
    setLlmError(null);
    // Fresh placeholder so "thinking…" shows while the resume stream runs,
    // instead of replacing the previous "Sprint Coach proposed N edits…" note.
    appendMessage({ role: "assistant", content: "", isStreaming: true });
    setIsStreaming(true);
    setAwaitingApproval(false);
    try {
      let completed = false;
      let sawTerminal = false;
      for await (const e of chatResume(threadId, decisions)) {
        handleEvent(e);
        if (e.type === "complete") completed = true;
        if (e.type === "complete" || e.type === "awaiting_approval" || e.type === "error") {
          sawTerminal = true;
        }
      }
      if (!sawTerminal) {
        updateLastMessage({ content: "Connection lost — please retry.", isStreaming: false });
        setIsStreaming(false);
      }
      if (completed) {
        clearDecisions();
      } else {
        // Stream ended without applying the edits (SSE error event or dropped
        // connection) — the LangGraph thread is still parked at the interrupt,
        // so re-show the ProposalList with the user's selections intact.
        setAwaitingApproval(true);
      }
    } catch {
      updateLastMessage({
        content: "Could not reach the server — your selections are kept; submit again to retry.",
        isStreaming: false,
      });
      setIsStreaming(false);
      setAwaitingApproval(true);
    }
  }, [threadId, getDecisionsList, setIsStreaming, setAwaitingApproval,
      handleEvent, appendMessage, updateLastMessage, clearArtifacts, clearDecisions,
      setLlmError]);

  const hasHistory = messages.length > 0;
  const hasLoadedBrief = !hasHistory && (tasks.length > 0 || brief != null);

  return (
    <div className="flex flex-col h-screen bg-surface-deep text-foreground">
      <ProvenanceGraph open={provOpen} onClose={() => setProvOpen(false)} chainText={provChain} />
      <DecisionLog open={decisionLogOpen} onClose={() => setDecisionLogOpen(false)} />
      <TopBar onOpenBrief={() => setDecisionLogOpen(true)} />
      <PhaseStrip />
      {/* Three-column layout: chat | artifacts | hood/trace
          - Column 1 (chat): flex-1, always visible, min-w-[340px]
          - Column 2 (artifacts): 420 px, shown on lg+ (≥1024 px);
            houses ArtifactColumn (Gantt + ChartTabs + PERT folded in)
          - Column 3 (hood/trace): SidePanel — always mounted so its own
            hoodOpen toggle and collapsed-strip keep working; hidden below xl
            via its own responsive wrapper */}
      <div className="flex flex-1 overflow-hidden">
        {/* Column 1: chat */}
        <main className="flex flex-col flex-1 min-w-[340px] overflow-hidden">
          {hasLoadedBrief ? (
            <>
              <LoadedBriefView onPick={onSend} />
              <ChatInput
                onSend={onSend}
                disabled={isStreaming || awaitingApproval}
                blockedReason={awaitingApproval ? AWAITING_APPROVAL_NOTE : undefined}
              />
            </>
          ) : !hasHistory ? (
            <WelcomeScreen onSend={onSend} />
          ) : (
            <>
              <MessageList onApproveSubmit={onApproveSubmit} onPick={onSend} onOpenProvenance={openProv} />
              <ChatInput
                onSend={onSend}
                disabled={isStreaming || awaitingApproval}
                blockedReason={awaitingApproval ? AWAITING_APPROVAL_NOTE : undefined}
              />
            </>
          )}
        </main>

        {/* Column 2: artifacts — resizable via the drag handle on its left edge */}
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label="Resize artifacts panel"
          onMouseDown={onArtifactDragStart}
          title="Drag to resize"
          className="hidden lg:block w-[4px] shrink-0 cursor-col-resize hover:bg-[#2a2a2a] active:bg-[#3a3a3a] transition-colors"
        />
        <section
          className="hidden lg:flex flex-col shrink-0 border-l border-hairline-2 overflow-y-auto timeline-scroll p-4"
          style={{ width: artifactW }}
        >
          <ArtifactColumn />
        </section>

        {/* Column 3: hood / agent trace — visible on xl+; SidePanel
            manages its own hoodOpen toggle and collapsed-strip via AppContext */}
        <div className="hidden xl:flex">
          <SidePanel onSend={onSend} />
        </div>
      </div>
    </div>
  );
}
