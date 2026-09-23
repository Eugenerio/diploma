/**
 * Task A2 — the approval gate must be impossible to miss.
 *
 * The supervisor's report was that nothing on screen said the system had
 * stopped and was waiting for him. These tests hold the heading, the per-card
 * controls and the submit label to that standard.
 */

import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ProposalList } from "./ProposalList";
import { appStub, makeProposal } from "./appStub";
import type { Proposal } from "@/lib/types";

const state = { current: appStub() };

vi.mock("@/context/AppContext", () => ({
  useApp: () => state.current,
}));

const HEADING =
  "Awaiting your approval — the schedule will not change until you decide.";

beforeEach(() => {
  state.current = appStub();
});

function renderList(overrides: Record<string, unknown> = {}) {
  state.current = appStub(overrides);
  return render(<ProposalList onSubmit={vi.fn()} />);
}

describe("the approval header", () => {
  it("renders whenever the proposal list is non-empty and the thread is interrupted", () => {
    renderList({ proposals: [makeProposal("P-1"), makeProposal("P-2")] });

    expect(screen.getByTestId("approval-gate-heading")).toHaveTextContent(HEADING);
    expect(screen.getAllByTestId("proposal-card")).toHaveLength(2);
  });

  it("is a heading, so it is reachable without reading the whole column", () => {
    renderList({ proposals: [makeProposal("P-1")] });
    expect(
      screen.getByRole("heading", { name: HEADING }),
    ).toBeDefined();
  });

  it("does not render when the thread is not interrupted", () => {
    renderList({ awaitingApproval: false, proposals: [makeProposal("P-1")] });
    expect(screen.queryByTestId("approval-gate")).toBeNull();
  });

  it("does not render when there are no proposals", () => {
    renderList({ proposals: [] });
    expect(screen.queryByTestId("approval-gate")).toBeNull();
  });
});

describe("per-proposal controls", () => {
  it("offers an explicit Accept and Reject on every card", () => {
    renderList({ proposals: [makeProposal("P-1"), makeProposal("P-2")] });
    expect(screen.getAllByRole("button", { name: /Accept/ })).toHaveLength(2);
    expect(screen.getAllByRole("button", { name: /Reject$/ })).toHaveLength(2);
  });

  it("states the effect of accepting in days and money", () => {
    renderList({
      proposals: [makeProposal("P-1", { duration_delta: -4, cost_delta: 120000 })],
    });
    expect(screen.getByTestId("proposal-effect")).toHaveTextContent(
      "If accepted: −4 days, +120,000 PLN",
    );
  });

  it("reflects the current decision on the pressed control", () => {
    renderList({
      proposals: [makeProposal("P-1")],
      decisions: { "P-1": true },
    });
    expect(screen.getByRole("button", { name: /Accept/ })).toHaveAttribute(
      "aria-pressed", "true",
    );
    expect(screen.getByRole("button", { name: /Reject$/ })).toHaveAttribute(
      "aria-pressed", "false",
    );
  });
});

describe("an edit proposal", () => {
  // A change to the user's own table asked for in chat, gated like any other.
  const edit: Proposal = {
    ...makeProposal("P-1", { duration_delta: 2, cost_delta: 0 }),
    kind: "edit",
    summary: "Rename T3 and add a QA pass after it",
    rationale: "You asked for T3 to be called Integration and for testing to follow it.",
    mutations: [
      { op: "rename", task_id: "T3", payload: { name: "Integration" } },
      { op: "add_task", task_id: "T9", payload: { name: "QA pass", duration: 2, dependencies: ["T3"] } },
    ],
  };

  it("renders its summary, rationale and effect", () => {
    renderList({ proposals: [edit] });

    expect(screen.getByTestId("proposal-card")).toHaveTextContent(
      "P-1 · Rename T3 and add a QA pass after it",
    );
    expect(screen.getByText(edit.rationale)).toBeInTheDocument();
    expect(screen.getByTestId("proposal-effect")).toHaveTextContent(
      "If accepted: +2 days, no extra cost",
    );
  });

  it("offers Accept and Reject like any other proposal", () => {
    renderList({ proposals: [edit] });

    expect(screen.getByRole("button", { name: /Accept/ })).toBeEnabled();
    expect(screen.getByRole("button", { name: /Reject$/ })).toBeEnabled();
  });
});

describe("the submit control", () => {
  it("is disabled until every proposal has a decision, and says how many are left", () => {
    renderList({
      proposals: [makeProposal("P-1"), makeProposal("P-2")],
      decisions: { "P-1": true },
    });

    expect(screen.getByTestId("approval-submit")).toBeDisabled();
    expect(screen.getByTestId("approval-remaining")).toHaveTextContent(
      "1 of 2 still undecided.",
    );
  });

  it("is labelled with what it will do once every proposal is decided", () => {
    renderList({
      proposals: [makeProposal("P-1"), makeProposal("P-2"), makeProposal("P-3")],
      decisions: { "P-1": true, "P-2": true, "P-3": false },
    });

    const submit = screen.getByTestId("approval-submit");
    expect(submit).toBeEnabled();
    expect(submit).toHaveTextContent("Apply 2 accepted proposals");
  });

  it("says so plainly when the decision is to reject everything", () => {
    renderList({
      proposals: [makeProposal("P-1"), makeProposal("P-2")],
      decisions: { "P-1": false, "P-2": false },
    });

    const submit = screen.getByTestId("approval-submit");
    expect(submit).toBeEnabled();
    expect(submit).toHaveTextContent("Continue — reject all 2");
  });

  it("uses the singular when exactly one proposal is accepted", () => {
    renderList({
      proposals: [makeProposal("P-1")],
      decisions: { "P-1": true },
    });
    expect(screen.getByTestId("approval-submit")).toHaveTextContent(
      "Apply 1 accepted proposal",
    );
  });
});
