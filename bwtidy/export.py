"""
Read an unencrypted JSON export, for the read-only reports.

    bwtidy audit --export bitwarden_export.json

This is the way to use the reports without the `bw` command-line client:
export the vault as .json from any Bitwarden or Vaultwarden client and point
`audit`, `dupes` or `dead` at the file. Individual and organisation exports
are read. An export cannot be changed, so the commands that write need `bw`.

What is not read, each with its own message: encrypted exports (account
restricted or password protected), .csv exports, and .zip exports.

An unencrypted export is your whole vault in clear text. Delete it when you
are done.
"""

import json
import os
import stat
import sys

TYPES = {1: "login", 2: "secureNote", 3: "card", 4: "identity", 5: "sshKey"}


def load(path):
    """(items, {folder id: folder name}) in the shape `bw list items` returns."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        sys.exit(f"Cannot read {path}: {e.strerror}")

    if raw[:2] == b"PK":
        sys.exit(f"{path} is a .zip export. Unzip it and pass the data.json inside.")
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except ValueError:
        first = raw[:400].decode("utf-8", "replace").splitlines()[0:1]
        if first and "login_password" in first[0]:
            _warn_if_readable_by_others(path)
            sys.exit(f"{path} is a .csv export. bwtidy reads the .json export, which also "
                     "carries cards, identities, SSH keys and the dates.\n"
                     "Export again and choose the format .json.")
        sys.exit(f"{path} is not JSON, so it is not a Bitwarden .json export.")

    if not isinstance(data, dict):
        sys.exit(f"{path} is JSON but not a Bitwarden export (expected an object).")
    if data.get("encrypted"):
        kind = "password protected" if data.get("passwordProtected") else "account restricted"
        sys.exit(f"{path} is an encrypted export ({kind}). bwtidy cannot read it.\n"
                 "Export again as plain .json, or use the bw client instead of a file.")
    if not isinstance(data.get("items"), list):
        sys.exit(f"{path} has no \"items\" list, so it is not a Bitwarden .json export.")
    _warn_if_readable_by_others(path)

    # An individual export has folders. An organisation export has collections
    # instead; there the first collection of an item stands in for its folder.
    collections = {c.get("id"): c.get("name") or "(no name)"
                   for c in data.get("collections") or [] if isinstance(c, dict)}
    folders = {f.get("id"): f.get("name") or "(no name)"
               for f in data.get("folders") or [] if isinstance(f, dict) and f.get("id")}

    items, unknown = [], 0
    for n, raw_item in enumerate(data["items"]):
        if not isinstance(raw_item, dict):
            sys.exit(f"{path}: item {n + 1} is not an object.")
        if raw_item.get("deletedDate"):
            continue
        item = _normalise(raw_item, n)
        if item["type"] not in TYPES:
            unknown += 1
        if collections and not item.get("folderId"):
            in_collections = [c for c in item["collectionIds"] if c in collections]
            item["folderId"] = in_collections[0] if in_collections else None
        items.append(item)
    if unknown:
        print(f"note: {unknown} item(s) have a type this version does not know. "
              "They are counted and listed by name only.", file=sys.stderr)
    return items, {**collections, **folders} if collections else folders


def _normalise(raw, n):
    """Fill in what older or hand-made exports leave out, so the reports can
    rely on one shape. Nothing is invented: a missing value stays empty."""
    item = dict(raw)
    item["id"] = str(item.get("id") or f"export-item-{n + 1}")
    item["name"] = str(item.get("name") or "(no name)")
    try:
        item["type"] = int(item.get("type") or 0)
    except (TypeError, ValueError):
        item["type"] = 0
    ids = item.get("collectionIds") or []
    item["collectionIds"] = [ids] if isinstance(ids, str) else list(ids)
    login = item.get("login")
    if isinstance(login, dict):
        uris = [u if isinstance(u, dict) else {"uri": str(u)} for u in login.get("uris") or []]
        item["login"] = {**login, "uris": uris}
        for key in ("username", "password", "totp"):
            if item["login"].get(key) is not None:
                item["login"][key] = str(item["login"][key])
    else:
        item["login"] = None
    return item


def _warn_if_readable_by_others(path):
    if not hasattr(os, "getuid"):
        return
    mode = stat.S_IMODE(os.stat(path).st_mode)
    if mode & 0o077:
        print(f"note: {path} can be read by other users (mode {mode:o}) and holds your "
              "vault in clear text.\n"
              f"      Run: chmod 600 {path}   and delete it when you are done.",
              file=sys.stderr)
