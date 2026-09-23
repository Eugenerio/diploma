import type {
  Brief, ChatMessage, Decision, DemoFixture, DemoReplaySession, DemoResponse,
  Person, Proposal, Risk, ScheduleResult, StreamEvent, Task,
} from "./types";
import type { WorkingMemory } from "./memory";
import type { CrashResultPayload, ModelSelectionPayload, StochasticResultPayload } from "./blackboard";
import { getUserKey } from "./userKey";

// CompleteEvent is derived from the StreamEvent discriminated union, so it
// automatically includes model_selection, stochastic_result and crash_result
// from the complete branch. The import above makes those types directly
// accessible for consumers of this module.
export type CompleteEvent = Extract<StreamEvent, { type: "complete" }>;
export type { ModelSelectionPayload, StochasticResultPayload, CrashResultPayload };
export type { WorkingMemory };

const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE ||
  "http://localhost:8000";


export async function loadDemo(): Promise<DemoResponse> {
  const res = await fetch(`${API_BASE}/api/demo`);
  if (!res.ok) throw new Error(`demo failed: ${res.status}`);
  return res.json();
}


/**
 * A complete pre-computed session, replayed server-side from a checked-in
 * fixture with no model calls — including the approval gate. This is the path
 * to use for evaluating the system without spending API quota.
 */
export async function loadDemoReplay(
  fixture = "construction",
): Promise<DemoReplaySession> {
  const res = await fetch(
    `${API_BASE}/api/demo/replay?fixture=${encodeURIComponent(fixture)}`,
  );
  if (!res.ok) throw new Error(`demo replay failed: ${res.status}`);
  return res.json();
}


export async function loadDemoFixtures(): Promise<DemoFixture[]> {
  const res = await fetch(`${API_BASE}/api/demo/fixtures`);
  if (!res.ok) throw new Error(`demo fixtures failed: ${res.status}`);
  return res.json();
}


export async function uploadBrief(file: File): Promise<Brief> {
  const body = new FormData();
  body.append("file", file, file.name);
  const res = await fetch(`${API_BASE}/api/upload/brief`, {
    method: "POST",
    body,
  });
  if (!res.ok) {
    const detail = await res.text().catch(() => "");
    throw new Error(`upload failed: ${res.status}${detail ? ` — ${detail}` : ""}`);
  }
  return res.json();
}


export interface ReportRequestBody {
  tasks: Task[];
  schedule: ScheduleResult | null;
  schedule_pre_edit: ScheduleResult | null;
  risks: Risk[];
  people?: Person[] | null;
  resource_capacities?: Record<string, number> | null;
  applied_proposals?: Proposal[];
  rejected_proposals?: Proposal[];
  language_hint?: string | null;
}


export async function generateReport(body: ReportRequestBody): Promise<string> {
  const res = await fetch(`${API_BASE}/api/report/generate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const detail = await res.text().catch(() => "");
    throw new Error(`report failed: ${res.status}${detail ? ` — ${detail}` : ""}`);
  }
  const data = await res.json();
  return data.markdown as string;
}


export async function clearAllMemory(userKey: string): Promise<{ deleted: number }> {
  const res = await fetch(
    `${API_BASE}/api/memory/all?user_key=${encodeURIComponent(userKey)}`,
    { method: "DELETE" },
  );
  if (!res.ok) {
    const detail = await res.text().catch(() => "");
    throw new Error(`clearAllMemory failed: ${res.status}${detail ? ` — ${detail}` : ""}`);
  }
  return res.json();
}

export interface SuggestionRequestBody {
  tasks: Task[];
  schedule: ScheduleResult | null;
  resource_capacities?: Record<string, number> | null;
  risks?: Risk[];
  history_tail?: string[];
  count?: number;
}


export async function generateSuggestions(
  body: SuggestionRequestBody,
): Promise<string[]> {
  const res = await fetch(`${API_BASE}/api/suggestions`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const detail = await res.text().catch(() => "");
    throw new Error(`suggestions failed: ${res.status}${detail ? ` — ${detail}` : ""}`);
  }
  const data = await res.json();
  return Array.isArray(data.suggestions) ? data.suggestions : [];
}


export interface ChatStreamBody {
  message: string;
  history: ChatMessage[];
  current_tasks: Task[];
  deleted_task_ids?: string[];
  schedule?: ScheduleResult | null;
  resource_capacities?: Record<string, number> | null;
  people?: Person[] | null;
  thread_id?: string | null;
  brief_id?: string | null;
  user_key?: string;
  budget_pln?: number | null;
}


export async function* chatStream(body: ChatStreamBody): AsyncGenerator<StreamEvent> {
  const res = await fetch(`${API_BASE}/api/chat/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...body, user_key: body.user_key ?? getUserKey() }),
  });
  if (!res.ok || !res.body) throw new Error(`stream failed: ${res.status}`);
  yield* parseSse(res.body);
}


export async function* chatResume(
  thread_id: string,
  decisions: Decision[],
): AsyncGenerator<StreamEvent> {
  const res = await fetch(`${API_BASE}/api/chat/resume`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ thread_id, decisions, user_key: getUserKey() }),
  });
  if (!res.ok || !res.body) throw new Error(`resume failed: ${res.status}`);
  yield* parseSse(res.body);
}


// ---------------------------------------------------------------------------
// SSE parser — reads a ReadableStream and yields typed events.
// Expected frame format:  "event: <type>\n" + "data: <json>\n\n"
// ---------------------------------------------------------------------------

const SSE_EVENT_TYPES = new Set<StreamEvent["type"]>([
  "artifact", "phase", "awaiting_approval", "complete", "error",
]);

function isStreamEventType(event: string): event is StreamEvent["type"] {
  return (SSE_EVENT_TYPES as Set<string>).has(event);
}

async function* parseSse(body: ReadableStream<Uint8Array>): AsyncGenerator<StreamEvent> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buf = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });

    let idx: number;
    while ((idx = buf.indexOf("\n\n")) >= 0) {
      const frame = buf.slice(0, idx);
      buf = buf.slice(idx + 2);

      let event = "";
      let data = "";
      for (const line of frame.split("\n")) {
        if (line.startsWith("event: ")) event = line.slice(7);
        else if (line.startsWith("data: ")) data = line.slice(6);
      }
      if (!event) continue;
      if (!isStreamEventType(event)) {
        console.warn("SSE: ignoring unknown event type", event);
        continue;
      }
      try {
        const parsed = JSON.parse(data);
        if (event === "artifact") {
          yield { type: "artifact", artifact: parsed.artifact } as StreamEvent;
        } else {
          yield { type: event, ...parsed } as StreamEvent;
        }
      } catch {
        console.warn("SSE: dropped malformed frame", frame);
      }
    }
  }
}
