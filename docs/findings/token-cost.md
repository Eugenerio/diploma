# Token usage and cost — what is measured, and what is not

Deliverable of tasks T1 and T2. Nothing here is written into the thesis; this file
and `docs/cost/cost-summary.tex` are what the text side should draw on.

**Read this first: there are no token numbers yet, and none have been invented.**
The offline harness answers every model call with a scripted substitute, which has no
usage metadata to report. Token counts can only come from a live run against the
provider — see §5. What *is* measured offline is the call structure and the exact size
of every request, and that already answers most of the questions the task asks.

Regenerate everything below with:

```bash
cd backend && python -m evaluation.cost_report --out ../docs/cost/
```

---

## 1. What the tooling now records

Per model call (`core.blackboard.TokenUsage`, attached to the blackboard artefact the
call produced, so it flows through the existing typed-artefact machinery to the UI and
the trace):

| Field | Source |
|---|---|
| `input_tokens` | Gemini `prompt_token_count` |
| `output_tokens` | Gemini `candidates_token_count` **+ `thoughts_token_count`** |
| `reasoning_tokens` | Gemini `thoughts_token_count` |
| `cached_input_tokens` | Gemini `cached_content_token_count` |
| `model` | Gemini `model_version` — what actually answered, not what was asked for |
| `agent`, `node`, `round_kind`, `duration_ms`, `attempts`, `reported` | recorded by the wrapper |
| `prompt_chars`, `completion_chars` | exact characters sent/received — **not tokens** |

Field names were read off the installed SDK (langchain-core 1.2, langchain-google-genai
4.2), not assumed.

**Two properties that are easy to get wrong, and are worth stating in the thesis:**

1. **`output_tokens` already includes `reasoning_tokens`.** The wrapper adds
   `thoughts_token_count` into the output count, and the provider bills thinking tokens
   at the output rate. Reasoning is a *subset* of output, never an addend. Anything that
   adds them together overstates cost. `cost_report.py` prices output once, and a test
   pins that.
2. **A retried call is one logical call.** The A1 retry path can make up to three
   provider round-trips for one call; the record folds them into a single entry whose
   `attempts` says how many were made and whose counts are the sum of the attempts that
   actually reached the provider. Counting each attempt separately would inflate both
   the call count and the tokens.

A call the provider reported nothing for is stored with `reported: false` and every
count `null`. Never zero, never estimated.

## 2. Measured call structure — all three fixtures

19 model calls per fixture, identically distributed, across three billable segments:

| Segment | Calls | What runs |
|---|---:|---|
| plan | 7 | the fixture's own turn: Planner → Modeler → Scheduler → Quality → Explainer |
| reach gate | 9 | the optimisation turn up to `await_approval`, adding Sprint Coach |
| apply | 3 | the resumed run: Quality re-checks, Explainer answers |
| **total** | **19** | |

Per agent (identical call counts across all three fixtures):

| Agent | Calls | Share of calls |
|---|---:|---:|
| Quality | 6 | 32 % |
| Scheduler | 4 | 21 % |
| Modeler | 3 | 16 % |
| Planner | 2 | 11 % |
| Sprint Coach | 2 | 11 % |
| Explainer | 2 | 11 % |

## 3. Measured request size — and why it matters

Characters sent per agent. **These are characters, not tokens**, and must not be
converted: the ratio varies by language, whitespace and tokenizer version. They are
reported because they are the only size signal obtainable without spending quota, and
because the *shape* they reveal is the answer to the task's question.

### construction (24 tasks)

| Agent | Calls | Chars in | Chars in **per call** | Chars out |
|---|---:|---:|---:|---:|
| Sprint Coach | 2 | 58,133 | **29,066** | 38 |
| Explainer | 2 | 23,610 | 11,805 | 86 |
| Scheduler | 4 | 21,522 | 5,380 | 63 |
| Quality | 6 | 20,840 | 3,473 | 97 |
| Planner | 2 | 12,455 | 6,228 | 70 |
| Modeler | 3 | 8,246 | 2,749 | 68 |
| **Total** | **19** | **144,806** | 7,621 | 422 |

`event_planning`: 105,992 chars in over the same 19 calls; `software`: 116,256. Same
ordering in all three, Sprint Coach first every time.

### Which agent dominates, and why

**Input is dominated by Sprint Coach** — 40 % of all characters sent from 11 % of the
calls, at 29,066 characters per call, 8× the Quality agent's 3,473. This is exactly the
pattern the task asks about: an agent that makes few calls but ships a large state
snapshot in each one. Sprint Coach's prompt carries the full task list, the committed
schedule and the risk list, because it must reason about the whole plan to propose edits
to it. Quality, by contrast, calls six times with a small prompt each.

Two structural amplifiers make it worse than the per-call figure suggests: the size
scales with the *project*, not the conversation (construction, at 24 tasks, sends 85 %
more than the 12-task event fixture), and the tool-call loop resends the growing
conversation on the next round.

**Output is negligible in this scripted run** — 422 characters against 144,806 in, a
ratio of ~1:340. That number is an artefact of the substitute, whose scripted replies
are a few words long; a real Explainer answer is paragraphs. It cannot be used to
characterise the real input/output split. It does, however, support the qualitative
claim that this system is heavily input-weighted: the deterministic solvers do the
arithmetic and the agents mostly *read* state.

## 4. Is "per call" a fair proxy for cost?

**No, and the thesis should not use it as one.** Per-call figures are misleading here in
three separate ways:

1. **Calls are not interchangeable.** Cost per call ranges from 2,749 characters
   (Modeler) to 29,066 (Sprint Coach) — an order of magnitude. Counting calls treats
   those as equal.
2. **The rank order inverts.** Quality makes the most calls (6, 32 %) but sends less
   than Sprint Coach, which makes 2. A reader given call counts would name the wrong
   agent as the expensive one.
3. **Calls do not scale with the problem, input does.** All three fixtures make exactly
   19 calls; their input differs by 37 %. A per-call figure is blind to project size,
   which is the main driver.

The existing README figure — ~14 model calls for a full plan → approve → apply
interaction — remains correct as a *quota* statement, because free-tier limits are
counted in requests. It is fine for "how many turns per day can I make". It is not a
cost proxy, and the two should be distinguished wherever the thesis uses it.

## 5. What this measurement cannot establish

- **Any token count.** The scripted substitute reports no usage metadata, so all 57
  calls across the three fixtures are recorded with `reported: false` and null counts.
  `calls.csv` has empty token columns and the report says so in as many words.
- **Any cost.** `backend/evaluation/pricing.json` ships with null prices deliberately.
  Until it is filled in from the provider's pricing page — with `source` and
  `retrieved_on` — the report prints tokens only. It never guesses a rate, and if any
  model in the data lacks a price the whole total is withheld rather than silently
  computed over a subset.
- **The real input/output ratio**, for the reason in §3.
- **Cache behaviour.** `cached_input_tokens` is recorded but is always null offline.
  Since consecutive calls in a tool loop resend a growing prefix, cache reads could
  materially change the real cost, in either direction.
- **Model identity.** `models_seen` is empty: with no live call, nothing reports a
  `model_version`. **No usage has been recorded from a live run, so there is no model id
  and no date to quote.** The task's option of checking in recorded usage was not
  exercised — doing so requires a live run, which spends the owner's quota and was not
  authorised.

### To obtain the real numbers

```bash
cd backend
python -m evaluation.cost_report --live --out ../docs/cost/
```

Needs `GEMINI_API_KEY` and spends roughly 57 model calls of quota. Afterwards, record in
this file **the model id from the `model` column and the date of the run** — a token
count from one model version is not valid for another, and Gemini aliases resolve to
dated builds that change underneath the alias.

Then fill in `pricing.json` and re-run to get costs.

## 6. Files

| File | Contents |
|---|---|
| `docs/cost/calls.csv` | one row per model call, all three fixtures |
| `docs/cost/summary.json` | totals, per agent, per segment, per fixture |
| `docs/cost/cost-summary.tex` | `booktabs` table for the thesis; omits the cost column and says why while prices are absent |
| `backend/evaluation/pricing.json` | prices, to be filled in by the repository owner |
| `backend/evaluation/cost_report.py` | the generator |
