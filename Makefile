# Common tasks. Run `make help` for the list.
VERAPDF ?= $(shell [ -x eval/.cache/verapdf/verapdf ] && echo eval/.cache/verapdf/verapdf || echo verapdf)

.PHONY: help install dev test lint eval eval-small verapdf fix

help:
	@grep -E '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | awk -F':.*?## ' '{printf "  %-12s %s\n", $$1, $$2}'

install: ## install web and engine dependencies
	pnpm install
	cd engine && uv sync

dev: ## run the website (http://localhost:3000) and the engine API (http://localhost:8000)
	(cd engine && uv run uvicorn a11y_engine.api:create_app --factory --reload --port 8000) & \
	pnpm --filter web dev

test: ## unit tests for engine and checker, then browser tests
	cd engine && uv run pytest -q
	pnpm --filter web test
	pnpm --filter web build && pnpm --filter web test:e2e

lint: ## linters and type checks
	cd engine && uv run ruff check src tests && uv run ruff format --check src tests && uv run mypy
	pnpm --filter web lint && pnpm --filter web typecheck

verapdf: ## download the veraPDF CLI into eval/.cache
	eval/scripts/fetch_verapdf.sh

eval: ## full evaluation on the benchmark (needs eval/scripts/fetch_benchmark.sh and make verapdf)
	engine/.venv/bin/python eval/scripts/verapdf_baseline.py --verapdf "$(VERAPDF)"
	pnpm --filter web eval:checker
	python3 eval/scripts/agreement.py
	engine/.venv/bin/python eval/scripts/settings_fix_eval.py --verapdf "$(VERAPDF)"
	engine/.venv/bin/python eval/scripts/structure_eval.py --verapdf "$(VERAPDF)"
	engine/.venv/bin/python eval/scripts/retag_eval.py --verapdf "$(VERAPDF)"
	python3 eval/scripts/font_eval.py
	engine/.venv/bin/python eval/scripts/forms_set.py fetch
	engine/.venv/bin/python eval/scripts/forms_eval.py --verapdf "$(VERAPDF)"
	engine/.venv/bin/python eval/scripts/heading_eval.py fetch
	engine/.venv/bin/python eval/scripts/heading_eval.py run --verapdf "$(VERAPDF)"
	engine/.venv/bin/python eval/scripts/word_eval.py labeled
	engine/.venv/bin/python eval/scripts/word_eval.py fetch
	engine/.venv/bin/python eval/scripts/word_eval.py run --verapdf "$(VERAPDF)"

fix: ## tag or repair one PDF or Word file: make fix PDF=my.pdf (writes my-fixed.pdf and my-plan.json; for a .docx also my-fixed.docx)
	cd engine && A11Y_VERAPDF_CMD="$(if $(wildcard $(VERAPDF)),$(abspath $(VERAPDF)),$(VERAPDF))" uv run a11y-engine run "$(abspath $(PDF))" \
		--out "$(abspath $(basename $(PDF)))-fixed.pdf" --plan-out "$(abspath $(basename $(PDF)))-plan.json"

eval-small: ## CI subset: the six prototype samples
	engine/.venv/bin/python eval/scripts/verapdf_baseline.py --small --verapdf "$(VERAPDF)" --out eval/results/baseline-small.json
	pnpm --filter web eval:checker --small
	python3 eval/scripts/agreement.py --small
	engine/.venv/bin/python eval/scripts/settings_fix_eval.py --small --verapdf "$(VERAPDF)"
	engine/.venv/bin/python eval/scripts/structure_eval.py --small --verapdf "$(VERAPDF)"
	engine/.venv/bin/python eval/scripts/retag_eval.py --small --verapdf "$(VERAPDF)"
	python3 eval/scripts/font_eval.py --small
	engine/.venv/bin/python eval/scripts/heading_eval.py fetch
	engine/.venv/bin/python eval/scripts/heading_eval.py run --verapdf "$(VERAPDF)"
	engine/.venv/bin/python eval/scripts/word_eval.py labeled
	python3 eval/scripts/check_thresholds.py --small
