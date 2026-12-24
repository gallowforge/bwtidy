"""
The only module that runs the Bitwarden command-line client `bw`.

Three rules hold for every call, and tests/test_safety.py checks each one:

  1. The session key reaches `bw` through the BW_SESSION environment variable.
     It is never put on a command line, where any local user could read it in
     the process list, and bwtidy never writes it anywhere.
  2. Item data (passwords, TOTP seeds, notes) reaches `bw create` and `bw edit`
     on standard input, never as an argument.
  3. An error message names the bw subcommand and repeats bw's own first line
     of complaint. It never repeats an argument or a payload.
"""

import base64
import json
import os
import subprocess
import sys

# Replaced by `--demo` with the fake client in tests/bin, so a demo run can
# never reach a real vault.
COMMAND = ["bw"]

# Set by `--export FILE`: (items, folders) read from an export instead of `bw`.
EXPORT = None

NO_SESSION = ('BW_SESSION is not set. Unlock the vault first:\n'
              '    export BW_SESSION="$(bw unlock --raw)"')


class BwError(RuntimeError):
    """`bw` exited with an error."""


def _run(args, payload=None):
    session = os.environ.get("BW_SESSION")
    if not session:
        sys.exit(NO_SESSION)
    try:
        p = subprocess.run(
            [*COMMAND, *args, "--nointeraction"],
            input=payload,
            stdin=None if payload is not None else subprocess.DEVNULL,
            capture_output=True, text=True)
    except FileNotFoundError:
        sys.exit("The Bitwarden CLI `bw` is not on PATH. "
                 "Install it: https://bitwarden.com/help/cli/")
    if p.returncode != 0:
        lines = p.stderr.strip().splitlines()
        # Take the key out before cutting: half a key would not be recognised.
        reason = (lines[0] if lines else "no message").replace(session, "[session]")[:200]
        raise BwError(f"bw {' '.join(args[:2])} failed: {reason}")
    return p.stdout


def _json(args, payload=None):
    out = _run(args, payload)
    try:
        return json.loads(out)
    except ValueError:
        sys.exit(f"Could not read the output of `bw {' '.join(args[:2])}`: it is not JSON.")


def _encode(obj):
    return base64.b64encode(json.dumps(obj).encode()).decode()


def require_unlocked():
    """Stop with a plain instruction unless `bw` reports an unlocked vault."""
    if EXPORT:
        return
    try:
        status = _json(["status"]).get("status")
    except BwError as e:
        sys.exit(str(e))
    if status == "unauthenticated":
        sys.exit("bw is not logged in. Run: bw login")
    if status != "unlocked":
        sys.exit("The vault is locked, or BW_SESSION has expired. Unlock it again:\n"
                 '    export BW_SESSION="$(bw unlock --raw)"')


def items():
    if EXPORT:
        return EXPORT[0]
    return _json(["list", "items"])


def mine(all_items, quiet=False):
    """The items bwtidy may change: yours. An item that belongs to an
    organisation is shared with other people, and editing it may not even be
    allowed, so every command that writes leaves those alone."""
    own = [it for it in all_items if not it.get("organizationId")]
    if len(own) < len(all_items) and not quiet:
        n = len(all_items) - len(own)
        print(f"{n} organisation item{'s' if n != 1 else ''} left alone: "
              "bwtidy only changes items that are yours alone.")
    return own


def trash():
    return _json(["list", "items", "--trash"])


def folders():
    """{id: name} of the real folders. bw also lists a "No Folder" row with a
    null id; that one is not a folder."""
    if EXPORT:
        return EXPORT[1]
    return {f["id"]: f["name"] for f in _json(["list", "folders"]) if f.get("id")}


def edit_item(item):
    _run(["edit", "item", item["id"]], payload=_encode(item))


def create_item(item):
    return _json(["create", "item"], payload=_encode(item))


def trash_item(item_id):
    """Soft delete: the item goes to the Bitwarden trash, not away."""
    _run(["delete", "item", item_id])


def restore_item(item_id):
    _run(["restore", "item", item_id])


def create_folder(name):
    return _json(["create", "folder"], payload=_encode({"name": name}))["id"]


def delete_folder(folder_id):
    _run(["delete", "folder", folder_id])


def sync():
    _run(["sync"])
