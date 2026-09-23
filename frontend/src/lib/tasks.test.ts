/**
 * The bug: a user renamed a row while the agents were working, and the rename
 * vanished when the turn finished — the server's list was computed from the
 * table as it stood when the request went out, and it replaced the table
 * wholesale. `rebaseTasks` replays the user's in-flight edits on top of it.
 */

import { describe, expect, it } from "vitest";

import type { Task } from "./types";
import { rebaseTasks } from "./tasks";

function task(id: string, overrides: Partial<Task> = {}): Task {
  return { id, name: `Task ${id}`, duration: 2, dependencies: [], ...overrides };
}

const sent = [task("a"), task("b", { dependencies: ["a"] }), task("c", { dependencies: ["b"] })];

describe("when the table was not touched during the turn", () => {
  it("returns the server list itself", () => {
    const server = [task("a", { duration: 5 }), task("b"), task("d")];
    expect(rebaseTasks(server, sent, sent)).toBe(server);
  });

  it("returns the server list when the table only looks different", () => {
    // Leaving a list cell commits it again, as a fresh array of the same ids.
    const local = sent.map(t => ({ ...t, dependencies: [...t.dependencies] }));
    const server = [task("a", { duration: 5 })];
    expect(rebaseTasks(server, sent, local)).toBe(server);
  });

  it("treats a missing, null and empty assignment as the same thing", () => {
    const withNone = [task("a", { assigned_to: null })];
    const local = [task("a", { assigned_to: [] })];
    const server = [task("a", { assigned_to: ["p1"] })];
    expect(rebaseTasks(server, withNone, local)).toBe(server);
    expect(rebaseTasks(server, [task("a")], local)).toBe(server);
  });
});

describe("a row the user changed during the turn", () => {
  it.each<[string, Partial<Task>]>([
    ["name", { name: "Renamed" }],
    ["duration", { duration: 9 }],
    ["dependencies", { dependencies: ["c"] }],
    ["assigned_to", { assigned_to: ["p2"] }],
  ])("keeps the local row when %s changed", (_field, patch) => {
    const local = sent.map(t => t.id === "b" ? { ...t, ...patch } : t);
    const server = [task("a"), task("b", { duration: 4, assigned_to: ["p1"] }), task("c")];

    const merged = rebaseTasks(server, sent, local);

    expect(merged.find(t => t.id === "b")).toEqual(local[1]);
  });

  it("still takes the server's version of every other row", () => {
    const local = sent.map(t => t.id === "a" ? { ...t, name: "Renamed" } : t);
    const server = [task("a", { duration: 7 }), task("b", { duration: 4 }), task("c")];

    const merged = rebaseTasks(server, sent, local);

    expect(merged.map(t => [t.id, t.name, t.duration])).toEqual([
      ["a", "Renamed", 2],
      ["b", "Task b", 4],
      ["c", "Task c", 2],
    ]);
  });

  it("keeps the edit even when the server dropped the row", () => {
    const local = sent.map(t => t.id === "c" ? { ...t, name: "Keep me" } : t);
    const server = [task("a"), task("b")];

    const merged = rebaseTasks(server, sent, local);

    expect(merged.map(t => t.id)).toEqual(["a", "b", "c"]);
    expect(merged[2].name).toBe("Keep me");
  });
});

describe("a row the user added during the turn", () => {
  it("is kept, after the server rows", () => {
    const local = [...sent, task("task_4", { name: "New task" })];
    const server = [task("a"), task("b"), task("c"), task("d")];

    const merged = rebaseTasks(server, sent, local);

    expect(merged.map(t => t.id)).toEqual(["a", "b", "c", "d", "task_4"]);
  });

  it("wins when the server used the same id, so no id appears twice", () => {
    const local = [...sent, task("task_4", { name: "Mine" })];
    const server = [...sent, task("task_4", { name: "Agent's" })];

    const merged = rebaseTasks(server, sent, local);

    expect(merged.map(t => t.id)).toEqual(["a", "b", "c", "task_4"]);
    expect(merged[3].name).toBe("Mine");
  });
});

describe("a row the user deleted during the turn", () => {
  it("stays deleted even though the server returns it", () => {
    const local = sent.filter(t => t.id !== "b").map(t => ({
      ...t, dependencies: t.dependencies.filter(d => d !== "b"),
    }));
    const server = [task("a"), task("b"), task("c", { dependencies: ["b"] })];

    const merged = rebaseTasks(server, sent, local);

    expect(merged.map(t => t.id)).toEqual(["a", "c"]);
  });

  it("is stripped from every remaining row's dependencies", () => {
    const local = [
      task("a", { name: "Edited", dependencies: ["b"] }),
      task("c"),
      task("task_4", { dependencies: ["b", "a"] }),
    ];
    const server = [task("a"), task("b"), task("c", { dependencies: ["a", "b"] })];

    const merged = rebaseTasks(server, sent, local);

    expect(merged.map(t => [t.id, t.dependencies])).toEqual([
      ["a", []],
      ["c", ["a"]],
      ["task_4", ["a"]],
    ]);
  });

  it("does not count as an edit to the rows that depended on it", () => {
    // The table strips the deleted id from its dependents; that alone must not
    // make c "user-edited" and throw away what the agents did to it.
    const local = [task("a"), task("c")];
    const server = [task("a"), task("b"), task("c", { duration: 1, dependencies: ["b"] })];

    const merged = rebaseTasks(server, sent, local);

    expect(merged.find(t => t.id === "c")).toEqual(task("c", { duration: 1 }));
  });
});

describe("rows the user left alone", () => {
  it("follow the server, in the server's order, including new and removed rows", () => {
    const local = [...sent, task("task_4")];
    const server = [task("d"), task("c", { duration: 3 }), task("a")];

    const merged = rebaseTasks(server, sent, local);

    // b was dropped by the server (say, an accepted delete) and stays gone.
    expect(merged.map(t => [t.id, t.duration])).toEqual([
      ["d", 2], ["c", 3], ["a", 2], ["task_4", 2],
    ]);
  });
});
