# Contributing

bwtidy audits and tidies a Bitwarden or Vaultwarden vault on the user's own machine, through the official `bw` client or from a JSON export.

## What is welcome, and what is not

Welcome:

- **A secret that gets out**: a password, TOTP seed, note or session key that reaches a terminal, a command line, a plan, the model or the network. Report that one privately, as [SECURITY.md](SECURITY.md) says, before you send a fix.
- **A wrong finding**: two entries that are not the same account and are grouped, a site whose domain is read wrongly, a name that `rename` or `fix` spoils. The most useful form is a test with an invented item.
- **An export bwtidy does not read well**, as an invented fixture in the same layout. Never send a real one.
- **A clearer refusal.** When bwtidy stops, it should say what to do next.
- **A statement in the README that is not true.**

Not taken:

- **A dependency.** bwtidy is Python's standard library alone, so there is no package to install or trust, and that stays.
- **A change to the vault without the four steps**: printed first, confirmed, saved to a backup, and refused if the item has changed since the plan.
- **Anything that sends vault data off the machine**, such as a breach lookup for passwords or a hosted model.
- **A change to items that belong to an organisation.** They are other people's too.
- **Windows.** The private-file guarantees rely on POSIX permissions.

## What you need

- Python 3.11 or later as `python3`. CI runs 3.11 and 3.15; I run the suite on 3.14.
- GNU `make` (4.4 here) and `git`.
- [ruff](https://docs.astral.sh/ruff/) 0.17.8, or [uv](https://docs.astral.sh/uv/) (0.12 here), which fetches that version when `ruff` is not installed.

You need no vault and no `bw`. The tests bring their own client, their own model server and an invented vault, and so does `--demo`. Never point a change you are testing at a vault you use.

## Your first change

```sh
git clone https://github.com/gallowforge/bwtidy
cd bwtidy
make verify
```

There is nothing to build or install. `make verify` byte-compiles every file, runs the linter and runs every test, which is everything CI runs. It needs no root and no network, apart from the first fetch of ruff.

Run the tool on the invented vault:

```sh
python3 bwtidy.py --demo audit
python3 bwtidy.py --demo merge plan
```

The demo keeps its vault in `./demo-vault.json` and its plan in `./merge_plan.json`. `python3 bwtidy.py clean` lists both and deletes them after you type `yes`.

A change to what bwtidy decides starts as a test. Most rules are functions without input or output, so an invented item is enough. Add a case to `tests/test_units.py`, see it fail, change the function, and run that suite again:

```sh
python3 -m unittest discover -s tests -p test_units.py
```

A change to the wording also changes the expected output in `tests/expected/`. Write the files again and read the diff before you commit it:

```sh
python3 tests/test_transcript.py --write
git diff tests/expected
```

## Where things are

| Path | What it is |
| --- | --- |
| `bwtidy/cli.py` | The command line, and what an error is allowed to print. |
| `bwtidy/audit.py`, `dupes.py`, `dead.py` | The three reports. They change nothing. |
| `bwtidy/folders.py`, `rename.py`, `fix.py`, `merge.py`, `polish.py`, `final.py` | The passes that plan, apply and check a change. |
| `bwtidy/restore.py`, `clean.py`, `confirm.py` | The undo, the clean-up, and the question before every change. |
| `bwtidy/vault.py` | The only module that runs `bw`. |
| `bwtidy/store.py` | The only module that writes files: plans, backups, and the check that an item has not changed. |
| `bwtidy/model.py` | The only module that talks to the local model. |
| `bwtidy/urls.py`, `text.py`, `export.py`, `config.py` | Reading URLs, dates, exports and `bwtidy.json`. |
| `bwaudit.py` and the other files in the root | The command names of version 1.0. |
| `examples/` | The sample vault and an example configuration. |
| `tests/` | The suites below, the stand-in `bw` in `bin/`, and the stand-in model. |
| `docs/readme/` | The README images and the script that draws them. |
| `docs/mutation-testing.md` | What mutation testing found, and what is left. |

## The tests

`make test` runs every suite. One at a time:

```sh
python3 -m unittest discover -s tests -p test_safety.py
```

| Suite | What it covers |
| --- | --- |
| `test_units.py`, `test_decisions.py`, `test_details.py` | The functions that decide something, called directly with invented items: URLs, dates, what is weak, stale, dead or a duplicate, which entry survives a merge, and names. `test_details.py` also holds boundaries and the wording of refusals. |
| `test_reports.py` | `audit`, `dupes` and `dead` on the sample vault, and the config file. |
| `test_changes.py` | Plan, dry run, apply and undo for every command that writes. |
| `test_plans.py` | Every field of the plan files, and what the model is asked. |
| `test_files.py` | Plans, backups and `clean` on disk, and the question before a change. |
| `test_client.py` | How `bw` is called, and what is shown when it fails. |
| `test_safety.py` | Where secrets can end up, who can read what is written, and when bwtidy refuses. |
| `test_exports.py` | Reading `.json` exports, and the message for every other kind. |
| `test_cli.py` | The entry point, the 1.0 command names, and `--demo`. |
| `test_transcript.py` | One pass through every command, compared word for word with `tests/expected/`. |

Most suites start the real command line in a subprocess, in a throwaway folder, with the stand-in `bw` first on `PATH` and a model server on a free loopback port. The stand-in fails the run if a session key or item data ever reaches its arguments. No test needs root, a container or a network.

With `BWTIDY_TESTS_IN_PROCESS=1` the same suites call the command line inside the test process instead. It is several times faster and good for a quick check while you work. Run `make test` without it before you send a change.

### Mutation testing

```sh
make mutation
```

changes bwtidy one small step at a time and counts the changes the tests catch. It is not part of `make verify`. The tool goes into `.venv-mutation/`, so this step needs a network the first time, and nothing is added to your Python. `make mutation MUTFLAGS=--max-children=3` limits it to three processes. [docs/mutation-testing.md](docs/mutation-testing.md) has the score and the reason for every change that is not caught. Run it after a change to a rule: a new survivor in `.mutation/tree/mutants/report.txt` is a line no test depends on.

**A changed step can delete files.** The run executes code that nobody has read, with your rights. So it happens in a sandbox, [scripts/mutation-sandbox.sh](scripts/mutation-sandbox.sh): the file system is read-only, `/tmp` and every home folder are private and empty, there is no network, and the one folder it can change is a copy of the clone in `.mutation/tree/`. That needs Linux with bubblewrap installed. Where there is no sandbox, macOS included, `make mutation` refuses to start; run the `mutation` workflow in your fork instead. Do not run mutmut without the sandbox.

## What CI runs

[ci.yml](.github/workflows/ci.yml) runs on every push and pull request: `make compile` and `make test` on Ubuntu with Python 3.11 and 3.15 and on macOS with Python 3.15, and `make lint` and `make sandbox` once. [mutation.yml](.github/workflows/mutation.yml) runs `make mutation` once a week and on request, and fails if the score falls under the floor in the `Makefile`.

## Before a change is merged

- **A test that fails without it.** For a rule that is a case with an invented item; for anything that writes, also the dry run and the undo.
- **`make verify` passes.**
- **The docs say what the code does**: the README where behaviour a user sees changes, including its table of suites and the number of tests.
- **A line in [CHANGELOG.md](CHANGELOG.md)** under `## [Unreleased]`, in the Keep a Changelog groups the file uses. Leave the version alone.
- **Only invented data**, in tests, fixtures and examples. `make leaks` scans the history for secrets if you have gitleaks.

## Bugs and security

Open an issue for a bug, with the command, what bwtidy printed and what you expected. Replace every name, address and URL from your vault with an invented one first. `BWTIDY_DEBUG=1` prints a traceback that can quote vault data, so read it before you paste it.

If a secret can end up somewhere it should not, follow [SECURITY.md](SECURITY.md) instead of opening a public issue.

## Licence

[MIT](LICENSE). Contributions are accepted under the same licence.
