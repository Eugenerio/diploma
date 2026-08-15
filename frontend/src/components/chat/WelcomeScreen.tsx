"use client";

import { useState } from "react";
import { useApp } from "@/context/AppContext";
import { loadDemo, loadDemoReplay, uploadBrief } from "@/lib/api";
import { Composer } from "./Composer";

const SUGGESTIONS: { label: string; action: "demo" | "prompt"; message?: string }[] = [
  { label: "Load demo project", action: "demo" },
  {
    label: "Help me plan a software sprint",
    action: "prompt",
    message: "Help me plan a software development sprint. I have a team of 4 developers and we need to build a REST API with authentication, database setup, and deployment.",
  },
  {
    label: "What can you help me with?",
    action: "prompt",
    message: "What can you help me with? What kind of project scheduling can you assist with?",
  },
  {
    label: "I have a task list to import",
    action: "prompt",
    message: "I have a list of tasks I'd like to import. What format should I use to describe them?",
  },
];

export function WelcomeScreen({ onSend }: { onSend: (text: string) => void }) {
  const {
    setTasks, setResourceCapacities, setBrief, brief, applyDemoSession,
  } = useApp();
  const [text, setText] = useState("");
  const [loadingDemo, setLoadingDemo] = useState(false);
  const [loadingTasksOnly, setLoadingTasksOnly] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = () => {
    const v = text.trim();
    if (!v) return;
    onSend(v);
    setText("");
  };

  // The full pre-computed session: schedule, risks, trace and the open
  // approval gate, replayed server-side with no model calls. This is what to
  // use to look at the system without an API key.
  const onLoadDemo = async () => {
    if (loadingDemo) return;
    setLoadingDemo(true);
    setError(null);
    try {
      applyDemoSession(await loadDemoReplay());
    } catch {
      setError("Could not load the demo session. Is the backend running on :8000?");
    } finally {
      setLoadingDemo(false);
    }
  };

  // The task list on its own, for driving a live conversation from scratch.
  const onLoadTasksOnly = async () => {
    if (loadingTasksOnly) return;
    setLoadingTasksOnly(true);
    setError(null);
    try {
      const d = await loadDemo();
      setTasks(d.tasks);
      setResourceCapacities(d.resource_capacities);
    } catch {
      setError("Could not load the demo tasks. Is the backend running on :8000?");
    } finally {
      setLoadingTasksOnly(false);
    }
  };

  const onPickPdf = async (f: File) => {
    setUploading(true);
    setError(null);
    try {
      const b = await uploadBrief(f);
      setBrief(b);
    } catch (err) {
      setError(`Upload failed: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setUploading(false);
    }
  };

  return (
    <div className="flex-1 flex flex-col items-center justify-center px-6 animate-fade-in">
      <div className="mb-2 text-[28px] font-light text-ink-0 tracking-[-0.02em]">
        Scheduler
      </div>
      <p className="text-[13px] text-ink-3 mb-8 text-center max-w-[380px] leading-relaxed">
        Plan projects and let multi-agent AI handle the scheduling. CPM, RCPSP,
        risks, and crash optimization — all with your approval.
      </p>

      <div className="w-full max-w-[520px] mb-6">
        <Composer
          variant="hero"
          value={text}
          onChange={setText}
          onSend={submit}
          brief={brief}
          onClearBrief={() => setBrief(null)}
          onPickFile={onPickPdf}
          uploading={uploading}
        />
        {error && (
          <p className="mt-2 text-[11px] text-danger">{error}</p>
        )}
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 w-full max-w-[520px]">
        {SUGGESTIONS.map((s, i) => (
          <button
            key={i}
            onClick={() => {
              if (s.action === "demo") onLoadDemo();
              else if (s.message) onSend(s.message);
            }}
            disabled={loadingDemo || loadingTasksOnly || uploading}
            className="suggestion-chip animate-scale-in"
            style={{ animationDelay: `${i * 50}ms` }}
            title={
              s.action === "demo"
                ? "Replays the 24-task construction session, approval gate included. No API key needed."
                : undefined
            }
          >
            {s.action === "demo" && loadingDemo ? "loading demo…" : s.label}
          </button>
        ))}
      </div>

      <p className="mt-4 text-center text-[11px] leading-[1.7] text-ink-3 max-w-[520px]">
        The demo replays a complete pre-computed session — schedule, risks,
        agent trace and the approval gate — without calling the model, so it
        works with no API key.{" "}
        <button
          type="button"
          onClick={onLoadTasksOnly}
          disabled={loadingDemo || loadingTasksOnly || uploading}
          className="underline underline-offset-2 hover:text-ink-1 transition-colors cursor-pointer disabled:opacity-40"
        >
          {loadingTasksOnly ? "loading…" : "Load just the task list instead"}
        </button>
      </p>
    </div>
  );
}
