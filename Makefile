# Convenience targets. Each one is a plain command you can also run by hand —
# see README.md. PY lets you point at a different interpreter:
#     make test PY=python3
PY ?= ./.venv/bin/python

.PHONY: help backend frontend test test-frontend openapi traces eval demo check

help:
	@echo "make backend        run the API on :8000"
	@echo "make frontend       run the UI on :3000"
	@echo "make test           backend test suite"
	@echo "make test-frontend  frontend component tests"
	@echo "make openapi        dump docs/api/openapi.json + endpoints.tex"
	@echo "make traces         export the session traces for all three fixtures"
	@echo "make eval           re-run the offline evaluation harness"
	@echo "make check          tests + generated files up to date"

backend:
	cd backend && $(PY) main.py

frontend:
	cd frontend && npm run dev

test:
	cd backend && $(PY) -m pytest tests -q

test-frontend:
	cd frontend && npm test

openapi:
	cd backend && $(PY) scripts/export_openapi.py

traces:
	cd backend && $(PY) -m evaluation.trace_export --all \
		--out ../docs/traces/ --state-snapshots

eval:
	cd backend && $(PY) scripts/run_eval.py --out results/eval.json

check: test
	cd backend && $(PY) scripts/export_openapi.py --check
