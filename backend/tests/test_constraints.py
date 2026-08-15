"""Unit tests for the extract_constraints tool (scheduling/constraints.py)."""
from scheduling.constraints import extract_constraints
from core.memory import Constraint, Preference


def test_budget_detection_pln():
    out = extract_constraints(
        user_message="shorten this with 50k PLN overtime budget",
        source_step_id="s1",
    )
    budget = next((c for c in out["constraints"] if c.kind == "budget"), None)
    assert budget is not None
    assert budget.value["amount"] == 50000
    assert budget.value["currency"] == "PLN"
    assert budget.confidence >= 0.8


def test_budget_detection_eur():
    out = extract_constraints(
        user_message="keep it under €20k",
        source_step_id="s1",
    )
    budget = next((c for c in out["constraints"] if c.kind == "budget"), None)
    assert budget is not None
    assert budget.value["amount"] == 20000
    assert budget.value["currency"] == "EUR"


def test_deadline_detection():
    out = extract_constraints(
        user_message="we need this done by day 60",
        source_step_id="s2",
    )
    deadline = next((c for c in out["constraints"] if c.kind == "deadline"), None)
    assert deadline is not None
    assert deadline.value["day"] == 60


def test_preference_parallelize():
    out = extract_constraints(
        user_message="I prefer to parallelize rather than crash tasks",
        source_step_id="s3",
    )
    prefs = out["preferences"]
    assert any("parallel" in p.statement.lower() for p in prefs)


def test_preference_parallelizing_over_crashing():
    out = extract_constraints(
        user_message="I prefer parallelizing over crashing — propose alternatives.",
        source_step_id="s3b",
    )
    prefs = out["preferences"]
    pref = next((p for p in prefs
                 if p.statement == "user prefers parallelizing over crashing"), None)
    assert pref is not None
    assert pref.weight >= 0.7


def test_no_false_positives():
    out = extract_constraints(
        user_message="what's the critical path?",
        source_step_id="s4",
    )
    assert out["constraints"] == []


def test_dedup_against_existing():
    existing = [
        Constraint(id="c1", kind="budget",
                   value={"amount": 50000, "currency": "PLN"},
                   source_step_id="s0", confidence=0.95)
    ]
    out = extract_constraints(
        user_message="don't forget the 50k PLN budget",
        source_step_id="s5",
        existing_constraints=existing,
    )
    assert out["constraints"] == []


def test_budget_kk_polish_slang():
    # "kk" = milion in PL/RU shorthand; agent UI shows "5 kk" all the time.
    out = extract_constraints(
        user_message="i am extending it to 5 kk",
        source_step_id="s6",
    )
    budget = next((c for c in out["constraints"] if c.kind == "budget"), None)
    assert budget is not None
    assert budget.value["amount"] == 5_000_000
    assert budget.value["currency"] == "PLN"


def test_budget_mln_suffix():
    out = extract_constraints(
        user_message="raise the budget to 5 mln",
        source_step_id="s7",
    )
    budget = next((c for c in out["constraints"] if c.kind == "budget"), None)
    assert budget is not None
    assert budget.value["amount"] == 5_000_000
    assert budget.value["currency"] == "PLN"


def test_budget_decimal_mln():
    out = extract_constraints(
        user_message="the budget is 1.5 mln PLN",
        source_step_id="s7b",
    )
    budget = next((c for c in out["constraints"] if c.kind == "budget"), None)
    assert budget is not None
    assert budget.value["amount"] == 1_500_000
    assert budget.value["currency"] == "PLN"


def test_budget_decimal_comma_mln():
    # Polish decimal comma: "1,5 mln" == 1.5 million.
    out = extract_constraints(
        user_message="we can spend 1,5 mln",
        source_step_id="s7c",
    )
    budget = next((c for c in out["constraints"] if c.kind == "budget"), None)
    assert budget is not None
    assert budget.value["amount"] == 1_500_000


def test_budget_decimal_k_suffix():
    out = extract_constraints(
        user_message="budget 1.5k PLN",
        source_step_id="s7d",
    )
    budget = next((c for c in out["constraints"] if c.kind == "budget"), None)
    assert budget is not None
    assert budget.value["amount"] == 1_500
    assert budget.value["currency"] == "PLN"


def test_budget_million_word():
    out = extract_constraints(
        user_message="we have 5 million for the crash budget",
        source_step_id="s8",
    )
    budget = next((c for c in out["constraints"] if c.kind == "budget"), None)
    assert budget is not None
    assert budget.value["amount"] == 5_000_000


def test_budget_inherits_currency_from_existing():
    # User previously committed an EUR budget; the next casual "5 kk" should
    # stay in EUR rather than silently flipping to PLN.
    existing = [
        Constraint(id="c0", kind="budget",
                   value={"amount": 20000, "currency": "EUR"},
                   source_step_id="s0", confidence=0.95)
    ]
    out = extract_constraints(
        user_message="bump it to 5 kk",
        source_step_id="s9",
        existing_constraints=existing,
    )
    budget = next((c for c in out["constraints"] if c.kind == "budget"), None)
    assert budget is not None
    assert budget.value["amount"] == 5_000_000
    assert budget.value["currency"] == "EUR"


def test_resource_cap_detection_multiple_roles():
    out = extract_constraints(
        user_message="Add resource limits: at most 2 engineers and 1 writer concurrently.",
        source_step_id="s10",
    )
    caps = {c.value["resource"]: c.value["capacity"]
            for c in out["constraints"] if c.kind == "resource_cap"}
    assert caps == {"engineer": 2, "writer": 1}
