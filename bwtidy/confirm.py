"""
The gate in front of every change to the vault.

A command that writes first prints everything it is about to do. Then:

    --dry-run   stops there. Nothing is changed.
    (default)   asks you to type "yes" at the terminal.
    --yes       skips the question, for scripts. Without it, a run that is
                not attached to a terminal refuses instead of guessing.
"""

import sys


def add_flags(parser):
    parser.add_argument("--dry-run", action="store_true",
                        help="show what would change, then stop")
    parser.add_argument("--yes", action="store_true",
                        help="do not ask for confirmation")


def proceed(args, question):
    """True when the change may go ahead. Call it after printing the change."""
    if args.dry_run:
        print("\nDry run: nothing was changed.")
        return False
    if args.yes:
        return True
    if not sys.stdin.isatty():
        sys.exit("\nNot a terminal, so nobody can confirm this. Nothing was changed.\n"
                 "Read the list above, then run the command again with --yes.")
    print(f"\n{question} Type yes to continue: ", end="", flush=True)
    if sys.stdin.readline().strip().lower() != "yes":
        sys.exit("Stopped. Nothing was changed.")
    return True
