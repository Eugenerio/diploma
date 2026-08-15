"""Generate thesis diagrams from the live LangGraph and from static Mermaid.

Outputs are written to ../figures/ at the repo root:
  - langgraph_topology.mmd / .png — auto-generated from agents.graph.build_graph()
  - approval_sequence.mmd / .png — HITL approval round-trip sequence diagram
  - architecture_layers.mmd / .png — layered system architecture diagram

PNG rendering uses mermaid.ink (no local Graphviz or Node toolchain required).
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIG_DIR = ROOT / "figures"
sys.path.insert(0, str(ROOT / "backend"))


def write_pair(stem: str, mermaid: str, png_bytes: bytes | None) -> None:
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    (FIG_DIR / f"{stem}.mmd").write_text(mermaid, encoding="utf-8")
    if png_bytes:
        (FIG_DIR / f"{stem}.png").write_bytes(png_bytes)
        print(f"  wrote {stem}.mmd ({len(mermaid)} chars) + {stem}.png ({len(png_bytes)} bytes)")
    else:
        print(f"  wrote {stem}.mmd ({len(mermaid)} chars); PNG skipped")


def render_mermaid_png(mermaid: str) -> bytes | None:
    """Render mermaid source to PNG. Tries mermaid.ink then kroki.io."""
    import base64
    import urllib.request
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
        ),
        "Accept": "image/png,*/*",
    }
    # 1. mermaid.ink
    enc = base64.urlsafe_b64encode(mermaid.encode("utf-8")).decode("ascii")
    for url in (
        f"https://mermaid.ink/img/{enc}?type=png&bgColor=white",
        f"https://mermaid.ink/img/pako:{enc}?type=png&bgColor=white",
    ):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.read()
        except Exception as e:
            print(f"    mermaid.ink {url[:60]}... failed: {e}")
    # 2. kroki.io — POST raw source, returns PNG
    try:
        req = urllib.request.Request(
            "https://kroki.io/mermaid/png",
            data=mermaid.encode("utf-8"),
            headers={**headers, "Content-Type": "text/plain"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read()
    except Exception as e:
        print(f"    kroki.io failed: {e}")
    return None


def render_langgraph_topology() -> None:
    print("[1/3] LangGraph topology")
    from agents.graph import build_graph

    graph = build_graph()
    drawable = graph.get_graph()
    mermaid = drawable.draw_mermaid()
    try:
        png = drawable.draw_mermaid_png()
    except Exception as e:
        print(f"  draw_mermaid_png failed ({e}); falling back to mermaid.ink")
        png = render_mermaid_png(mermaid)
    write_pair("langgraph_topology", mermaid, png)


APPROVAL_SEQUENCE = """\
sequenceDiagram
    autonumber
    participant U as User (browser)
    participant F as Frontend (Next.js)
    participant A as FastAPI / SSE
    participant G as LangGraph orchestrator
    participant SC as Sprint Coach
    participant QB as Quality (critique)
    participant AE as apply_edits
    participant SCH as Scheduler / Solvers

    U->>F: "Shorten this within 5,000,000 PLN crash budget."
    F->>A: POST /api/chat/stream  (message + current tasks/schedule)
    A->>G: invoke graph (thread_id = T)
    G->>SCH: compute baseline (CPM / RCPSP)
    SCH-->>G: ScheduleResult
    G->>SC: propose_edits(tasks, schedule, risks, budget)
    SC-->>G: proposals[]
    G->>QB: critique_proposals
    QB-->>G: concerns
    G--xA: interrupt(await_approval, {thread_id, proposals})
    A-->>F: SSE awaiting_approval(thread_id, proposals)
    F-->>U: render proposal cards + Gantt diff preview
    U->>F: accept p1, reject p2
    F->>A: POST /api/chat/resume(thread_id=T, decisions)
    A->>G: resume with Command(resume=decisions)
    G->>AE: apply accepted mutations, deduct cost from budget
    AE-->>G: new tasks + working memory update
    G->>SCH: re-run scheduler on mutated tasks
    SCH-->>G: post-edit ScheduleResult
    G->>QB: post-edit risk + critique
    QB-->>G: residual risks
    G-->>A: complete(reply, tasks, schedule, applied, rejected, memory)
    A-->>F: SSE complete
    F-->>U: updated Gantt + cost-time curve + budget badge
"""


ARCH_LAYERS = """\
flowchart TB
    subgraph CL["Client (browser)"]
        UI[Next.js + React 19<br/>chat / artifacts / trace columns]
    end

    subgraph API["API layer"]
        FA[FastAPI app]
        SSE{{SSE stream}}
        CHK[(LangGraph<br/>MemorySaver checkpointer)]
        FA --- SSE
        FA --- CHK
    end

    subgraph ORCH["Orchestration"]
        LG[LangGraph state machine<br/>9 nodes + interrupt]
    end

    subgraph AG["Agent layer (LLM-driven)"]
        P[Planner]
        M[Modeler]
        S[Scheduler]
        Q[Quality<br/>risk + critique]
        SC[Sprint Coach]
        E[Explainer]
    end

    subgraph TOOL["Typed tool layer"]
        TT["propose_tasks · extract_constraints · assign_people<br/>select_model · compute_cpm · solve_rcpsp · compute_pert<br/>optimize_crash · propose_edits · analyze_risks · critique_proposals · simulate_change"]
    end

    subgraph SOLV["Pure-Python solver layer"]
        CPM[cpm.py]
        RCP[rcpsp.py<br/>OR-Tools CP-SAT]
        CR[crash.py<br/>OR-Tools LP]
        PERT[pert.py<br/>+ optional Monte Carlo]
        RISK[risks.py]
        PROP[proposals.py / edits.py]
    end

    subgraph STATE["State + memory"]
        WS[Working memory<br/>constraints / decisions / preferences]
        DB[(SQLite<br/>cross-session preferences)]
        BB[Blackboard / typed artefacts]
    end

    UI <-->|"chat/stream, chat/resume"| FA
    FA --> LG
    LG --> AG
    AG --> TOOL
    TOOL --> SOLV
    LG <--> STATE
    AG <--> STATE
    STATE -.->|promotion| DB

    classDef layer fill:#f8f8f8,stroke:#888;
    class CL,API,ORCH,AG,TOOL,SOLV,STATE layer;
"""


def render_static_mermaid(stem: str, source: str) -> None:
    print(f"[{stem}]")
    png = render_mermaid_png(source)
    write_pair(stem, source, png)


DEPLOYMENT_TOPOLOGY = """\
flowchart LR
    subgraph BROWSER["User device (browser)"]
        UA[Next.js client<br/>React 19 + Tailwind v4]
        LS[(localStorage<br/>userKey · budget · UI prefs)]
        UA --- LS
    end

    subgraph NXT["Next.js dev/edge server :3000"]
        SSR[App router · SSR]
        PROXY[/Static + API proxy/]
    end

    subgraph PY["FastAPI service :8000"]
        APP[main.py · uvicorn worker]
        RT_CHAT[/routes/chat.py/]
        RT_DEMO[/routes/demo.py/]
        RT_SUG[/routes/suggestions.py/]
        RT_UPL[/routes/upload.py/]
        RT_RPT[/routes/report.py/]
        RT_MEM[/routes/memory.py/]
        APP --> RT_CHAT
        APP --> RT_DEMO
        APP --> RT_SUG
        APP --> RT_UPL
        APP --> RT_RPT
        APP --> RT_MEM
    end

    subgraph LG["LangGraph runtime (in-process)"]
        GRAPH[StateGraph · 11 nodes]
        CKPT[(MemorySaver<br/>checkpointer)]
        GRAPH --- CKPT
    end

    subgraph FS["Local filesystem"]
        DB[(SQLite<br/>.persistence/memory.sqlite3)]
        UPL[(uploaded briefs<br/>.uploads/)]
    end

    subgraph EXT["External APIs"]
        GEM[Gemini 3 Flash Preview<br/>generativelanguage.googleapis.com]
        GEM2[Gemini 3.1 Flash Lite Preview]
    end

    UA -- "HTTP / SSE" --> SSR
    SSR -- "HTTP / SSE proxy" --> APP
    RT_CHAT --> GRAPH
    GRAPH -- "tool calls" --> GEM
    RT_SUG -- "completion" --> GEM2
    GRAPH -- "promote / recall" --> DB
    RT_UPL --> UPL
    GRAPH -.->|read brief| UPL

    classDef ext fill:#fff0e8,stroke:#aa5500;
    classDef store fill:#eef6ff,stroke:#3060a0;
    class GEM,GEM2 ext;
    class DB,UPL,LS,CKPT store;
"""


MODULE_MAP = """\
flowchart TB
    subgraph FE["frontend/src/"]
        FE_APP["app/<br/>page.tsx · layout.tsx · globals.css"]
        FE_CTX["context/<br/>AppContext.tsx"]
        FE_LIB["lib/<br/>api.ts · types.ts · blackboard.ts<br/>memory.ts · userKey.ts · markdown.tsx"]
        FE_CHAT["components/chat/<br/>ChatView · ChatInput · MessageList<br/>AssistantMessage · ProvenanceGraph"]
        FE_GANTT["components/gantt/<br/>GanttArtifact · GanttDiff · GanttDefs<br/>DependencyArrows · InlineTaskTable · GanttTooltip"]
        FE_ART["components/artifacts/<br/>ArtifactColumn · ChartTabs · WhatIfResult"]
        FE_CHART["components/charts/<br/>resources/ · cost-time/ · pert/"]
        FE_TL["components/timeline/<br/>TimelinePanel · AgentStepCard · ToolCallRow"]
        FE_APPR["components/approval/<br/>ProposalCard · ProposalList"]
        FE_LAY["components/layout/<br/>TopBar · SidePanel"]
        FE_MEM["components/memory/<br/>MemoryPanel"]

        FE_APP --> FE_CTX
        FE_CTX --> FE_CHAT
        FE_CTX --> FE_ART
        FE_CTX --> FE_TL
        FE_CTX --> FE_APPR
        FE_CTX --> FE_LAY
        FE_ART --> FE_GANTT
        FE_ART --> FE_CHART
        FE_CHAT --> FE_LIB
    end

    subgraph BE["backend/"]
        BE_MAIN["main.py · config.py"]
        BE_RT["routes/<br/>chat.py · demo.py · suggestions.py<br/>upload.py · report.py · memory.py"]
        BE_AG["agents/<br/>graph.py · llm.py · tools.py · prompts.py · state.py<br/>planner · modeler · scheduler · quality<br/>sprint_coach · apply_edits · explainer<br/>summarizer · persistor"]
        BE_SCH["scheduling/<br/>cpm.py · rcpsp.py · crash.py · pert.py<br/>risks.py · proposals.py · edits.py<br/>constraints.py · resources.py · simulate.py<br/>graph.py · assign.py · dispatch.py"]
        BE_CORE["core/<br/>models.py · memory.py · persistence.py<br/>blackboard.py · toon.py · brief_cache.py"]
        BE_EVAL["evaluation/<br/>harness.py · ampl_compare.py · fixtures/"]

        BE_MAIN --> BE_RT
        BE_RT --> BE_AG
        BE_AG --> BE_SCH
        BE_AG --> BE_CORE
        BE_RT --> BE_CORE
        BE_SCH --> BE_CORE
        BE_EVAL -.-> BE_SCH
        BE_EVAL -.-> BE_AG
    end

    FE_LIB == "HTTP / SSE" ==> BE_RT

    classDef fe fill:#eef6ff,stroke:#3060a0;
    classDef be fill:#fff5e8,stroke:#aa5500;
    class FE_APP,FE_CTX,FE_LIB,FE_CHAT,FE_GANTT,FE_ART,FE_CHART,FE_TL,FE_APPR,FE_LAY,FE_MEM fe;
    class BE_MAIN,BE_RT,BE_AG,BE_SCH,BE_CORE,BE_EVAL be;
"""


DATA_MODEL = """\
classDiagram
    direction LR

    class Task {
        +str id
        +str name
        +int duration
        +List~str~ dependencies
        +Dict~str,int~ resources
        +List~str~ required_skills
        +PertEstimate duration_estimate
    }

    class ScheduledTask {
        +int early_start
        +int early_finish
        +int late_start
        +int late_finish
        +int slack
        +bool is_critical
    }

    class PertEstimate {
        +int optimistic
        +int most_likely
        +int pessimistic
    }

    class Person {
        +str id
        +str name
        +List~str~ skills
    }

    class ScheduleResult {
        +List~ScheduledTask~ tasks
        +int project_duration
        +List~str~ critical_path
        +SolverName solver
        +Dict~str,int~ resource_capacities
        +List~Person~ people
    }

    class CrashResult {
        +ScheduleResult schedule
        +Dict~str,int~ crash_dict
        +float total_cost
        +int original_duration
        +int optimized_duration
        +int reduction
    }

    class StochasticResult {
        +float expected_project_duration
        +float variance
        +float std_dev
        +Dict~int,float~ p_by_day
        +List~float~ distribution_samples
    }

    class ModelSelection {
        +ModelKind kind
        +List~str~ why
        +List alternatives_considered
    }

    class Risk {
        +Severity severity
        +RiskKind kind
        +List~str~ task_ids
        +str message
        +str mitigation
    }

    class TaskMutation {
        +MutationOp op
        +str task_id
        +Dict payload
    }

    class Proposal {
        +str id
        +ProposalKind kind
        +str summary
        +str rationale
        +List~TaskMutation~ mutations
        +ScheduleDiff diff
        +ImpactStats impact
        +int round
        +str revision_of
    }

    class ScheduleDiff {
        +ScheduleResult before
        +ScheduleResult after
        +List~str~ tasks_changed
    }

    class ImpactStats {
        +int duration_delta
        +float cost_delta
        +bool critical_path_changed
    }

    class Decision {
        +str proposal_id
        +bool accepted
    }

    class WorkingMemory {
        +List~Constraint~ constraints
        +List~Preference~ preferences
        +List~DecisionRecord~ decisions
        +List~OpenQuestion~ open_questions
        +str summary
    }

    class Artifact {
        +str step_id
        +str agent
        +str kind
        +Dict payload
        +str triggered_by
        +float ts
        +int elapsed_ms
    }

    Task <|-- ScheduledTask
    Task --> PertEstimate : optional
    ScheduleResult o-- ScheduledTask
    ScheduleResult o-- Person
    CrashResult --> ScheduleResult
    Proposal o-- TaskMutation
    Proposal --> ScheduleDiff
    Proposal --> ImpactStats
    ScheduleDiff --> ScheduleResult : before/after
"""


def main() -> None:
    render_langgraph_topology()
    print("[2/6] HITL approval sequence")
    render_static_mermaid("approval_sequence", APPROVAL_SEQUENCE)
    print("[3/6] Architecture layers")
    render_static_mermaid("architecture_layers", ARCH_LAYERS)
    print("[4/6] Deployment topology")
    render_static_mermaid("deployment_topology", DEPLOYMENT_TOPOLOGY)
    print("[5/6] Module map")
    render_static_mermaid("module_map", MODULE_MAP)
    print("[6/6] Data model")
    render_static_mermaid("data_model", DATA_MODEL)
    print("done.")


if __name__ == "__main__":
    main()
