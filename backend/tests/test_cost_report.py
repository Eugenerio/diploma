"""Task T2 — the cost report, and its refusal to invent numbers.

The two failure modes worth guarding against are both about fabrication: a
missing price becoming a guessed rate, and a missing token count becoming an
estimate. Most of what follows checks that neither happens.

Offline: the scripted substitute answers every call. No API key, no network.
"""

from __future__ import annotations

import csv
import io
import json
import re

import pytest

from evaluation.cost_report import (
    CSV_COLUMNS,
    CallRecord,
    build,
    collect_calls,
    cost_of,
    load_pricing,
    priced_models,
    render_console,
    render_csv,
    render_tex,
    summarize,
)

EMPTY_PRICING = {"currency": None, "models": {
    "gemini-3.5-flash-lite": {"input_per_1m": None, "output_per_1m": None},
}}

FILLED_PRICING = {"currency": "USD", "models": {
    "m-1": {"input_per_1m": 10.0, "output_per_1m": 30.0,
            "cached_input_per_1m": 2.5,
            "source": "https://example.invalid/pricing", "retrieved_on": "2026-01-01"},
}}


def _record(**kw) -> CallRecord:
    base = dict(
        fixture="f", segment="plan", step_id="s1", agent="planner", node="planner",
        model="m-1", input_tokens=1000, output_tokens=100, reasoning_tokens=10,
        cached_input_tokens=None, attempts=1, round_kind="final", duration_ms=5,
        reported=True, prompt_chars=400, completion_chars=40,
    )
    base.update(kw)
    return CallRecord(**base)


# ---------------------------------------------------------------------------
# The shipped pricing file
# ---------------------------------------------------------------------------

def test_every_configured_price_is_complete_or_absent():
    """The file originally shipped empty, on the principle that an unverified
    rate is worse than none. Prices have since been supplied from the provider's
    page, so the invariant becomes: an entry either carries BOTH prices or is
    treated as unpriced. A half-filled entry would silently cost one side at
    nothing."""
    pricing = load_pricing()
    for model, entry in (pricing.get("models") or {}).items():
        has_input = entry.get("input_per_1m") is not None
        has_output = entry.get("output_per_1m") is not None
        assert has_input == has_output, f"{model}: only one side is priced"
        if has_input:
            assert float(entry["input_per_1m"]) >= 0
            assert float(entry["output_per_1m"]) >= 0


def test_the_pricing_file_asks_for_a_source_and_a_date():
    pricing = load_pricing()
    for entry in pricing["models"].values():
        assert "source" in entry
        assert "retrieved_on" in entry
    assert "currency" in pricing


def test_the_pricing_file_contains_no_secret():
    raw = json.dumps(load_pricing())
    assert not re.search(r"AIza[0-9A-Za-z_\-]{35}", raw)
    assert "api_key" not in raw.lower()


# ---------------------------------------------------------------------------
# Costing
# ---------------------------------------------------------------------------

def test_no_prices_means_no_cost_not_a_zero():
    assert cost_of([_record()], EMPTY_PRICING) is None


def test_cost_is_computed_from_the_supplied_rates():
    # 1000 input at 10/M  = 0.01 ; 100 output at 30/M = 0.003
    assert cost_of([_record()], FILLED_PRICING) == pytest.approx(0.013)


def test_reasoning_tokens_are_not_charged_twice():
    """They are already inside output_tokens and are billed as output."""
    without = cost_of([_record(reasoning_tokens=None)], FILLED_PRICING)
    with_reasoning = cost_of([_record(reasoning_tokens=90)], FILLED_PRICING)
    assert without == with_reasoning


def test_cached_input_is_charged_at_its_own_rate_when_one_is_given():
    # 200 cached at 2.5/M + 800 plain at 10/M + 100 output at 30/M
    got = cost_of([_record(cached_input_tokens=200)], FILLED_PRICING)
    assert got == pytest.approx(200 / 1e6 * 2.5 + 800 / 1e6 * 10 + 100 / 1e6 * 30)


def test_an_unpriced_model_makes_the_whole_total_unavailable():
    """A total that quietly skips what it cannot price looks complete and is not."""
    records = [_record(model="m-1"), _record(model="m-unknown")]
    assert cost_of(records, FILLED_PRICING) is None


def test_calls_without_usage_are_skipped_rather_than_costed_as_zero():
    priced = cost_of([_record(), _record(reported=False, input_tokens=None,
                                         output_tokens=None)], FILLED_PRICING)
    assert priced == pytest.approx(0.013)


# ---------------------------------------------------------------------------
# Summaries
# ---------------------------------------------------------------------------

def test_summary_splits_by_agent_and_segment():
    records = [
        _record(agent="planner", segment="plan"),
        _record(agent="quality", segment="plan", input_tokens=500),
        _record(agent="quality", segment="apply", input_tokens=250),
    ]
    summary = summarize(records, FILLED_PRICING)
    fixture = summary["fixtures"]["f"]
    assert fixture["calls"] == 3
    assert set(fixture["by_agent"]) == {"planner", "quality"}
    assert fixture["by_agent"]["quality"]["calls"] == 2
    assert set(fixture["by_segment"]) == {"plan", "apply"}
    assert fixture["by_segment"]["plan"]["calls"] == 2


def test_totals_are_null_not_zero_when_nothing_was_reported():
    summary = summarize(
        [_record(reported=False, input_tokens=None, output_tokens=None,
                 reasoning_tokens=None)],
        EMPTY_PRICING,
    )
    fixture = summary["fixtures"]["f"]
    assert fixture["calls"] == 1
    assert fixture["calls_missing_usage"] == 1
    assert fixture["input_tokens"] is None
    assert fixture["cost"] is None


def test_summary_names_the_models_that_still_need_a_price():
    summary = summarize([_record(model="m-2")], EMPTY_PRICING)
    assert summary["costs_available"] is False
    assert "m-2" in summary["models_without_a_price"]


def test_character_counts_are_reported_even_with_no_token_data():
    """They are the only size signal available offline — and are not tokens."""
    summary = summarize([_record(reported=False, input_tokens=None,
                                 prompt_chars=1234)], EMPTY_PRICING)
    assert summary["fixtures"]["f"]["prompt_chars"] == 1234


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

def test_csv_has_one_row_per_call_with_the_declared_columns():
    rows = list(csv.reader(io.StringIO(render_csv([_record(), _record(step_id="s2")]))))
    assert rows[0] == CSV_COLUMNS
    assert len(rows) == 3


def test_tex_omits_the_cost_column_when_there_are_no_prices():
    tex = render_tex(summarize([_record()], EMPTY_PRICING))
    # The column header, specifically — the caption legitimately uses the word
    # "Costs" to explain why there is no column.
    assert "& Cost (" not in tex
    assert "no prices have been supplied" in tex
    assert tex.count(r"\begin{tabular}") == tex.count(r"\end{tabular}") == 1
    assert r"\toprule" in tex and r"\bottomrule" in tex


def test_tex_shows_the_cost_column_with_its_currency_once_priced():
    tex = render_tex(summarize([_record()], FILLED_PRICING))
    assert "Cost (USD)" in tex
    assert r"\label{tab:token-cost}" in tex


def test_tex_escapes_special_characters():
    tex = render_tex(summarize([_record(agent="a_b", fixture="x_y")], EMPTY_PRICING))
    for line in tex.splitlines():
        if line.lstrip().startswith("%"):
            continue
        assert not re.search(r"(?<!\\)_", line), line


def test_tex_says_totals_are_a_lower_bound_when_calls_went_unmeasured():
    tex = render_tex(summarize(
        [_record(), _record(reported=False, input_tokens=None)], EMPTY_PRICING))
    assert "lower bound" in tex


def test_console_output_states_plainly_what_is_unavailable():
    text = render_console(summarize(
        [_record(reported=False, input_tokens=None)], EMPTY_PRICING))
    assert "TOKENS UNAVAILABLE" in text
    assert "COSTS UNAVAILABLE" in text
    assert "Nothing has been estimated" in text
    assert "No rate has been guessed" in text


# ---------------------------------------------------------------------------
# End to end, offline
# ---------------------------------------------------------------------------

def test_the_report_runs_offline_on_a_real_fixture(tmp_path):
    summary = build(tmp_path, fixtures=["construction"])

    assert (tmp_path / "calls.csv").is_file()
    assert (tmp_path / "summary.json").is_file()
    assert (tmp_path / "cost-summary.tex").is_file()

    fixture = summary["fixtures"]["construction"]
    assert fixture["calls"] > 0
    assert set(fixture["by_segment"]) == {"plan", "reach gate", "apply"}
    # The substitute reports no usage, so every count must be null — and the
    # report must say so rather than showing zeros as though measured.
    assert fixture["input_tokens"] is None
    assert fixture["calls_missing_usage"] == fixture["calls"]
    assert summary["costs_available"] is False
    # …but the call structure and the sizes are real measurements.
    assert fixture["prompt_chars"] > 0
    assert set(fixture["by_agent"]) >= {"planner", "scheduler", "quality"}


def test_the_offline_report_never_writes_a_number_into_a_token_column(tmp_path):
    build(tmp_path, fixtures=["event_planning"])
    rows = list(csv.DictReader((tmp_path / "calls.csv").open()))
    assert rows
    for row in rows:
        assert row["input_tokens"] == "", "an unmeasured token count must stay empty"
        assert row["output_tokens"] == ""
        assert row["reported"] == "False"
        assert int(row["prompt_chars"]) > 0


def test_collect_calls_labels_every_segment(tmp_path):
    records = collect_calls("construction")
    assert {r.segment for r in records} == {"plan", "reach gate", "apply"}
    assert all(r.step_id for r in records)
    assert all(r.attempts >= 1 for r in records)


# ---------------------------------------------------------------------------
# The configured prices (T2 follow-up: they are now filled in)
# ---------------------------------------------------------------------------

def test_the_configured_price_carries_its_source_and_date():
    """A number in a thesis needs provenance. Whatever the rate is, it must say
    where it came from and when it was read."""
    pricing = load_pricing()
    priced = priced_models(pricing)
    assert priced, "prices are expected to be configured now"
    assert pricing["currency"], "the currency must be stated, not assumed"
    for model, entry in priced.items():
        assert entry.get("source", "").startswith("http"), model
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", entry.get("retrieved_on") or ""), model
        assert entry.get("tier"), f"{model}: which pricing column this came from"


def test_prices_alone_do_not_produce_a_cost_without_measured_tokens():
    """The trap this closes: prices configured, scripted substitute answering, so
    summing yields 0.0 and reads as "these turns are free"."""
    pricing = load_pricing()
    priced_model = next(iter(priced_models(pricing)))
    unmeasured = [_record(model=priced_model, reported=False,
                          input_tokens=None, output_tokens=None)]
    assert cost_of(unmeasured, pricing) is None

    summary = summarize(unmeasured, pricing)
    assert summary["prices_configured"] is True
    assert summary["costs_available"] is False
    assert summary["fixtures"]["f"]["cost"] is None
    assert "no call reported any tokens" in render_console(summary)


def test_a_measured_call_is_costed_at_the_configured_rate():
    pricing = load_pricing()
    model = next(iter(priced_models(pricing)))
    entry = priced_models(pricing)[model]
    got = cost_of([_record(model=model, input_tokens=1_000_000,
                           output_tokens=1_000_000, cached_input_tokens=None)], pricing)
    assert got == pytest.approx(
        float(entry["input_per_1m"]) + float(entry["output_per_1m"])
    )
