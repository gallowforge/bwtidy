# make verify runs everything CI runs.

PYTHON ?= python3
RUFF ?= $(shell command -v ruff 2>/dev/null || echo "uvx ruff@0.17.8")

.PHONY: verify compile lint test sandbox mutation leaks hero

verify: compile lint test sandbox

compile:
	$(PYTHON) -m compileall -q bwtidy tests docs
	$(PYTHON) -m py_compile *.py tests/bin/bw

lint:
	$(RUFF) check .

test:
	$(PYTHON) -m unittest discover -s tests

# Shows that a changed step cannot get out of the sandbox `make mutation` runs in. Status 77: no sandbox can be made
# on this machine, so there is nothing to test, and `make mutation` refuses to start.
sandbox:
	@scripts/mutation-sandbox-test.sh || test $$? -eq 77

# Mutation testing: changes the code one step at a time and checks that a test
# notices. Not part of verify or of CI on a push; docs/mutation-testing.md has
# the score and what the bar means. mutmut lives in its own environment, so
# bwtidy itself still needs nothing installed. A changed step can delete files, so
# mutmut only ever runs through scripts/mutation-sandbox.sh.
MUTATION_ENV ?= .venv-mutation
MUTATION_MIN ?= 97
MUTFLAGS ?=
MUTATION_SANDBOX = scripts/mutation-sandbox.sh --read $(MUTATION_ENV) \
	--read "$$($(MUTATION_ENV)/bin/python -c 'import sys; print(sys.base_prefix)')"

mutation: $(MUTATION_ENV)/ready
	$(MUTATION_SANDBOX) env BWTIDY_TESTS_IN_PROCESS=1 $(MUTATION_ENV)/bin/mutmut run $(MUTFLAGS)
	$(MUTATION_SANDBOX) $(MUTATION_ENV)/bin/python tests/mutation_report.py --min-score $(MUTATION_MIN)

$(MUTATION_ENV)/ready:
	@scripts/mutation-sandbox.sh true  # refuses here, before anything is installed
	"$$($(PYTHON) -c 'import os, sys; print(os.path.realpath(sys.executable))')" -m venv $(MUTATION_ENV)
	$(MUTATION_ENV)/bin/python -m pip install --quiet mutmut==3.10.0 pytest==9.2.0
	touch $@

# Scans every commit for secrets. Needs gitleaks.
leaks:
	gitleaks git --no-banner --redact .

# Redraws the README hero from a real run on the sample vault. Needs Pillow.
hero:
	$(PYTHON) docs/readme/src/hero.py
