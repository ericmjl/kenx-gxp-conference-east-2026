.PHONY: extract run judge cost all

PY ?= python3

all: extract run judge cost

extract: ## transcripts -> claims -> ledger (policy-gated), ~1h on GLM-5.4
	$(PY) -u extract.py | tee results/extract.log

run: ## four arms x four questions, metered
	$(PY) -u run_arms.py | tee results/run.log

judge: ## blind grading -> results/SCOREBOARD.md
	$(PY) judge.py

cost: ## token accounting -> results/COST.md
	$(PY) cost.py

clean-ledger:
	rm -f kg/kg.db && sqlite3 kg/kg.db < kg/schema.sql
