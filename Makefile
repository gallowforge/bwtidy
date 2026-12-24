# make verify runs everything CI runs.

PYTHON ?= python3
RUFF ?= $(shell command -v ruff 2>/dev/null || echo "uvx ruff@0.17.8")

.PHONY: verify compile lint test mutation leaks hero

verify: compile lint test

compile:
	$(PYTHON) -m compileall -q bwtidy tests docs
	$(PYTHON) -m py_compile *.py tests/bin/bw

lint:
	$(RUFF) check .

test:
	$(PYTHON) -m unittest discover -s tests

# Mutation testing: changes the code one step at a time and checks that a test
# notices. Not part of verify or of CI on a push; docs/mutation-testing.md has
# the score and what the bar means. mutmut lives in its own environment, so
# bwtidy itself still needs nothing installed.
MUTATION_ENV ?= .venv-mutation
MUTATION_MIN ?= 97
MUTFLAGS ?=

mutation: $(MUTATION_ENV)/ready
	BWTIDY_TESTS_IN_PROCESS=1 $(MUTATION_ENV)/bin/mutmut run $(MUTFLAGS)
	$(MUTATION_ENV)/bin/python tests/mutation_report.py --min-score $(MUTATION_MIN)

$(MUTATION_ENV)/ready:
	$(PYTHON) -m venv $(MUTATION_ENV)
	$(MUTATION_ENV)/bin/python -m pip install --quiet mutmut==3.10.0 pytest==9.2.0
	touch $@

# Scans every commit for secrets. Needs gitleaks.
leaks:
	gitleaks git --no-banner --redact .

# Redraws the README hero from a real run on the sample vault. Needs Pillow.
hero:
	$(PYTHON) docs/readme/src/hero.py
