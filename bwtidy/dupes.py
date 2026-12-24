"""
bwtidy dupes: a read-only duplicate report.

Never writes, never deletes, never calls a model. Groups logins by registrable
domain (login.example.com is example.com) and normalised username
(alex+shop@example.com is alex@example.com), then tiers each group by how
sure the match is.
"""

import re

from . import urls, vault
from .text import count


def domains(item):
    out = []
    for h in urls.hosts(item):
        d = urls.registrable(h)
        if d and d not in out:
            out.append(d)
    return out


def norm_user(u):
    """Alex+shop@Example.com -> alex@example.com"""
    u = (u or "").strip().lower()
    if "@" in u:
        local, _, dom = u.partition("@")
        local = local.split("+")[0]
        if dom in ("gmail.com", "googlemail.com"):
            local = local.replace(".", "")
        return f"{local}@{dom}"
    return u


def norm_name(n):
    n = (n or "").lower()
    n = re.sub(r"\((?:copy|old|new|\d+)\)|\b(?:copy|old|new|backup|dup|duplicate)\b", " ", n)
    n = re.sub(r"[^a-z0-9]+", " ", n)
    return " ".join(n.split())


def tiers(items):
    """{"exact": [...], "same_site": [...], "same_name": [...]}, each a list of
    (heading, username, [items]). Pure."""
    logins = [i for i in items if i.get("login")]
    by_key = {}
    for it in logins:
        user = norm_user(it["login"].get("username"))
        for d in domains(it) or [""]:
            if d or user:
                by_key.setdefault((d, user), []).append(it)

    seen, out = set(), {"exact": [], "same_site": [], "same_name": []}
    for (dom, user), group in by_key.items():
        ids = frozenset(i["id"] for i in group)
        if len(group) < 2 or ids in seen:
            continue
        seen.add(ids)
        passwords = {i["login"].get("password") for i in group}
        tier = "exact" if (user and len(passwords) == 1) else "same_site"
        out[tier].append((dom or "(no url)", user or "(no username)", group))

    # Same-name groups that the domain pass missed entirely.
    by_name = {}
    for it in logins:
        by_name.setdefault(norm_name(it.get("name")), []).append(it)
    for name, group in by_name.items():
        ids = frozenset(i["id"] for i in group)
        if len(group) < 2 or not name or ids in seen:
            continue
        seen.add(ids)
        out["same_name"].append((name, "", group))
    return out


LABELS = {
    "exact": "SAME SITE, SAME USER, SAME PASSWORD: one account saved more than once",
    "same_site": "SAME SITE, SAME USER, DIFFERENT PASSWORD: check before touching",
    "same_name": "SAME NAME, DIFFERENT OR MISSING SITE: probably related",
}


def run(args):
    vault.require_unlocked()
    items = vault.items()
    found = tiers(items)
    total = 0
    for tier, label in LABELS.items():
        groups = found[tier]
        if not groups:
            continue
        print(f"{label} ({len(groups)})")
        for dom, user, group in sorted(groups, key=lambda g: -len(g[2])):
            total += len(group) - 1
            print(f"  {dom}" + (f"  [{user}]" if user else ""))
            for it in group:
                shown = ", ".join(urls.display(u) for u in urls.uris(it)[:2]) or "(no url)"
                print(f"    {it['name'][:34]:<34}  {shown}")
        print()

    logins = sum(1 for i in items if i.get("login"))
    print(f"{count(logins, 'login')} scanned. {count(total, 'entry', 'entries')} "
          "would go if every group were collapsed.")
    print("Nothing was changed. `bwtidy merge plan` proposes the safe merges.")
