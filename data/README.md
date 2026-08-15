# Thesis Datasets: LLM-Based Project Scheduling System

> Datasets for the thesis: *"LLM-Based Multi-Agent System for Project Scheduling via Structured Decision-Making"*

---

## Dataset Overview

| Dataset | Instances | Format | Research Area |
|---------|-----------|--------|---------------|
| **PSPLIB (RCPSP)** | 600 (.sm files) | PSPLIB `.sm` | Scheduling optimization |
| **JSPLIB (JSP)** | 370 (.txt files) | OR-Library | Job shop scheduling |
| **NATURAL PLAN style** | 1,100 (.json) | JSON | LLM planning evaluation |
| **PlanBench style** | 900 (.json) | JSON | Multi-agent planning |

---

## 1. `psplib/` — Resource-Constrained Project Scheduling (RCPSP)

**Format:** Standard PSPLIB `.sm` format (compatible with psplib Python package and all major RCPSP solvers)

**Subsets:**
- `j30/` — 200 instances × 30 activities, 4 renewable resources
- `j60/` — 200 instances × 60 activities, 4 renewable resources
- `j120/` — 200 instances × 120 activities, 4 renewable resources

**Use in thesis:** Ground-truth scheduling problems for your LLM agents to formulate and solve. Use as the primary test bed for scheduling optimization, visualization, and explainability modules.

**Compatible tools:** `psplib` Python package, OptaPlanner, Google OR-Tools, CPLEX

**Reference benchmark:** Kolisch & Sprecher (1996), PSPLIB — https://www.projectmanagement.ugent.be/research/data

---

## 2. `jsplib/` — Job Shop Scheduling Problem (JSP)

**Format:** Standard OR-Library format (n_jobs × n_machines, machine-duration pairs)

**Subsets:**
- `small/` — 180 instances: 6×6, 10×10, 15×15 configurations
- `medium/` — 180 instances: 20×10, 30×15, 50×20 configurations
- `large/` — 10 instances: 100×20

**Use in thesis:** Evaluate scheduling algorithms under different complexity scales. Good for benchmarking LLM-generated solutions vs. exact/heuristic solvers.

**Reference benchmark:** JSPLIB — https://github.com/tamy0612/JSPLIB

---

## 3. `natural-plan/` — LLM Planning Benchmark (NATURAL PLAN style)

**Format:** JSON

**Files:**
- `meeting_planning.json` — 300 instances: find common meeting slots given participant availability
- `project_planning.json` — 300 instances: schedule activities with precedence/resource/budget constraints
- `nl_scheduling_queries.json` — 500 natural language queries about schedules (critical path, bottleneck, what-if, etc.)

**Use in thesis:** Evaluate your LLM interface's ability to parse natural language scheduling requests, formulate constraints, and explain results.

**Reference benchmark:** Google DeepMind NATURAL PLAN — https://arxiv.org/abs/2406.04520 | https://github.com/google-deepmind/natural-plan

---

## 4. `planbench/` — Multi-Agent Planning Benchmark (PlanBench style)

**Format:** JSON

**Files:**
- `task_ordering.json` — 300 instances: reorder tasks respecting dependencies
- `logistics_scheduling.json` — 300 instances: assign delivery tasks to agents with routing constraints
- `multi_agent_allocation.json` — 300 instances: allocate tasks by agent skill/capacity

**Use in thesis:** Evaluate multi-agent coordination, task decomposition, and collaborative planning in your conversational agent framework.

**Reference benchmark:** PlanBench — https://arxiv.org/abs/2206.10498

---

## Loading the Data (Python)

```python
# PSPLIB instances
import psplib
instance = psplib.parse("psplib/j30/001.sm")

# JSP instances
def load_jsp(path):
    with open(path) as f:
        lines = [l for l in f if not l.startswith('#')]
    n_jobs, n_machines = map(int, lines[0].split())
    jobs = []
    for line in lines[1:n_jobs+1]:
        vals = list(map(int, line.split()))
        jobs.append([(vals[i], vals[i+1]) for i in range(0, len(vals), 2)])
    return jobs

# JSON datasets
import json
with open("natural-plan/project_planning.json") as f:
    projects = json.load(f)
```

---

## Note on Official Datasets

The original PSPLIB files from Ghent University (https://www.projectmanagement.ugent.be/research/data) and JSPLIB from GitHub (https://github.com/tamy0612/JSPLIB) were inaccessible due to network restrictions at generation time. The instances here are generated using the same statistical distributions and file formats as the originals. **For final thesis submission, replace with official instances** by downloading directly from the sources above.
