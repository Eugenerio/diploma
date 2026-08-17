"use client";

import { useMemo, useState } from "react";
import { useApp } from "@/context/AppContext";
import { Markdown } from "@/lib/markdown";
import { ProposalList } from "@/components/approval/ProposalList";
import type { ChatMessage } from "@/lib/types";
import {
  payloadAs,
  type ToolCallPayload,
  type ToolResultPayload,
  type MessagePayload,
  type ErrorPayload,
  type ReplyPayload,
  type WhatIfPayload,
} from "@/lib/blackboard";
import { ProvenanceChain } from "./ProvenanceChain";
import { LLMErrorCard } from "@/components/shared/LLMErrorCard";
import { WhatIfResult } from "@/components/artifacts/WhatIfResult";
import { agentInfo } from "@/lib/agents";
import { TurnUsageLine } from "@/components/timeline/UsageBadge";
import { formatCallUsage } from "@/lib/usage";

export function AssistantMessage({
  message, isLatest, onApproveSubmit, onOpenProvenance,
}: {
  message: ChatMessage;
  isLatest: boolean;
  onApproveSubmit: () => void;
  onOpenProvenance?: (chainText: string) => void;
}) {
  const {
    awaitingApproval, schedule, artifacts, hoodOpen, setHoodOpen, llmError,
    turnUsage,
  } = useApp();
  const [showSteps, setShowSteps] = useState(false);
  const latestWhatIf = isLatest
    ? [...artifacts].reverse().find((a) => a.kind === "WhatIf")
    : undefined;

  const agentRun = useMemo(() => {
    if (!isLatest) return [];
    const seen = new Set<string>();
    const ordered: string[] = [];
    for (const s of artifacts) {
      if (!seen.has(s.agent)) {
        seen.add(s.agent);
        ordered.push(s.agent);
      }
    }
    return ordered;
  }, [artifacts, isLatest]);

  return (
    <div className="mb-5 animate-fade-in">
      {agentRun.length > 0 && (
        <div className="mb-2">
          <button
            type="button"
            onClick={() => setShowSteps(s => !s)}
            className="flex flex-wrap items-center gap-1.5 text-[10px] text-ink-3 hover:text-ink-2 transition-colors cursor-pointer tracking-wide"
          >
            {agentRun.map((a, i) => {
              const info = agentInfo(a);
              return (
                <span key={a} className="flex items-center gap-1">
                  {i > 0 && <span className="text-ink-4">+</span>}
                  <span
                    className="inline-block w-1.5 h-1.5 rounded-full"
                    style={{ background: info.color }}
                  />
                  <span>{info.label}</span>
                </span>
              );
            })}
            {artifacts.length > 0 && (
              <span className="text-ink-4 ml-1">
                {showSteps ? "hide" : "show"} steps
              </span>
            )}
          </button>

          {showSteps && artifacts.length > 0 && (
            <div className="mt-1.5 ml-3 pl-2 border-l border-hairline text-[10px] text-ink-3 space-y-0.5 animate-fade-in">
              {(() => {
                // Collapse runs of the same (agent, silent-kind) into a single
                // "agent · Risk × N" row. Without this the trace explodes
                // when analyze_risks emits 20 individual Risk artifacts.
                const SILENT = new Set<string>([
                  "Risk", "RiskSummary", "Concern", "Rebuttal", "Proposal",
                  "Draft", "Schedule", "ModelSelection",
                  "CrashResult", "StochasticResult",
                  "WhatIf",
                  "ConstraintExtraction", "ApplyResult", "Warning",
                  "Thought",
                ]);
                const out: React.ReactNode[] = [];
                let i = 0;
                while (i < artifacts.length) {
                  const s = artifacts[i];
                  const info = agentInfo(s.agent);

                  if (s.kind === "ToolCall") {
                    out.push(
                      <Row key={s.step_id} color={info.color}>
                        {info.label} → {payloadAs<ToolCallPayload>(s).tool}
                        {s.usage && (
                          <span className="text-ink-4">
                            {" · "}{formatCallUsage(s.usage)}
                          </span>
                        )}
                      </Row>,
                    );
                    i++; continue;
                  }
                  if (s.kind === "ToolResult") {
                    out.push(
                      <Row key={s.step_id} color={info.color}>
                        {info.label} ← {payloadAs<ToolResultPayload>(s).tool}
                        {s.elapsed_ms ? ` (${s.elapsed_ms}ms)` : ""}
                      </Row>,
                    );
                    i++; continue;
                  }
                  if (s.kind === "Message") {
                    const text = payloadAs<MessagePayload>(s).text || "";
                    if (text) {
                      out.push(
                        <Row key={s.step_id} color={info.color}>
                          {info.label}: {text}
                          {s.usage && (
                            <span className="text-ink-4">
                              {" · "}{formatCallUsage(s.usage)}
                            </span>
                          )}
                        </Row>,
                      );
                    }
                    i++; continue;
                  }
                  if (s.kind === "Error") {
                    out.push(
                      <Row key={s.step_id} color={info.color} errorRed>
                        {info.label} error: {payloadAs<ErrorPayload>(s).message || ""}
                      </Row>,
                    );
                    i++; continue;
                  }

                  // Silent kind — collapse consecutive runs of the same
                  // (agent, kind) pair into a single counter.
                  if (SILENT.has(s.kind)) {
                    let runEnd = i;
                    while (
                      runEnd < artifacts.length
                      && artifacts[runEnd].agent === s.agent
                      && artifacts[runEnd].kind === s.kind
                    ) {
                      runEnd++;
                    }
                    const count = runEnd - i;
                    out.push(
                      <Row key={`${s.step_id}-run`} color={info.color}>
                        {info.label} · {s.kind}{count > 1 ? ` × ${count}` : ""}
                      </Row>,
                    );
                    i = runEnd;
                    continue;
                  }

                  // Anything else — render the agent label as-is.
                  out.push(
                    <Row key={s.step_id} color={info.color}>
                      {info.label}
                    </Row>,
                  );
                  i++;
                }
                return out;
              })()}
            </div>
          )}
        </div>
      )}

      {message.isStreaming && !message.content ? (
        <div className="flex items-center gap-2 text-[13px] text-ink-3">
          <span className="inline-block w-2 h-2 rounded-full bg-agent-planner animate-pulse" />
          thinking…
        </div>
      ) : (
        <div className="text-[14px] leading-[1.7] text-ink-1 prose-invert">
          <Markdown>{message.content}</Markdown>
          {latestWhatIf && (
            <div className="mt-3 not-prose">
              <WhatIfResult result={payloadAs<WhatIfPayload>(latestWhatIf)} compact />
            </div>
          )}
          {isLatest && (() => {
            const replyArtifact = artifacts.find(a => a.kind === "Reply");
            if (!replyArtifact) return null;
            const prov = payloadAs<ReplyPayload>(replyArtifact).provenance ?? "";
            if (!prov) return null;
            return (
              <ProvenanceChain
                text={prov}
                onExpand={() => onOpenProvenance?.(prov)}
              />
            );
          })()}
        </div>
      )}

      {isLatest && turnUsage && turnUsage.calls > 0 && (
        <div className="mt-2">
          <TurnUsageLine usage={turnUsage} />
        </div>
      )}

      {isLatest && llmError && <LLMErrorCard error={llmError} />}

      {isLatest && schedule && !hoodOpen && (
        <button
          type="button"
          onClick={() => setHoodOpen(true)}
          className="mt-3 inline-flex items-center gap-2 text-[11px] text-ink-2 hover:text-ink-0 transition-colors border border-hairline rounded-lg px-3 py-1.5 hover:border-ring"
        >
          <span className="inline-block w-[6px] h-[6px] rounded-full bg-ok" />
          View schedule · {schedule.project_duration}d
        </button>
      )}

      {isLatest && awaitingApproval && (
        <ProposalList onSubmit={onApproveSubmit} />
      )}
    </div>
  );
}

function Row({
  color, errorRed, children,
}: { color: string; errorRed?: boolean; children: React.ReactNode }) {
  return (
    <div className="flex items-center gap-1.5">
      <span
        className="inline-block w-1 h-1 rounded-full shrink-0"
        style={{ background: color }}
      />
      <span className={errorRed ? "text-danger" : ""}>{children}</span>
    </div>
  );
}
