# LLM-supported project scheduling

A planning assistant in which six LLM agents — Planner, Modeler, Scheduler, Quality,
Sprint Coach and Explainer — cooperate over a shared blackboard to turn a project
description into a defensible schedule. The Planner drafts the work breakdown, the
Modeler commits to a scheduling model (CPM, RCPSP, PERT or crash optimisation) and
records why, the Scheduler runs the corresponding exact solver, the Quality agent applies
deterministic risk rules and then critiques the Sprint Coach's improvement proposals, and
the Explainer writes the answer with a provenance chain back to the artefacts it rests on.
The agents are orchestrated by a LangGraph state machine that **stops and waits for the
user** before any proposal changes the committed schedule: the arithmetic is done by exact
solvers (OR-Tools CP-SAT for RCPSP, a linear program for crashing), never by the model,
and every change is applied only on an explicit human decision. FastAPI backend,
Next.js frontend.

- **Reproduce a full session without an API key:** [`demo/README.md`](demo/README.md)
- **Generated session traces:** [`docs/traces/`](docs/traces/) · **API table:** [`docs/api/`](docs/api/)
- **Screenshots:** [`docs/figures/session/`](docs/figures/session/)

---

## Prerequisites

| | Version used | Notes |
|---|---|---|
| Python | 3.13.12 | `backend/pyproject.toml` requires ≥ 3.12 |
| Node.js | 24.12 | anything supporting Next.js 16 |
| [uv](https://docs.astral.sh/uv/) | 0.11 | optional; `pip` + `venv` works too |
| A Gemini API key | — | **not needed** for the demo session, the traces, the evaluation harness or the tests |

## Setup

```bash
git clone <this repository> && cd diploma

# backend
cd backend
uv sync                      # or: python -m venv .venv && .venv/bin/pip install -e .
cd ..

# frontend
cd frontend && npm install && cd ..

# configuration — copy the template and fill in your key
cp .env.example .env
```

`.env.example` documents every variable the system reads, with a safe default for each.
The only one you must set for live use is `GEMINI_API_KEY`.

## Running it

```bash
# terminal 1 — API on :8000
cd backend && uv run python main.py

# terminal 2 — UI on :3000
cd frontend && npm run dev
```

Then open <http://localhost:3000>. Or use the shortcuts: `make backend`, `make frontend`.

If you have no key, press **Load demo project** — that replays a complete pre-computed
session, approval gate included, with no model calls at all.

## Getting a Gemini API key, and what the free tier means here

1. Sign in at <https://aistudio.google.com/apikey> and create a key.
2. Put it in `.env` as `GEMINI_API_KEY=...`. Restart the backend.

**This system is chatty by design, so the free tier runs out faster than you would
expect.** The counts below are measured, not estimated — each agent that uses a tool needs
two model round-trips: one to emit the tool call, one to write its answer after seeing the
result.

| Interaction | Model calls | Where they go |
|---|---:|---|
| Plan a project from scratch | **9** | Planner 2, Modeler 2, Scheduler 2, Quality 2, Explainer 1 |
| "Shorten it" — up to the approval gate | **9** | Planner 1, Modeler 2, Scheduler 2, Quality 2, Sprint Coach 2 |
| Approving proposals (the resumed half) | **3** | Quality 2, Explainer 1. The Scheduler re-runs its solver deterministically and the Sprint Coach short-circuits, so neither calls the model |
| Follow-up chat suggestions | **+1 per turn** | one call to `/api/suggestions`; set `SUGGESTIONS_ENABLED=false` to skip it |

So a complete *plan → propose → approve → apply* interaction costs about **12 agent calls,
plus 2 suggestion calls ≈ 14 model calls**. A free-tier key with a per-day request quota of
*N* therefore allows roughly **N ÷ 14** such interactions per day — and the per-minute
limit will usually bite first, because those 14 calls are made back to back in a few
seconds.

Rather than quote quota numbers that change, read yours off the system: when a limit is
hit, the error card states it verbatim ("The request limit for this API key has been
reached (15 requests per minute)…"), because the figure comes from the provider's own
response. Two things make that survivable:

- Per-minute limits are retried automatically — three attempts, exponential backoff from
  2 s, capped at 30 s total. Per-day limits and auth failures are not retried, because
  neither clears.
- A rate-limited turn is **not** wasted. The deterministic fallbacks still compute the
  schedule and the proposals, so you still reach the approval gate; you get the error as a
  card beside the answer, not instead of it.

To evaluate the system while spending nothing, use the demo replay and set
`SUGGESTIONS_ENABLED=false`.

## Tests

```bash
cd backend && python -m pytest tests -q     # or: make test
cd frontend && npm test                     # or: make test-frontend
```

No test needs an API key or network access. `backend/tests/conftest.py` strips
`GEMINI_API_KEY` and `GOOGLE_API_KEY` for the whole session, so a test that tried to reach
the provider fails rather than quietly spending quota; the agents run against the `FakeLLM`
substitute in `backend/agents/llm.py`.

`make check` additionally verifies that the generated `docs/api/` files match the current
API.

## The demo sessions

Full instructions in [`demo/README.md`](demo/README.md). In short:

```bash
make traces     # export session traces for all three fixtures → docs/traces/
make eval       # re-run the offline evaluation harness → backend/results/eval.json
make openapi    # regenerate docs/api/openapi.json + endpoints.tex
```

Three problems are checked in: the 24-task construction project (655 days, RCPSP), a
12-task conference event (19 days) and a 16-task software build (47 days). All three are
reproducible — CP-SAT is pinned to a single worker and a fixed seed, so the same input
gives the same schedule every time.

## Repository layout

| Path | Role |
|---|---|
| `backend/agents/` | The six agents, the LangGraph state machine (`graph.py`), the shared `AgentState`, the tool registry, and the LLM wrapper with its typed error handling and bounded retry |
| `backend/scheduling/` | The deterministic engine: CPM, RCPSP (CP-SAT), PERT, crash optimisation, resource levelling, risk rules, proposal generation and critique. **Depends on nothing above it** — no imports from `agents/` or `routes/` |
| `backend/core/` | Typed models (`models.py`), the blackboard, working memory, persistence, the in-memory brief cache |
| `backend/routes/` | The HTTP surface: SSE chat, demo replay, report, memory, suggestions, brief upload |
| `backend/evaluation/` | Offline harness, the three checked-in fixtures, the shared session runner and the trace exporter |
| `backend/scripts/` | `run_eval.py`, `export_openapi.py`, figure and diagram generation |
| `backend/tests/` | The backend suite — offline, no API key |
| `frontend/src/components/` | UI by area: `chat/`, `approval/`, `gantt/`, `charts/`, `artifacts/`, `timeline/`, `layout/` |
| `frontend/src/lib/` | Typed mirrors of the backend models, the SSE client, formatting helpers |
| `frontend/src/context/` | `AppContext` — the single client-side store |
| `docs/` | `traces/` (generated session traces), `api/` (generated OpenAPI + endpoint table), `figures/` (screenshots), `findings/` (the A0 quota diagnosis and the C1 secret audit) |
| `demo/` | How to reproduce every session |
| `data/`, `experiments/`, `notebooks/` | Benchmark inputs and exploratory work supporting the evaluation chapter |

`PROGRESS.md`, `DISCREPANCIES.md`, `QUESTIONS.md` and `CHANGES_FOR_THESIS.md` track the
supervisor-review remediation and the handover back to the thesis text.

## Licence

MIT — see [`LICENSE`](LICENSE).

The licence covers the source code. It does not cover the thesis text itself, and it does
not override your university's rules on thesis ownership.
