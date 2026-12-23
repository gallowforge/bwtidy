"""
The command line: `bwtidy <command>`.

    bwtidy audit                              read-only health report
    bwtidy dupes                              read-only duplicate report
    bwtidy dead [--dns]                       deletion checklist, cleanup.md
    bwtidy folders plan|apply|verify|revert   sort into folders (local model)
    bwtidy rename plan|apply|revert           clean names (local model)
    bwtidy fix                                repair the rename plan, no model
    bwtidy merge plan|apply                   fold duplicates, trash the dead
    bwtidy polish                             prove the merge lost nothing
    bwtidy final plan|apply                   last pass
    bwtidy restore [backup]                   undo an apply from its backup
    bwtidy clean                              delete plans and backups here

Commands that change the vault print the change first and ask. Each takes
--dry-run (stop after printing) and --yes (do not ask).
"""

import argparse
import os
import re
import sys
import traceback

from . import (
    __version__,
    audit,
    clean,
    confirm,
    dead,
    demo,
    dupes,
    export,
    final,
    fix,
    folders,
    merge,
    polish,
    rename,
    restore,
    vault,
)

# `python3 bwtidy.py plan` was the folders command in version 1.0.
OLD_FOLDER_ACTIONS = ("plan", "apply", "verify", "revert")

# Text from the vault is untrusted. An item name can hold terminal escape
# sequences or bidirectional overrides, so they never reach the terminal.
UNPRINTABLE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")


class Printable:
    def __init__(self, stream):
        self._stream = stream

    def write(self, text):
        return self._stream.write(UNPRINTABLE.sub("?", text))

    def __getattr__(self, name):
        return getattr(self._stream, name)


def build_parser():
    raw = argparse.RawDescriptionHelpFormatter
    p = argparse.ArgumentParser(
        prog="bwtidy", formatter_class=raw,
        description="Audit and tidy a Bitwarden or Vaultwarden vault on your own machine.",
        epilog=__doc__.split("\n\n", 1)[1])
    p.add_argument("--version", action="version", version=f"bwtidy {__version__}")
    p.add_argument("--demo", action="store_true",
                   help="run on an invented vault with a fake bw; never touches a real one")
    sub = p.add_subparsers(dest="command", metavar="command", required=True)

    def command(name, module, run=None):
        c = sub.add_parser(name, description=module.__doc__, formatter_class=raw)
        c.set_defaults(run=run or getattr(module, "run", None))
        return c

    def actions(parser, table):
        acts = parser.add_subparsers(dest="action", metavar="|".join(table), required=True)
        made = {}
        for name, (fn, writes) in table.items():
            made[name] = a = acts.add_parser(name)
            a.set_defaults(run=fn, needs_model=fn in MODEL_STEPS)
            if writes:
                confirm.add_flags(a)
        return made

    reports = [command("audit", audit), command("dupes", dupes), command("dead", dead)]
    reports[2].add_argument(
        "--dns", action="store_true",
        help="also test whether each domain still resolves (sends DNS queries)")
    for report in reports:
        report.add_argument(
            "--export", metavar="FILE",
            help="read an unencrypted .json export instead of asking bw")

    actions(command("folders", folders), {
        "plan": (folders.cmd_plan, False), "apply": (folders.cmd_apply, True),
        "verify": (folders.cmd_verify, False), "revert": (folders.cmd_revert, True)})
    actions(command("rename", rename), {
        "plan": (rename.cmd_plan, False), "apply": (rename.cmd_apply, True),
        "revert": (rename.cmd_revert, True)})

    c = command("fix", fix)
    c.add_argument("--dry-run", "--dry", action="store_true",
                   help="show the repairs, do not rewrite the plan")

    made = actions(command("merge", merge), {
        "plan": (merge.cmd_plan, False), "apply": (merge.cmd_apply, True),
        "restore": (restore.run, True)})     # 1.0 name for `bwtidy restore`
    made["plan"].add_argument(
        "--dns", action="store_true",
        help="trash a listed dead domain only if it also fails to resolve now")
    made["restore"].add_argument("backup", nargs="?")

    command("polish", polish).add_argument("backup", nargs="?")
    actions(command("final", final), {
        "plan": (final.cmd_plan, False), "apply": (final.cmd_apply, True)})

    c = command("restore", restore)
    c.add_argument("backup", nargs="?", help="default: the newest backup in ./backups")
    confirm.add_flags(c)
    confirm.add_flags(command("clean", clean))
    return p


MODEL_STEPS = (folders.cmd_plan, rename.cmd_plan, final.cmd_plan)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    use_demo = "--demo" in argv
    argv = [a for a in argv if a != "--demo"]
    if argv and argv[0] in OLD_FOLDER_ACTIONS:
        argv.insert(0, "folders")
    args = build_parser().parse_args(argv)

    os.umask(0o077)
    sys.stdout, sys.stderr = Printable(sys.stdout), Printable(sys.stderr)
    try:
        if use_demo:
            demo.enable(getattr(args, "needs_model", False))
        if getattr(args, "export", None):
            vault.EXPORT = export.load(args.export)
        return args.run(args) or 0
    except vault.BwError as e:
        sys.exit(str(e))
    except KeyboardInterrupt:
        sys.exit("\nInterrupted.")
    except Exception as e:
        # A traceback or an exception's message can quote vault data, so
        # neither is shown unless asked for.
        if os.environ.get("BWTIDY_DEBUG") == "1":
            raise
        where = traceback.extract_tb(e.__traceback__)[-1]
        sys.exit(f"bwtidy stopped on an internal error: {type(e).__name__} at "
                 f"{os.path.basename(where.filename)}:{where.lineno}.\n"
                 "The details are not printed because they can contain vault data. "
                 "To see them: BWTIDY_DEBUG=1")
    finally:
        sys.stdout.flush()
