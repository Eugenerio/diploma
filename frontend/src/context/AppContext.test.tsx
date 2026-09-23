/**
 * Recorded deletions ride along with the next turn and are forgotten once that
 * turn lands. The bug: landing a turn forgot every deletion, including ones the
 * user made after the request went out, so those were never sent at all.
 */

import { act, renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { AppProvider, useApp } from "./AppContext";

function renderApp() {
  return renderHook(() => useApp(), { wrapper: AppProvider });
}

describe("forgetting recorded deletions", () => {
  it("forgets only the ids it is given", () => {
    const { result } = renderApp();
    act(() => {
      result.current.noteTaskDeleted("a");
      result.current.noteTaskDeleted("b");
      result.current.noteTaskDeleted("c");
    });

    act(() => result.current.forgetDeletedTaskIds(["a", "c"]));

    expect(result.current.deletedTaskIds).toEqual(["b"]);
  });

  it("leaves the list alone when none of the ids are recorded", () => {
    const { result } = renderApp();
    act(() => result.current.noteTaskDeleted("a"));
    const before = result.current.deletedTaskIds;

    act(() => result.current.forgetDeletedTaskIds(["z"]));

    expect(result.current.deletedTaskIds).toBe(before);
  });

  it("still has a way to forget everything, for resets", () => {
    const { result } = renderApp();
    act(() => {
      result.current.noteTaskDeleted("a");
      result.current.noteTaskDeleted("b");
    });

    act(() => result.current.clearDeletedTaskIds());

    expect(result.current.deletedTaskIds).toEqual([]);
  });
});
