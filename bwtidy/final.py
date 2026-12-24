"""
bwtidy final: the last pass.

    bwtidy final plan        write final_plan.json
    bwtidy final apply       back up, then make the changes

  1. Asks the model again about everything still in Uncategorized. Worth
     doing once entries have real names instead of raw hostnames.
  2. Adds the URL you configured to logins that have none, so autofill works.
  3. Converts the entries you listed that are not logins (a device, a
     recovery key) into Secure Notes. The username, the secret, a TOTP seed
     and the URLs move into the note text. An entry with a passkey is left
     alone, because a note cannot hold one.
  4. Deletes folders that are empty.
  5. Reports the pairs it will not guess at (same site and user, different
     password) with the age of each password.
"""

import datetime as dt
import sys
from collections import defaultdict

from . import config, confirm, folders, model, store, urls, vault
from .text import count, parse_date

PLAN = "final_plan.json"

SYSTEM_PROMPT = """You are a precise data classifier. You assign vault entries to folders.

RULES:
1. Assign every entry. Never skip one.
2. Return the exact `id` given, character for character.
3. `folder` MUST be copied verbatim from the ALLOWED FOLDERS list.
4. Judge from the entry's name, username and hostname.
5. Only use "Uncategorized" if the entry is genuinely unclassifiable. You are
   seeing these because a first pass gave up on them - try harder this time,
   the names are now clean and readable.
6. Banks, cards, payment, crypto, insurance -> "Financial".
7. Servers, routers, DNS, registrars, NAS, self-hosted services -> "Infrastructure".
8. Newspapers, magazines, news sites, streaming, music, video, film -> "Entertainment".
9. Online stores and marketplaces of any kind -> "Shopping".
10. Output JSON only. No prose, no markdown fences.
"""


def password_age(item, now):
    then = parse_date((item.get("login") or {}).get("passwordRevisionDate")
                      or item.get("creationDate"))
    return f"{(now - then).days} days ago" if then else "at an unknown time"


def reclassify(uncategorized):
    """{id: folder} for the entries the model can now place."""
    moves, allowed = {}, folders.allowed_folders()
    for i in range(0, len(uncategorized), 30):
        chunk = uncategorized[i:i + 30]
        print(f"  asking about {i + 1}-{i + len(chunk)} of {len(uncategorized)}")
        try:
            for a in folders.classify([folders.slim(it) for it in chunk], allowed,
                                      SYSTEM_PROMPT):
                if (a["folder"] in allowed and a["folder"] != "Uncategorized"
                        and a["id"] in {it["id"] for it in chunk}):
                    moves[a["id"]] = a["folder"]
        except Exception as e:      # the model's reply is untrusted input
            print(f"    failed ({type(e).__name__}), these stay where they are",
                  file=sys.stderr)
    return moves


def cmd_plan(args):
    store.require_private_cwd()
    vault.require_unlocked()
    cfg = config.load()
    everything, names = vault.items(), vault.folders()
    items = vault.mine(everything)
    by_name = {n: fid for fid, n in names.items()}
    now = dt.datetime.now(dt.UTC)

    uncategorized = [it for it in items if names.get(it.get("folderId")) == "Uncategorized"]
    print(f"{count(len(everything), 'item')}, {len(uncategorized)} in Uncategorized.")
    moves = {}
    if uncategorized:
        model.require_model()
        moves = reclassify(uncategorized)
    item_name = {it["id"]: it["name"] for it in items}

    add_url = [{"id": it["id"], "name": it["name"], "url": cfg["add_url"][it["name"]]}
               for it in items if it["name"] in cfg["add_url"] and it.get("type") == 1
               and not urls.uris(it)]
    listed = [it for it in items if it["name"] in cfg["to_note"] and it.get("type") == 1]
    passkeys = [it for it in listed if (it.get("login") or {}).get("fido2Credentials")]
    to_note = [{"id": it["id"], "name": it["name"]} for it in listed if it not in passkeys]

    # A folder may only go if nothing is in it and nothing is about to land in it.
    used = ({it.get("folderId") for it in everything}
            | {by_name.get(f) for f in moves.values()})
    drop_folders = [{"id": fid, "name": n} for fid, n in names.items() if fid not in used]

    touched = set(moves) | {r["id"] for r in add_url} | {r["id"] for r in to_note}
    salt = store.new_salt()
    store.write_json(PLAN, {
        "kind": "final",
        "created": now.isoformat(timespec="seconds"),
        "salt": salt,
        "seen": store.seen(salt, [it for it in items if it["id"] in touched]),
        "moves": [{"id": i, "name": item_name[i], "to": f} for i, f in moves.items()],
        "add_url": add_url, "to_note": to_note, "drop_folders": drop_folders})

    print()
    show({"moves": [{"name": item_name[i], "to": f} for i, f in moves.items()],
          "add_url": add_url, "to_note": to_note, "drop_folders": drop_folders})
    for it in passkeys:
        print(f"NOT CONVERTED: {it['name']} holds a passkey, which a note cannot")

    pairs = defaultdict(list)
    for it in items:
        user = (it.get("login") or {}).get("username")
        if user and urls.host(it):
            pairs[(urls.registrable(urls.host(it)), user.lower())].append(it)
    pairs = [(k, g) for k, g in pairs.items()
             if len({i["login"].get("password") for i in g}) > 1]
    if pairs:
        print(f"\nLEFT ALONE: same site and user, different password ({len(pairs)})")
        print("  The password's age shows which copy is stale.")
        for (host, user), group in pairs:
            print(f"  {host} [{user}]")
            for it in group:
                print(f"    {it['name'][:38]:<38}  password set {password_age(it, now)}")
    print(f"\nNothing was changed. Read {PLAN}, then: bwtidy final apply --dry-run")


def show(plan):
    rows = [("MOVE OUT OF UNCATEGORIZED", [f"{m['name'][:38]:<38}  -> {m['to']}"
                                           for m in plan["moves"]]),
            ("ADD URL", [f"{r['name'][:38]:<38}  {urls.display(r['url'])}"
                         for r in plan["add_url"]]),
            ("CONVERT TO SECURE NOTE", [r["name"] for r in plan["to_note"]]),
            ("DELETE EMPTY FOLDER", [f["name"] for f in plan["drop_folders"]])]
    for title, lines in rows:
        if lines:
            print(f"{title} ({len(lines)})")
            for line in lines:
                print(f"  {line}")


def cmd_apply(args):
    store.require_private_cwd()
    vault.require_unlocked()
    plan = store.read_plan(PLAN, "final", "final")
    if not any(plan[k] for k in ("moves", "add_url", "to_note", "drop_folders")):
        return print("Nothing to do.")
    live, names = {it["id"]: it for it in vault.items()}, vault.folders()
    store.require_unchanged(plan, live, "final", [
        r["id"] for key in ("moves", "add_url", "to_note") for r in plan[key]])
    by_name = {n: fid for fid, n in names.items()}

    # A folder that has gained an item since the plan is no longer empty: keep it.
    in_use = {it.get("folderId") for it in live.values()}
    kept = [f for f in plan["drop_folders"] if f["id"] in in_use]
    plan["drop_folders"] = [f for f in plan["drop_folders"]
                            if f["id"] not in in_use and f["id"] in names]
    new = sorted({m["to"] for m in plan["moves"]} - set(by_name))

    for name in new:
        print(f"  create folder: {name}")
    show(plan)
    for f in kept:
        print(f"  keeping folder {f['name']}: it is no longer empty")
    if not confirm.proceed(args, "Make these changes?"):
        return

    backup = store.write_backup("final", [live[i] for i in plan["seen"]], names)
    print(f"Backed up {count(len(plan['seen']), 'item')} to {backup}")
    try:
        for name in new:
            by_name[name] = vault.create_folder(name)
        for m in plan["moves"]:
            live[m["id"]] = {**live[m["id"]], "folderId": by_name[m["to"]]}
            vault.edit_item(live[m["id"]])
        for r in plan["add_url"]:
            it = live[r["id"]]
            live[r["id"]] = {**it, "login": {**it["login"],
                                             "uris": [{"uri": r["url"], "match": None}]}}
            vault.edit_item(live[r["id"]])
        for r in plan["to_note"]:
            it = live[r["id"]]
            login = it.get("login") or {}
            moved = [f"{label}: {login[key]}" for label, key in
                     (("username", "username"), ("value", "password"), ("totp", "totp"))
                     if login.get(key)]
            moved += [f"url: {u}" for u in urls.uris(it)]
            live[r["id"]] = {**it, "type": 2, "login": None, "secureNote": {"type": 0},
                             "notes": "\n".join([it.get("notes") or "", *moved]).strip()}
            vault.edit_item(live[r["id"]])
        for f in plan["drop_folders"]:
            vault.delete_folder(f["id"])
        vault.sync()
    except vault.BwError as e:
        sys.exit(f"{e}\nStopped part of the way. Undo with: bwtidy restore {backup}")
    print(f"{len(plan['moves'])} moved, {count(len(plan['add_url']), 'URL')} added, "
          f"{len(plan['to_note'])} converted, "
          f"{count(len(plan['drop_folders']), 'folder')} deleted.\n"
          f"Undo the item changes with: bwtidy restore {backup}")
