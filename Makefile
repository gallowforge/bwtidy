# make verify runs everything CI runs.

PYTHON ?= python3
RUFF ?= $(shell command -v ruff 2>/dev/null || echo "uvx ruff@0.17.8")

.PHONY: verify compile lint test leaks hero

verify: compile lint test

compile:
	$(PYTHON) -m compileall -q bwtidy tests docs
	$(PYTHON) -m py_compile *.py tests/bin/bw

lint:
	$(RUFF) check .

test:
	$(PYTHON) -m unittest discover -s tests

# Scans every commit for secrets. Needs gitleaks.
leaks:
	gitleaks git --no-banner --redact .

# Redraws the README hero from a real run on the sample vault. Needs Pillow.
hero:
	$(PYTHON) docs/readme/src/hero.py
