"""
bwtidy audit: a read-only health report.

No model, no network beyond the vault, no writes. Passwords are compared by
their SHA-256 in memory and are never printed, logged or sent anywhere.
"""

import datetime as dt
import hashlib
import re
from collections import defaultdict

from . import config, urls, vault
from .text import count, parse_date

WEAK_LEN = 12
STALE_YEARS = 3


def strength(password):
    """(length, character classes present). Triage, not an entropy estimate."""
    classes = sum(bool(re.search(p, password)) for p in
                  (r"[a-z]", r"[A-Z]", r"[0-9]", r"[^a-zA-Z0-9]"))
    return len(password), classes


def findings(items, folders, critical, now=None):
    """Everything the report shows, as data. Pure: no I/O, no printing.
    `critical` names the folders where a missing second factor matters most."""
    now = now or dt.datetime.now(dt.UTC)
    logins = [i for i in items if (i.get("login") or {}).get("password")]

    def folder(it):
        return folders.get(it.get("folderId"), "")

    by_password = defaultdict(list)
    for it in logins:
        by_password[hashlib.sha256(it["login"]["password"].encode()).hexdigest()].append(it)
    reused = sorted((g for g in by_password.values() if len(g) > 1), key=lambda g: -len(g))

    weak = sorted(((*strength(it["login"]["password"]), it) for it in logins),
                  key=lambda row: row[:2])
    weak = [(n, c, it) for n, c, it in weak if n < WEAK_LEN or c <= 2]

    no_2fa = sorted((it for it in logins
                     if folder(it) in critical and not it["login"].get("totp")),
                    key=folder)

    no_url = [it for it in logins if not urls.host(it)]

    stale = sorted(((d, it) for it in logins
                    if (d := parse_date(it.get("revisionDate")))
                    and (now - d).days / 365.25 >= STALE_YEARS),
                   key=lambda row: row[0])

    return {"logins": logins, "folder": folder, "reused": reused, "weak": weak,
            "no_2fa": no_2fa, "no_url": no_url, "stale": stale}


def run(args):
    vault.require_unlocked()
    critical = set(config.load()["critical_folders"])
    items, folders = vault.items(), vault.folders()
    f = findings(items, folders, critical)
    folder = f["folder"]

    def row(it, note=""):
        return f"{it['name'][:28]:<28}  {folder(it):<22}  {note}".rstrip()

    flagged = 0
    if f["reused"]:
        entries = sum(len(g) for g in f["reused"])
        print(f"REUSED PASSWORDS ({count(len(f['reused']), 'password')} "
              f"shared across {entries} entries)")
        for n, group in enumerate(f["reused"], 1):
            in_critical = any(folder(i) in critical for i in group)
            for k, it in enumerate(group):
                lead = f"group {n}" if k == 0 else ""
                note = "critical account" if in_critical and k == 0 else ""
                print(f"  {lead:<8} {row(it, note)}")
            flagged += len(group) - 1
        print()

    def section(title, rows):
        nonlocal flagged
        if rows:
            print(title)
            for r in rows:
                print(f"  {r}")
            print()
            flagged += len(rows)

    section(f"WEAK PASSWORDS ({len(f['weak'])}): under {WEAK_LEN} characters, "
            "or two character classes or fewer",
            [f"{n:>2} chars, {c} class{'es' if c != 1 else ''}  {row(it)}"
             for n, c, it in f["weak"]])
    section(f"NO SECOND FACTOR ON A CRITICAL ACCOUNT ({len(f['no_2fa'])})",
            [row(it) for it in f["no_2fa"]])
    section(f"NO WEBSITE SET, AUTOFILL CANNOT WORK ({len(f['no_url'])})",
            [row(it) for it in f["no_url"]])
    section(f"NOT CHANGED IN {STALE_YEARS}+ YEARS ({len(f['stale'])})",
            [f"{d:%Y-%m-%d}  {row(it)}" for d, it in f["stale"][:40]])

    if not critical & set(folders.values()):
        print("Second factors were not checked: no folder here is named "
              + ", ".join(sorted(critical)) + ".\n"
              "Name your important folders in bwtidy.json under critical_folders.\n")
    print(f"{count(len(items), 'item')} scanned, {len(f['logins'])} with a password, "
          f"in {count(len(folders), 'folder')}.")
    if flagged:
        print(f"{flagged} flagged. Nothing was changed, and no password was printed.")
    else:
        print("Nothing flagged. No password was printed.")
