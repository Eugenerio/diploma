"""Integration test for the bounded one-round debate.

Scenario:
- memory has a budget constraint of 100 PLN
- Sprint Coach proposes a crash (real propose_edits tool, budget=0 →
  DEFAULT_BUDGETS=[5000,15000,40000]) that far exceeds the 100 PLN limit
- Quality-B files a HIGH cost_exceeds_budget Concern on the first proposal
- coach_revise fires once (halves cost), sets debate_rounds=1
- Quality-B re-runs on the revised proposals (round=1)
- _after_quality_b: debate_rounds==1 → cannot re-enter coach_revise → routes to await_approval
- debate_rounds == 1, no third round
"""
from langgraph.checkpoint.memory import MemorySaver

from agents.graph import build_graph
from agents.llm import FakeLLM, ToolCall
from agents.state import new_initial_state
from core.memory import Constraint, WorkingMemory
from core.models import Task


def _budget_memory():
    return WorkingMemory(constraints=[
        Constraint(
            id="c1",
            kind="budget",
            value={"amount": 100, "currency": "PLN"},
            source_step_id="user",
            confidence=0.95,
        )
    ])


def test_debate_round_fires_and_stops_at_one():
    """Sprint Coach's initial proposal exceeds budget → Quality-B flags HIGH →
    coach_revise emits a halved-cost revision (debate_rounds=1) →
    Quality-B re-runs at round=1 → routes to await_approval (hard cap enforced).
    """

    # LLM invocation order in the graph for this scenario:
    #   planner    → _final (tasks already in state; planner emits no tool calls)
    #   modeler    → _final (also skips tools)
    #   scheduler  → compute_cpm, _final
    #   quality_a  → analyze_risks, _final
    #   sprint_coach (propose) → propose_edits(strategies=["crash"]), _final
    #   quality_b  → deterministic; NO LLM slot
    #   coach_revise → deterministic; NO LLM slot
    #   quality_b  → deterministic; NO LLM slot (second pass, rounds=1)
    #   await_approval → INTERRUPT (no LLM)
    #
    # The LLM passes budget=50000 explicitly — this models the "LLM forgot the
    # user's tight memory budget and used a much larger one" failure case.
    # Sprint Coach's auto-budget-injection only fires when the LLM passes 0;
    # an explicit non-zero budget is treated as an intentional override, so
    # the proposals come back at cost_delta ≤ 50000 (>> 100 PLN) and the
    # debate machinery fires as expected.

    script = [
        # planner
        ToolCall(name="_final", text="planner done"),
        # modeler
        ToolCall(name="_final", text="modeler picked cpm"),
        # scheduler
        ToolCall(name="compute_cpm", args={}),
        ToolCall(name="_final", text="scheduler: 10 days"),
        # quality_a
        ToolCall(name="analyze_risks", args={}),
        ToolCall(name="_final", text="quality_a: zero-slack risk on a"),
        # sprint_coach (propose mode) — passes a large budget despite memory's 100 PLN
        ToolCall(name="propose_edits", args={"strategies": ["crash"], "budget": 50000}),
        ToolCall(name="_final", text="coach: proposed crash"),
        # NOTE: quality_b (critique), coach_revise, and second quality_b
        # are all deterministic — they never call the LLM.
        # await_approval fires an interrupt; no LLM slot needed.
    ]

    # Task "a" with duration=10 so crash optimization has room to work.
    tasks = [Task(id="a", name="Alpha", duration=10, dependencies=[])]

    state = new_initial_state(
        message="shorten this quickly",
        current_tasks=tasks,
    )
    state["memory"] = _budget_memory()
    state["optimize_intent"] = True

    # Use a fresh MemorySaver so the graph can pause at await_approval and we
    # can inspect the paused state via g.get_state().
    cp = MemorySaver()
    shared_llm = FakeLLM(script=script)
    g = build_graph(
        llm_factory=lambda: shared_llm,
        existing_checkpointer=cp,
    )
    thread = {"configurable": {"thread_id": "debate-test"}}

    # Invoke until interrupted at await_approval.
    # LangGraph returns state-at-interrupt when a checkpointed graph pauses.
    result = g.invoke(state, config=thread)

    # ------------------------------------------------------------------
    # Primary assertion: debate_rounds must be exactly 1 after coach_revise
    # ------------------------------------------------------------------
    paused = g.get_state(thread)
    paused_values = paused.values

    assert paused_values.get("debate_rounds") == 1, (
        f"debate_rounds = {paused_values.get('debate_rounds')}, expected 1"
    )

    # ------------------------------------------------------------------
    # At least one Proposal carries revision_of == the original proposal id
    # ------------------------------------------------------------------
    proposals = paused_values.get("proposals") or []
    assert proposals, "Expected at least one proposal in paused state"

    # The original proposal (round=0) is the first one emitted by sprint_coach
    orig_ids = [p.id for p in proposals if p.round == 0]
    assert orig_ids, f"No round-0 proposal found; proposals={[(p.id, p.round) for p in proposals]}"
    orig_id = orig_ids[0]

    revisions = [p for p in proposals if getattr(p, "revision_of", None) == orig_id]
    assert len(revisions) >= 1, (
        f"Expected at least 1 revised proposal (revision_of={orig_id!r}), "
        f"got {[(p.id, p.revision_of) for p in proposals]}"
    )
    rev = revisions[0]
    assert rev.round == 1, f"Revised proposal round={rev.round}, expected 1"

    # Cost must be halved from the original
    orig = next(p for p in proposals if p.id == orig_id)
    assert rev.impact.cost_delta == orig.impact.cost_delta / 2.0, (
        f"Revised cost {rev.impact.cost_delta} != half of original {orig.impact.cost_delta}"
    )

    # ------------------------------------------------------------------
    # Blackboard: Concern artifacts at most at rounds 0 and 1 — no round-2
    # ------------------------------------------------------------------
    bb = paused_values.get("blackboard") or []
    concern_arts = [a for a in bb if getattr(a, "kind", None) == "Concern"]
    rounds_seen = {a.payload.get("round", 0) for a in concern_arts}
    assert 2 not in rounds_seen, (
        f"Unexpected round-2 concerns on blackboard; rounds_seen={rounds_seen}"
    )

    # Sanity: the graph should be paused at await_approval (not explainer).
    # paused.next is a tuple of node names, e.g. ('await_approval',).
    next_nodes = paused.next or ()
    assert "await_approval" in next_nodes, (
        f"Expected graph paused at await_approval, next={next_nodes}"
    )
