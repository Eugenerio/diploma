"""Run all experiments sequentially.

Usage:
  python experiments/run_all.py          # run all
  python experiments/run_all.py 1        # run only exp1
  python experiments/run_all.py 1 2      # run exp1 and exp2
"""

import sys
import time


def run_exp1():
    print("=" * 60)
    print("EXPERIMENT 1: PSPLIB Solver Accuracy")
    print("=" * 60)
    from experiments.exp1_psplib_solver import main
    main()


def run_exp2():
    print("=" * 60)
    print("EXPERIMENT 2: JSP Scalability")
    print("=" * 60)
    from experiments.exp2_jsp_scalability import main
    main()


def run_exp3():
    print("=" * 60)
    print("EXPERIMENT 3: NLP Task Extraction")
    print("=" * 60)
    from experiments.exp3_nlp_extraction import main
    main()


def run_exp4():
    print("=" * 60)
    print("EXPERIMENT 4: Multi-Agent Collaboration")
    print("=" * 60)
    from experiments.exp4_multiagent import main
    main()


EXPERIMENTS = {
    "1": ("PSPLIB Solver", run_exp1),
    "2": ("JSP Scalability", run_exp2),
    "3": ("NLP Extraction", run_exp3),
    "4": ("Multi-Agent", run_exp4),
}

if __name__ == "__main__":
    selected = sys.argv[1:] or list(EXPERIMENTS.keys())
    start = time.time()

    for key in selected:
        if key in EXPERIMENTS:
            name, runner = EXPERIMENTS[key]
            print(f"\n{'#' * 60}")
            print(f"# Starting: {name}")
            print(f"{'#' * 60}\n")
            try:
                runner()
            except Exception as e:
                print(f"\nEXPERIMENT FAILED: {e}")
            print()

    elapsed = time.time() - start
    print(f"\nAll done in {elapsed:.1f}s. Results in experiments/results/")
