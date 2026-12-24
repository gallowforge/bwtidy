"""
bwtidy polish: prove the merge lost nothing, then list what is left to fix.

    bwtidy polish [backup file]       default: the newest backup in ./backups

Compares the live vault with the backup written before the merge and checks
that every URL, TOTP seed and note that existed before still exists now.
Entries that merge trashed as dead were meant to go. Which ones is read from
the backup, or from a plan that is proven to be the one the backup was made
for; a later merge_plan.json says nothing about an earlier merge.
Then it lists what remains. It is read-only.
"""

import os
import re
from collections import Counter, defaultdict

from . import merge, store, urls, vault
from .text import count


def lost(saved, items):
    """What the backup holds that the live vault no longer does:
    [(kind, item name, detail safe to print)]. Pure."""
    live_uris = {u.lower() for it in items for u in urls.uris(it)}
    live_totp = {(it.get("login") or {}).get("totp") for it in items}
    live_notes = {(it.get("notes") or "").strip() for it in items}
    out = []
    for old in saved.values():
        for u in urls.uris(old):
            if u.lower() not in live_uris:
                out.append(("URL", old["name"], urls.display(u)))
        if (old.get("login") or {}).get("totp") and old["login"]["totp"] not in live_totp:
            out.append(("TOTP seed", old["name"], ""))
        if (old.get("notes") or "").strip() and old["notes"].strip() not in live_notes:
            out.append(("note", old["name"], ""))
    return out


def is_plan_of(plan, saved):
    """Whether this merge plan is the one the backup was made for: it recorded
    exactly the items of the backup, exactly as they are saved there."""
    return (isinstance(plan, dict) and plan.get("kind") == "merge" and "salt" in plan
            and plan.get("seen") == store.seen(plan["salt"], saved.values()))


def trashed_as_dead(path, saved):
    """({ids that merge trashed as dead}, a line to print or ""). Without proof
    nothing is excused: a wrong alarm is better than a loss nobody hears of."""
    plan = store.read_json(merge.PLAN, "") if os.path.exists(merge.PLAN) else None
    matches = is_plan_of(plan, saved)
    # Version 1.0 recorded nothing in a plan that could be compared.
    known = isinstance(plan, dict) and "seen" in plan
    other = (f"  {merge.PLAN} " + ("is not the plan this backup was made for" if known
                                   else "cannot be matched to this backup")
             + ", so it was not used.\n")
    backup = store.read_json(path, "")
    if "bwtidy_backup" in backup and "trashed_as_dead" in backup:
        return set(backup["trashed_as_dead"]), "" if plan is None or matches else other
    if matches:
        return {d["id"] for d in plan["deletes"]}, ""
    return set(), (other if plan is not None else "") + (
        "  This backup does not say which entries were trashed as dead. If there were\n"
        "  any, they are counted as lost below.\n")


def run(args):
    store.require_private_cwd()
    vault.require_unlocked()
    items, folders = vault.items(), vault.folders()
    print(f"Live vault: {count(len(items), 'item')}, {count(len(folders), 'folder')}\n")

    problems, checked = 0, bool(args.backup or store.backups("merge"))
    if checked:
        path, saved, _ = store.read_backup(args.backup, "merge")
        dead, about_the_plan = trashed_as_dead(path, saved)
        saved = {i: it for i, it in saved.items() if i not in dead}
        missing = lost(saved, items)
        problems = len(missing)
        print(f"MERGE INTEGRITY (against {path}, {count(len(saved), 'item')})")
        print(about_the_plan, end="")
        for kind in ("URL", "TOTP seed", "note"):
            rows = [m for m in missing if m[0] == kind]
            if rows:
                print(f"  LOST {kind}: {len(rows)}")
                for _, name, detail in rows[:12]:
                    print(f"    {name}" + (f"  {detail}" if detail else ""))
            else:
                print(f"  every {kind} preserved")
    else:
        print("No merge backup here, so the merge integrity check was skipped.")

    names = {n: c for n, c in Counter(i["name"] for i in items).items() if c > 1}
    print("\nDUPLICATE NAMES")
    for n, c in sorted(names.items(), key=lambda x: -x[1]):
        print(f"  {n}  x{c}")
    if not names:
        print("  none")

    print("\nSAME SITE, SAME USER, DIFFERENT PASSWORD")
    print("  Not merged on purpose: two accounts, or one stale copy. You decide.")
    by_login = defaultdict(list)
    for it in items:
        user = (it.get("login") or {}).get("username")
        sites = sorted({urls.registrable(h) for h in urls.hosts(it)})
        if user and sites:
            by_login[(sites[0], user.lower())].append(it)
    pairs = [(k, g) for k, g in sorted(by_login.items())
             if len({i["login"].get("password") for i in g}) > 1]
    for (host, user), group in pairs:
        print(f"  {host} [{user}]: {', '.join(i['name'] for i in group)}")
    if not pairs:
        print("  none")

    used = {i.get("folderId") for i in items}
    empty = [n for fid, n in folders.items() if fid not in used]
    no_folder = [i["name"] for i in items if not i.get("folderId")]
    uncategorized = sum(1 for i in items if folders.get(i.get("folderId")) == "Uncategorized")
    no_url = [i["name"] for i in items if i.get("type") == 1 and not urls.uris(i)]
    not_urls = sorted({i["name"] for i in items for u in urls.uris(i)
                       if not urls.parse(u)[0] and not urls.APP_ID.match(u)})
    print("\nSTRUCTURE")
    print(f"  empty folders: {len(empty)}" + (f"  ({', '.join(empty)})" if empty else ""))
    print(f"  items with no folder: {len(no_folder)}")
    print(f"  items still in Uncategorized: {uncategorized}")
    print(f"  logins with no URL, so autofill cannot work: {len(no_url)}"
          + (f"  ({', '.join(no_url[:10])})" if no_url else ""))
    if not_urls:
        print(f"  entries whose URL is not a web address: {', '.join(not_urls[:8])}")

    odd = sorted(i["name"] for i in items
                 if re.search(r"\.(com|net|org|io|tv|me|app|co|sh|xyz)\b", i["name"], re.I)
                 or (i["name"].islower() and len(i["name"]) > 4)
                 or re.search(r"\(port \d+\)", i["name"]))
    print(f"\nNAMES WORTH A SECOND LOOK ({len(odd)})")
    for n in odd[:25]:
        print(f"  {n}")
    if len(odd) > 25:
        print(f"  ... {len(odd) - 25} more")

    if problems:
        print(f"\n{count(problems, 'integrity problem')}. Put everything back with: bwtidy restore")
        return 1
    print("\n" + ("No data was lost in the merge." if checked else "No merge was checked.")
          + " Everything above is cosmetic.")
