"""
bwtidy merge: fold duplicate entries into one and trash confirmed-dead ones.

    bwtidy merge plan [--dns]    write merge_plan.json
    bwtidy merge apply           back up, merge, move the rest to the trash

MERGE: entries with the same brand, the same username and the same password
are one account saved several times. The richest entry keeps everything and
takes over the others' URLs, and the copies go to the trash. Autofill still
works on every URL afterwards. Entries that differ by port are never merged:
those are separate services.

DELETE: only entries whose every website is on a domain you listed in
`dead_domains`, or whose name or host matches a service you listed in
`decommissioned`. Nothing else, ever.

Every affected item is saved to ./backups before any change, deletes go to
the Bitwarden trash, and `bwtidy restore` undoes the whole apply.
"""

import datetime as dt
import hashlib
import sys
from collections import defaultdict

from . import config, confirm, dead, store, urls, vault
from .text import count

PLAN = "merge_plan.json"


def brand(item):
    brands = sorted({urls.registrable(h) for h in urls.hosts(item)})
    return brands[0] if brands else ""


def richness(item):
    """How much an entry carries. The richest one survives a merge."""
    login = item.get("login") or {}
    return (len(urls.uris(item)),
            1 if login.get("totp") else 0,
            1 if (item.get("notes") or "").strip() else 0,
            len(item.get("fields") or []),
            1 if item.get("folderId") else 0,
            item.get("revisionDate") or "")


def mergeable(items):
    """[(brand, keep, [drop, ...])] for groups that are provably one account:
    same brand, username and password, and no differing ports."""
    buckets = defaultdict(list)
    for it in items:
        login = it.get("login") or {}
        user, password = (login.get("username") or "").strip(), login.get("password")
        if not user or not password or it.get("type") != 1:
            continue
        b = brand(it)
        if not b or urls.IPV4.match(b) or b == "localhost":
            continue
        digest = hashlib.sha256(password.encode()).hexdigest()
        buckets[(b, user.lower(), digest)].append(it)

    out = []
    for (b, _, _), group in buckets.items():
        if len(group) < 2:
            continue
        ports = {urls.parse(u)[1] for it in group for u in urls.uris(it)}
        if any(ports) and len(ports) > 1:
            continue                    # differing ports: distinct services
        group.sort(key=richness, reverse=True)
        out.append((b, group[0], group[1:]))
    return out


def lost_in_merge(keep, drop):
    """What a dropped copy holds that the survivor does not. A merge that would
    lose a TOTP seed, a note, a custom field, a passkey or an attachment is
    not planned at all."""
    lost = []
    keep_login = keep.get("login") or {}
    for d in drop:
        login = d.get("login") or {}
        if login.get("totp") and login["totp"] != keep_login.get("totp"):
            lost.append(f"{d['name']}: a different TOTP seed")
        if (d.get("notes") or "").strip() and (d["notes"].strip()
                                               != (keep.get("notes") or "").strip()):
            lost.append(f"{d['name']}: a different note")
        if d.get("fields") and d["fields"] != (keep.get("fields") or []):
            lost.append(f"{d['name']}: different custom fields")
        if login.get("fido2Credentials") and (login["fido2Credentials"]
                                              != keep_login.get("fido2Credentials")):
            lost.append(f"{d['name']}: a passkey")
        if d.get("attachments"):
            lost.append(f"{d['name']}: an attachment")
    return lost


def merged_uris(keep, drop):
    """Every URL of the survivor and its copies, the survivor's first, without
    repeats."""
    merged, have = [], set()
    for u in (u for it in [keep, *drop] for u in urls.uris(it)):
        if u.lower() not in have:
            have.add(u.lower())
            merged.append(u)
    return merged


def confirmed_dead(items, cfg, alive=None):
    """{item id: reason} for entries the configuration names as gone. An entry
    that also has a website which is not gone is kept. With a DNS result, a
    dead domain must also fail to resolve now."""
    gone = listed_domains(cfg)
    if alive is not None:
        gone = {d for d in gone if alive.get(d) is False}
    flagged = {}
    for it in items:
        why, hosts = dead.moved_off(it, cfg["decommissioned"]), urls.hosts(it)
        if why is not None:
            flagged[it["id"]] = why
        elif hosts and gone.issuperset(hosts):
            flagged[it["id"]] = f"{hosts[0]} is listed in dead_domains"
    return flagged


def listed_domains(cfg):
    """The domains the configuration calls dead, without the known false positives."""
    return ({d.lower() for d in cfg["dead_domains"]}
            - {d.lower() for d in cfg["dns_false_positives"]})


def cmd_plan(args):
    store.require_private_cwd()
    vault.require_unlocked()
    cfg = config.load()
    everything = vault.items()
    items = vault.mine(everything)

    alive = None
    if args.dns:
        listed = {h for it in items for h in urls.hosts(it)} & listed_domains(cfg)
        print(f"Resolving {count(len(listed), 'listed domain')} through your DNS resolver ...")
        alive = dead.resolves(listed)

    merges, absorbed, held_back = [], set(), []
    for b, keep, drop in mergeable(items):
        lost = lost_in_merge(keep, drop)
        if lost:
            held_back.append((keep["name"], lost))
            continue
        # The plan lists each URL as host and path only. A saved URL can carry
        # a password or a token, and a plan must never hold a secret, so the
        # apply collects the full URLs again from the live items.
        merges.append({"brand": b, "keep_id": keep["id"], "keep_name": keep["name"],
                       "urls": [urls.display(u) for u in merged_uris(keep, drop)],
                       "drop": [{"id": d["id"], "name": d["name"]} for d in drop]})
        absorbed |= {d["id"] for d in drop}

    names = {it["id"]: it["name"] for it in items}
    deletes = [{"id": i, "name": names[i], "reason": why}
               for i, why in confirmed_dead(items, cfg, alive).items() if i not in absorbed]

    touched = ({m["keep_id"] for m in merges} | absorbed | {d["id"] for d in deletes})
    salt = store.new_salt()
    store.write_json(PLAN, {
        "kind": "merge",
        "created": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "salt": salt,
        "seen": store.seen(salt, [it for it in items if it["id"] in touched]),
        "merges": merges, "deletes": deletes})

    show(merges, deletes)
    for name, lost in held_back:
        print(f"\nNOT MERGED: the copies of {name} hold data the survivor lacks:")
        for line in lost:
            print(f"  {line}")
    gone = len(absorbed) + len(deletes)
    print(f"\n{count(len(everything), 'item')} now, {len(everything) - gone} after apply.")
    print(f"Nothing was changed. Read {PLAN}, then: bwtidy merge apply --dry-run")


def show(merges, deletes):
    if merges:
        copies = sum(len(m["drop"]) for m in merges)
        print(f"MERGE ({count(len(merges), 'group')}, "
              f"{count(copies, 'copy', 'copies')} to the trash)")
        for m in merges:
            print(f"  {m['keep_name']} keeps {count(len(m['urls']), 'URL')}")
            for d in m["drop"]:
                print(f"    takes over and trashes: {d['name']}")
    if deletes:
        print(("\n" if merges else "") + f"MOVE TO THE TRASH ({len(deletes)})")
        for d in deletes:
            print(f"  {d['name'][:38]:<38}  {d['reason']}")


def cmd_apply(args):
    store.require_private_cwd()
    vault.require_unlocked()
    plan = store.read_plan(PLAN, "merge", "merge")
    merges, deletes = plan["merges"], plan["deletes"]
    if not merges and not deletes:
        return print("Nothing to do.")
    live = {it["id"]: it for it in vault.items()}
    store.require_unchanged(plan, live, "merge", [
        *(m["keep_id"] for m in merges), *(d["id"] for m in merges for d in m["drop"]),
        *(d["id"] for d in deletes)])

    show(merges, deletes)
    trashing = sum(len(m["drop"]) for m in merges) + len(deletes)
    print(f"\n{count(len(merges), 'entry', 'entries')} to update, "
          f"{trashing} to move to the Bitwarden trash.")
    if not confirm.proceed(args, f"Update {len(merges)} and trash {trashing}?"):
        return

    backup = store.write_backup("merge", [live[i] for i in plan["seen"]], vault.folders(),
                                trashed_as_dead=[d["id"] for d in deletes])
    print(f"Backed up {count(len(plan['seen']), 'item')} to {backup}")
    trashed = 0
    try:
        for m in merges:
            keep = live[m["keep_id"]]
            # Every item here was checked against the plan, so this is the same
            # list the plan was made from. Keep the survivor's own URI entries
            # (and their match rules); add the rest.
            have = {(u.get("uri") or "").strip(): u for u in keep["login"].get("uris") or []}
            merged = [have.get(u, {"uri": u, "match": None})
                      for u in merged_uris(keep, [live[d["id"]] for d in m["drop"]])]
            vault.edit_item({**keep, "login": {**keep["login"], "uris": merged}})
            for d in m["drop"]:
                vault.trash_item(d["id"])
                trashed += 1
        for d in deletes:
            vault.trash_item(d["id"])
            trashed += 1
        vault.sync()
    except vault.BwError as e:
        sys.exit(f"{e}\nStopped with {trashed} of {count(trashing, 'entry', 'entries')} trashed. "
                 f"Undo with: bwtidy restore {backup}")
    print(f"{len(merges)} merged, {trashed} moved to the trash. "
          "Check with: bwtidy polish\n"
          f"Undo with: bwtidy restore {backup}")
