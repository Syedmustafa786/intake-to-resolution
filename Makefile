PYTHON ?= python3

.PHONY: install test demo eval serve

install:  ## Install dependencies
	$(PYTHON) -m pip install -r requirements-dev.txt

test:  ## Unit tests (offline)
	$(PYTHON) -m pytest

demo:  ## Scripted walkthrough with the offline mock extractor
	$(PYTHON) -m intake_workflow.demo

eval:  ## Routing + safety evaluation; exit 1 on any missed escalation or unexpected failure
	$(PYTHON) eval.py

serve:  ## API on http://localhost:8000 (set REVIEWER_TOKEN to enable review endpoints)
	$(PYTHON) -m uvicorn intake_workflow.api:app --port 8000
