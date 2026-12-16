PYTHON ?= python3
VENV ?= .venv
VENV_PY := $(VENV)/bin/python
LASTGANG := $(VENV)/bin/lastgang

ZONES ?= DE-LU,AT
YEARS ?= 2019,2020,2021,2022,2023,2024,2025,2026

.PHONY: install fetch analyze backtest report readme-numbers test clean

$(LASTGANG): pyproject.toml
	$(PYTHON) -m venv $(VENV)
	$(VENV_PY) -m pip install --upgrade pip -q
	$(VENV_PY) -m pip install -e ".[dev]" -q

install: $(LASTGANG)

fetch: $(LASTGANG)
	$(LASTGANG) fetch --zones $(ZONES) --years $(YEARS) --include-generation --include-balancing

analyze: $(LASTGANG)
	$(LASTGANG) analyze --zone DE-LU --years $(YEARS)

backtest: $(LASTGANG)
	$(LASTGANG) backtest --zone DE-LU --years $(YEARS)

report: $(LASTGANG)
	$(LASTGANG) report --zones $(ZONES) --years $(YEARS) --out-dir out

readme-numbers: $(LASTGANG)
	$(LASTGANG) readme-numbers --zones $(ZONES) --years $(YEARS)

test: $(LASTGANG)
	$(VENV)/bin/pytest

clean:
	rm -rf out data/*.csv data/*.provenance.json
