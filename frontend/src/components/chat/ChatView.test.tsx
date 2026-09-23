/**
 * A turn can run for a minute, and the task table stays editable throughout.
 * Two ways that time was lost:
 *
 * - the `complete` frame replaced the table with the server's list, which was
 *   computed from the table as posted, so edits typed meanwhile vanished;
 * - it also forgot every recorded deletion, including ones made after the
 *   request went out, so those were never sent.
 *
 * The real AppProvider is used; only the network and the surrounding chrome
 * are stubbed, and each stream is fed frame by frame from the test.
 */

import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useEffect } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import ChatView from "./ChatView";
import { AppProvider, useApp } from "@/context/AppContext";
import { chatResume, chatStream } from "@/lib/api";
import type { StreamEvent, Task } from "@/lib/types";

vi.mock("@/lib/api", async importOriginal => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  chatStream: vi.fn(),
  chatResume: vi.fn(),
}));

// The composer and the approval gate reduced to the one button each test needs.
vi.mock("./ChatInput", () => ({
  ChatInput: ({ onSend, disabled }: { onSend: (t: string) => void; disabled?: boolean }) => (
    <button type="button" disabled={disabled} onClick={() => onSend("plan it")}>send</button>
  ),
}));
vi.mock("./MessageList", () => ({
  MessageList: ({ onApproveSubmit }: { onApproveSubmit: () => void }) => (
    <button type="button" onClick={() => onApproveSubmit()}>approve</button>
  ),
}));
vi.mock("./WelcomeScreen", () => ({ WelcomeScreen: () => null }));
vi.mock("./LoadedBriefView", () => ({ LoadedBriefView: () => null }));
vi.mock("./ProvenanceGraph", () => ({ ProvenanceGraph: () => null }));
vi.mock("./PhaseStrip", () => ({ PhaseStrip: () => null }));
vi.mock("@/components/layout/SidePanel", () => ({ SidePanel: () => null }));
vi.mock("@/components/layout/TopBar", () => ({ TopBar: () => null }));
vi.mock("@/components/memory/DecisionLog", () => ({ DecisionLog: () => null }));
vi.mock("@/components/artifacts/ArtifactColumn", () => ({ ArtifactColumn: () => null }));

const streamMock = vi.mocked(chatStream);
const resumeMock = vi.mocked(chatResume);

/** A stream the test feeds by hand, so the user can act mid-turn. */
function frames() {
  const queue: StreamEvent[] = [];
  let wake: (() => void) | undefined;
  let ended = false;
  const poke = () => { wake?.(); wake = undefined; };
  return {
    async *stream(): AsyncGenerator<StreamEvent> {
      for (;;) {
        if (queue.length > 0) { yield queue.shift()!; continue; }
        if (ended) return;
        await new Promise<void>(resolve => { wake = resolve; });
      }
    },
    finish(...events: StreamEvent[]) { queue.push(...events); ended = true; poke(); },
  };
}

function task(id: string, overrides: Partial<Task> = {}): Task {
  return { id, name: `Task ${id}`, duration: 2, dependencies: [], ...overrides };
}

function complete(tasks: Task[], thread_id = "t-1"): StreamEvent {
  return {
    type: "complete", thread_id, reply: "done", tasks,
    schedule: null, schedule_pre_edit: null, risks: [],
    applied_proposals: [], rejected_proposals: [], people: [],
  };
}

function paused(thread_id = "t-1"): StreamEvent {
  return { type: "awaiting_approval", thread_id, proposals: [] };
}

let app: ReturnType<typeof useApp>;

function Probe() {
  const ctx = useApp();
  useEffect(() => { app = ctx; });
  return null;
}

function renderChat(tasks: Task[]) {
  render(<AppProvider><Probe /><ChatView /></AppProvider>);
  act(() => app.setTasks(tasks));
}

/** Stand-in for typing into the task table. */
function edit(id: string, patch: Partial<Task>) {
  act(() => app.setTasks(app.tasks.map(t => t.id === id ? { ...t, ...patch } : t)));
}

function remove(id: string) {
  act(() => {
    app.setTasks(app.tasks.filter(t => t.id !== id));
    app.noteTaskDeleted(id);
  });
}

async function settle() {
  await waitFor(() => expect(app.isStreaming).toBe(false));
}

beforeEach(() => {
  streamMock.mockReset();
  resumeMock.mockReset();
});

describe("a turn that completes straight away", () => {
  it("keeps an edit typed while the agents were working", async () => {
    const turn = frames();
    streamMock.mockImplementation(() => turn.stream());
    renderChat([task("a"), task("b")]);

    fireEvent.click(screen.getByText("send"));
    edit("a", { name: "Renamed" });
    turn.finish(complete([task("a"), task("b", { duration: 9 })]));
    await settle();

    expect(app.tasks.map(t => [t.id, t.name, t.duration])).toEqual([
      ["a", "Renamed", 2],
      ["b", "Task b", 9],
    ]);
  });

  it("sends a deletion made mid-turn with the next turn, and only that one", async () => {
    const first = frames();
    const second = frames();
    streamMock
      .mockImplementationOnce(() => first.stream())
      .mockImplementationOnce(() => second.stream());
    renderChat([task("a"), task("b"), task("c")]);
    remove("c");

    fireEvent.click(screen.getByText("send"));
    expect(streamMock.mock.calls[0][0].deleted_task_ids).toEqual(["c"]);
    remove("b");
    // The server never heard about b, so it hands it back.
    first.finish(complete([task("a"), task("b")]));
    await settle();

    expect(app.tasks.map(t => t.id)).toEqual(["a"]);
    expect(app.deletedTaskIds).toEqual(["b"]);

    fireEvent.click(screen.getByText("send"));
    const body = streamMock.mock.calls[1][0];
    expect(body.deleted_task_ids).toEqual(["b"]);
    expect(body.current_tasks.map(t => t.id)).toEqual(["a"]);
    second.finish(complete([task("a")]));
    await settle();
  });
});

describe("a turn that pauses for approval", () => {
  it("keeps edits made while it ran and while it waited", async () => {
    const turn = frames();
    const resume = frames();
    streamMock.mockImplementation(() => turn.stream());
    resumeMock.mockImplementation(() => resume.stream());
    renderChat([task("a"), task("b"), task("c")]);
    remove("c");

    fireEvent.click(screen.getByText("send"));
    edit("a", { name: "Renamed" });
    turn.finish(paused());
    await waitFor(() => expect(app.awaitingApproval).toBe(true));
    edit("b", { duration: 5 });

    fireEvent.click(screen.getByText("approve"));
    expect(resumeMock).toHaveBeenCalledWith("t-1", []);
    // Computed from the table the first request posted, plus the agents' row.
    resume.finish(complete([task("a"), task("b"), task("d")]));
    await settle();

    expect(app.tasks.map(t => [t.id, t.name, t.duration])).toEqual([
      ["a", "Renamed", 2],
      ["b", "Task b", 5],
      ["d", "Task d", 2],
    ]);
    // c went out with the request that started this turn; it is recorded now.
    expect(app.deletedTaskIds).toEqual([]);
  });

  it("merges against the gate's own table when no turn of ours opened it", async () => {
    // A demo replay parks a gate on its own thread with its own table; a turn
    // held from earlier must not be mistaken for the one being resumed.
    const turn = frames();
    const resume = frames();
    streamMock.mockImplementation(() => turn.stream());
    resumeMock.mockImplementation(() => resume.stream());
    renderChat([task("a"), task("b")]);
    fireEvent.click(screen.getByText("send"));
    turn.finish(paused("t-1"));
    await waitFor(() => expect(app.awaitingApproval).toBe(true));

    act(() => {
      app.setThreadId("demo");
      app.setTasks([task("x"), task("y")]);
    });
    fireEvent.click(screen.getByText("approve"));
    expect(resumeMock).toHaveBeenCalledWith("demo", []);
    edit("x", { name: "Renamed" });
    resume.finish(complete([task("x"), task("y", { duration: 9 })], "demo"));
    await settle();

    expect(app.tasks.map(t => [t.id, t.name, t.duration])).toEqual([
      ["x", "Renamed", 2],
      ["y", "Task y", 9],
    ]);
  });
});
