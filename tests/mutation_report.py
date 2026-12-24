"""Counts the last mutation run and fails when the score is under a bar.

Not part of the test run:  make mutation   (docs/mutation-testing.md)

mutmut leaves one result for every mutant in mutants/. This file reads them through mutmut's own
commands, prints the counts for each module, and writes the same table to mutants/report.txt with
the change behind every mutant the tests did not catch.

The score is caught / generated. Caught means a test failed or the mutant ran into its time limit.
A mutant no test reaches counts against the score like one that survived."""

import argparse
import subprocess
import sys
from collections import Counter
from pathlib import Path

CAUGHT = ("killed", "timeout")
REPORT = Path("mutants/report.txt")


def mutmut(*args: str) -> str:
    done = subprocess.run([sys.executable, "-m", "mutmut", *args], capture_output=True, text=True)
    if done.returncode != 0:
        sys.exit(f"mutmut {' '.join(args)} failed:\n{done.stdout}{done.stderr}")
    return done.stdout


def results() -> dict[str, str]:
    """Every mutant of the last run and how it ended."""
    found = {}
    for line in mutmut("results", "--all", "true").splitlines():
        name, colon, status = line.strip().rpartition(": ")
        if colon and ".x" in name:
            found[name] = status
    return found


def module_of(mutant: str) -> str:
    """bwtidy.audit.x_strength__mutmut_3 belongs to bwtidy.audit."""
    return mutant.rsplit(".", 1)[0]


def score(counts: Counter) -> float:
    total = sum(counts.values())
    return 100 * sum(counts[status] for status in CAUGHT) / total if total else 0.0


def table(found: dict[str, str]) -> str:
    by_module: dict[str, Counter] = {}
    for mutant, status in found.items():
        by_module.setdefault(module_of(mutant), Counter())[status] += 1
    other = sorted({s for s in found.values() if s not in (*CAUGHT, "survived", "no tests")})
    columns = ["generated", "killed", "timeout", "survived", "no tests", *other, "score"]

    def row(label: str, counts: Counter) -> list[str]:
        cells = [
            str(sum(counts.values())) if c == "generated" else str(counts[c]) for c in columns[:-1]
        ]
        return [label, *cells, f"{score(counts):.1f}%"]

    rows = [["module", *columns]]
    rows += [row(module, counts) for module, counts in sorted(by_module.items())]
    rows.append(row("all", Counter(found.values())))
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    lines = []
    for r in rows:
        cells = [
            r[0].ljust(widths[0]),
            *(c.rjust(w) for c, w in zip(r[1:], widths[1:], strict=True)),
        ]
        lines.append("  ".join(cells).rstrip())
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--min-score", type=float, default=0.0, help="fail under this score, in percent"
    )
    parser.add_argument(
        "--no-diffs", action="store_true", help="leave the changes out of the report file"
    )
    args = parser.parse_args()

    found = results()
    if not found or "not checked" in found.values():
        sys.exit(
            "The mutation run did not finish: run `make mutation` again, "
            "it carries on where it stopped."
        )
    summary = table(found)
    print(summary)

    missed = sorted(m for m, status in found.items() if status not in CAUGHT)
    report = [summary, "", f"Not caught: {len(missed)}", ""]
    for mutant in missed:
        report.append(f"{mutant}: {found[mutant]}")
        if not args.no_diffs:
            report += [mutmut("show", mutant).rstrip(), ""]
    REPORT.write_text("\n".join(report) + "\n")
    print(f"\nEvery mutant that was not caught, with its change: {REPORT}")

    total = score(Counter(found.values()))
    if total < args.min_score:
        print(f"\nThe score is {total:.1f}%, under the bar of {args.min_score:.1f}%.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
