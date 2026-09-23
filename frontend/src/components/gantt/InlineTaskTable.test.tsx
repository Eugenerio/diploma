/**
 * Deleting a row has to be reported to the backend, not merely applied here.
 *
 * The bug: the user deleted a task, hit Re-plan, and the Planner put it back —
 * it re-authors the full list from a conversation that still names every task
 * it has ever mentioned. The server cannot tell a deleted id from one the
 * client simply has not caught up with, so the table states the deletion
 * outright and the thread remembers it.
 */

import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { InlineTaskTable } from "./InlineTaskTable";
import type { Task } from "@/lib/types";

function task(id: string, dependencies: string[] = []): Task {
  return { id, name: `Task ${id.toUpperCase()}`, duration: 2, dependencies };
}

function stub(overrides: Record<string, unknown> = {}) {
  return {
    tasks: [task("a"), task("b", ["a"]), task("c", ["b"])],
    setTasks: vi.fn(),
    noteTaskDeleted: vi.fn(),
    schedule: null,
    people: [],
    ...overrides,
  };
}

const state = { current: stub() };

vi.mock("@/context/AppContext", () => ({
  useApp: () => state.current,
}));

beforeEach(() => {
  state.current = stub();
});

function deleteRow(index: number) {
  render(<InlineTaskTable />);
  fireEvent.click(screen.getAllByLabelText("Delete task")[index]);
}

describe("deleting a task", () => {
  it("records the id so the turn can tell the backend", () => {
    deleteRow(2);

    expect(state.current.noteTaskDeleted).toHaveBeenCalledWith("c");
  });

  it("removes the row and any dependency pointing at it", () => {
    state.current = stub({ tasks: [task("a"), task("b", ["a"]), task("c", ["b"])] });

    deleteRow(1);

    const written = state.current.setTasks.mock.calls[0][0] as Task[];
    expect(written.map(t => t.id)).toEqual(["a", "c"]);
    expect(written.find(t => t.id === "c")!.dependencies).toEqual([]);
  });

  it("says the schedule is stale so the user knows to re-plan", () => {
    render(<InlineTaskTable onRequestReplan={vi.fn()} />);
    fireEvent.click(screen.getAllByLabelText("Delete task")[0]);

    expect(screen.getByText(/schedule is stale/i)).toBeInTheDocument();
  });
});

describe("adding a task", () => {
  it("never reuses the id of a task deleted this turn", () => {
    // task_3 was deleted; reusing its id would make the new row look like the
    // deleted one coming back, and the backend would forgive the deletion.
    state.current = stub({ tasks: [task("task_1"), task("task_2")], deletedTaskIds: ["task_3"] });
    render(<InlineTaskTable />);
    fireEvent.click(screen.getByText("+ Add task"));

    const written = state.current.setTasks.mock.calls[0][0] as Task[];
    expect(written.map(t => t.id)).toEqual(["task_1", "task_2", "task_4"]);
  });

  it("does not report a deletion", () => {
    render(<InlineTaskTable />);
    fireEvent.click(screen.getByText("+ Add task"));

    expect(state.current.noteTaskDeleted).not.toHaveBeenCalled();
  });
});
