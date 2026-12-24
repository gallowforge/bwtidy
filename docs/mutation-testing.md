# Mutation testing

Mutation testing changes the code one small step at a time (a `<` becomes `<=`, a `+` becomes a `-`, a string becomes another string) and runs the tests against each changed copy, which is called a mutant. A mutant that makes a test fail is caught; one that passes every test shows something the tests do not check.

This page says what is mutated, how to run it, what the score is, and why each mutant that is still alive was left alone.

## What is run

```sh
make mutation
```

The tool is [mutmut](https://github.com/boxed/mutmut) 3.10.0 with pytest 9.2.0, both pinned in the [`Makefile`](../Makefile) and installed into `.venv-mutation/`, so bwtidy itself still needs nothing installed. The settings are in `[tool.mutmut]` in [`pyproject.toml`](../pyproject.toml). `make mutation` runs it and then [`tests/mutation_report.py`](../tests/mutation_report.py), which prints the table below and writes `mutants/report.txt`, which the sandbox leaves in `.mutation/tree/`, with the change behind every mutant that was not caught. `make mutation MUTFLAGS=--max-children=3` limits it to three at a time. A run that was stopped carries on where it was.

**What keeps a mutant in bounds.** A mutant is code that nobody has read, running with your rights: a step that deletes a folder of its own can become one that deletes `/tmp`. [`scripts/mutation-sandbox.sh`](../scripts/mutation-sandbox.sh) runs mutmut in a bubblewrap sandbox. The file system is read-only there, except for `.mutation/tree/`, a copy of the clone that stands in the clone's place. `/tmp`, `/var/tmp`, `/run` and every home folder are private and start empty. There is no network, no process but its own, and none of your environment variables but `PATH` and `TERM`. Without such a sandbox, on macOS included, `make mutation` refuses to start. On GitHub it runs directly, because the machine is thrown away afterwards. [`scripts/mutation-sandbox-test.sh`](../scripts/mutation-sandbox-test.sh) plants a step that deletes `/tmp`, the home folder, the folder above the clone and the clone, and checks that all four survive.

**What is mutated.** The 19 modules that decide something, talk to `bw` or the model, or write a file: every module of `bwtidy/` except the three below.

**What is not.** `cli.py` declares the commands and their options, `__main__.py` starts it, and `demo.py` copies the sample vault and starts the stand-ins. mutmut changes code inside functions only, so the tables at the top of a module, such as the list of two-part suffixes, are not mutated either, and neither is the fixed text inside an f-string.

**Which tests run.** All of them, in the in-process mode that `BWTIDY_TESTS_IN_PROCESS=1` turns on: the command line and the stand-in `bw` run inside the test process, so mutmut can see which functions a test reaches and run only those tests against a mutant. The few tests that must start a real process, such as those for the 1.0 command names, run too, but mutmut cannot see what they reach. CI runs the same tests with a real process for every command. Nothing needs a vault, `bw`, root or a network. A mutant that runs far longer than its tests normally take is stopped and counts as caught, which is what an endless loop deserves.

## The result

The score is mutants caught over mutants generated. A mutant that no test reaches counts against the score like one that survived.

| | Generated | Killed | Timed out | Survived | No test reaches it | Score |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| First run, 130 tests | 4,949 | 3,516 | 3 | 1,417 | 13 | 71.1% |
| Now, 312 tests | 5,373 | 5,301 | 6 | 66 | 0 | 98.8% |

By module, now:

| Module | Generated | Killed | Timed out | Survived | Score |
| --- | ---: | ---: | ---: | ---: | ---: |
| `audit.py` | 265 | 264 | 0 | 1 | 99.6% |
| `clean.py` | 53 | 53 | 0 | 0 | 100.0% |
| `config.py` | 48 | 46 | 0 | 2 | 95.8% |
| `confirm.py` | 55 | 55 | 0 | 0 | 100.0% |
| `dead.py` | 336 | 326 | 0 | 10 | 97.0% |
| `dupes.py` | 212 | 209 | 0 | 3 | 98.6% |
| `export.py` | 256 | 251 | 0 | 5 | 98.0% |
| `final.py` | 526 | 526 | 0 | 0 | 100.0% |
| `fix.py` | 345 | 342 | 2 | 1 | 99.7% |
| `folders.py` | 675 | 670 | 0 | 5 | 99.3% |
| `merge.py` | 559 | 556 | 0 | 3 | 99.5% |
| `model.py` | 167 | 162 | 0 | 5 | 97.0% |
| `polish.py` | 417 | 411 | 0 | 6 | 98.6% |
| `rename.py` | 612 | 607 | 1 | 4 | 99.3% |
| `restore.py` | 129 | 129 | 0 | 0 | 100.0% |
| `store.py` | 330 | 318 | 2 | 10 | 97.0% |
| `text.py` | 79 | 72 | 1 | 6 | 92.4% |
| `urls.py` | 121 | 116 | 0 | 5 | 95.9% |
| `vault.py` | 188 | 188 | 0 | 0 | 100.0% |

The first run was made on the 130 tests as they stood and the code of version 1.1.0, with one change that alters no assertion: the test harness got its in-process mode. It was made on macOS; the one now is the run on GitHub, on Linux.

**What the first run found.** Reading URLs, the audit and the module that runs `bw` were held best, with 92%, 90% and 85%. `polish`, `restore`, `clean` and the requests to the model were held worst, with about half. Most reports were matched by a phrase or a count, no test read a plan field by field, the refusals were matched by a word, and the rules that decide what is weak, dead or a duplicate were tested on one side of their boundary. The 182 tests added since compare whole results: every rule with an invented item on each side of its boundary ([`tests/test_decisions.py`](../tests/test_decisions.py), [`tests/test_details.py`](../tests/test_details.py)), every plan ([`tests/test_plans.py`](../tests/test_plans.py)), every file ([`tests/test_files.py`](../tests/test_files.py)), and everything the commands print ([`tests/test_transcript.py`](../tests/test_transcript.py)).

**Faults it led to.** Reading the survivors and writing the tests for them showed these. All are fixed, and the [changelog](../CHANGELOG.md) has the details.

- Part of the session key could be printed when `bw` quoted it in a long error.
- `merge` could trash an entry that also had a live website, or one that matched only in the query of a saved URL.
- `final` lost the TOTP seed and the addresses of a login it turned into a note.
- `restore`, run again after an interruption, created items twice.
- `rename plan` never ended when two entries of one site shared a name of 40 characters.
- `dead --dns` ignored `dns_false_positives`, two addresses under `ui.nabu.casa` were grouped differently from run to run, and `polish` claimed a check it had not made, or made it against the plan of a later merge.

## The 66 that are left

Each one was read. None changes what bwtidy does for a vault; they fall into six groups.

| Group | Mutants | Why the tests cannot tell them apart |
| --- | ---: | --- |
| The same thing in other words | 22 | `"UTF-8"` for `"utf-8"`, `ensure_ascii=None` for `False`, a header name in another letter case, a pattern in capitals that is matched in any case, two user names compared in capitals instead of small letters, two suffixes that sort the same by length and by alphabet |
| A stand-in for a missing value | 19 | `(login.get("username") or "")` becomes `or "XXXX"`, and the value is dropped or compared a line later either way, unless a real note, host or folder is called `XXXX`. The message for a file that was just seen to exist, the default for a key every plan has |
| A rule another line also holds | 7 | The set that keeps a group from being listed twice, where the names are already different; a check that a host ends with its own domain; `port 8443` as a detail of the entry, which the pattern for ports also finds; the last `@` of an address instead of the first |
| The second lock on a file | 6 | `O_NOFOLLOW` when a file is written. The file is always opened with `O_EXCL`, which refuses a link by itself. The tests check that a link is never written through, and it is not |
| Dates Python now reads itself | 6 | `parse_date` turns `Z` into `+00:00` and evens out the fraction of a second. Python 3.11 and later read both as they are |
| A boundary no input lands on | 6 | Exactly 3 years, when the age is whole days over 365.25; 401 characters of a file for 400 when looking for a `.csv` header; 21 lookups at a time for 20 |

The six that timed out are endless loops in the searches for a free name and for the end of a word, which is the right way for them to be caught.

## The weekly run

[`.github/workflows/mutation.yml`](../.github/workflows/mutation.yml) runs `make mutation` every Monday and when it is started by hand, and keeps `mutants/report.txt` as an artifact. It is not part of CI on a push. It fails when the score is under 97%, the bar set as `MUTATION_MIN` in the [`Makefile`](../Makefile): a little under today's score, so a change that adds code without tests for it shows up within a week.

A new survivor is either a missing test or a new line for the table above. Write the test, or add the line that says why not.
