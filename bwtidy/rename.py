"""
bwtidy rename: give every entry a clean, human name.

    bwtidy rename plan       ask the model, write rename_plan.json
    bwtidy rename apply      write the new names
    bwtidy rename revert     put every previous name back

Entries that share a brand are named together so they can be told apart.
Uniqueness inside a brand is enforced by this code, not trusted to the model:
if two entries of one brand come back with the same name, a detail that
really differs (subdomain, username, port) is appended. Only the `name` field
is ever written.
"""

import datetime as dt
import re
import sys
from collections import defaultdict

from . import confirm, model, store, urls, vault
from .text import count, cut, left_alone

TARGET = 30
PLAN = "rename_plan.json"
MAXLEN = 40

SYSTEM_PROMPT = """You rename password-manager entries. Every entry belongs to a
GROUP - all entries in a group are the same company or service.

For each entry return a clean, human-readable name.

RULES - follow exactly:
1. Return the exact `id` you were given, character for character.
2. Use the service's common name as a person would say it. "uk.accounts.contoso.com"
   -> "Contoso". "login.microsoftonline.com" -> "Microsoft". "github.com" -> "GitHub".
3. Correct capitalization to the brand's real style: "GitHub", "PayPal", "eBay",
   "YouTube", "TP-Link", "LinkedIn".
4. Strip junk: "(copy)", "(2)", "- old", "new", trailing numbers, and any URL
   fragments or domain suffixes.
5. When a group has MORE THAN ONE entry, every name in that group must be
   DIFFERENT. Tell them apart using the hint given for each entry - its purpose
   (Store, Account, Login, Support), its region, or its username.
   Example group of three Contoso entries ->
     "Contoso", "Contoso (UK)", "Contoso (Support)"
6. Maximum 40 characters. No URLs, no "http", no "www".
7. NEVER invent a fact you were not given. If you do not recognise a service,
   return a tidied version of its current name rather than a guess.
8. Output JSON only. No prose, no markdown fences.
"""

SCHEMA = {
    "type": "object",
    "properties": {"renames": {"type": "array", "items": {
        "type": "object",
        "properties": {"id": {"type": "string"}, "name": {"type": "string"}},
        "required": ["id", "name"], "additionalProperties": False}}},
    "required": ["renames"], "additionalProperties": False,
}

BAD = re.compile(r"^(untitled|new item|unnamed|no name|login|account|n/?a)$", re.I)


def brand_groups(items):
    """[(brand, [items])], largest first. The brand is the registrable domain,
    or for an entry with no web address a key made from its name."""
    groups = defaultdict(list)
    for it in items:
        host = urls.host(it)
        key = urls.registrable(host) if host else f"~{it['name'].strip().lower()[:20]}"
        groups[key].append(it)
    return sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))


def subdomain(host, brand):
    return host[:-(len(brand) + 1)] if host.endswith(brand) and len(host) > len(brand) else ""


def hint(item, brand):
    """What the model is told about one entry, beyond its current name."""
    host, port, path = urls.first(item)
    bits = []
    sub = subdomain(host, brand)
    if sub and sub != "www":
        bits.append(f"subdomain={sub}")
    if port:
        bits.append(f"port={port}")
    if path:
        bits.append(f"path={path[:25]}")
    user = ((item.get("login") or {}).get("username") or "").strip()
    if user:
        bits.append(f"user={user[:35]}")
    return ", ".join(bits) or "no extra detail"


def propose(groups):
    """Ask the model to name every entry of these brand groups. {id: name}."""
    lines, count = [], 0
    for brand, members in groups:
        count += len(members)
        lines.append(f"\nGROUP: {brand}  ({len(members)} "
                     f"entr{'y' if len(members) == 1 else 'ies'})")
        for it in members:
            lines.append(f"  id={it['id']} | current={it['name'][:50]!r} | {hint(it, brand)}")
    reply = model.ask("renames", SCHEMA, SYSTEM_PROMPT,
                      "\n".join(lines) + f"\n\nReturn exactly {count} renames.", timeout=900)
    return {r["id"]: r.get("name") for r in reply["renames"]}


def sane(new):
    """The model's proposal if it is usable as a name, else None."""
    n = re.sub(r"\s+", " ", (new or "").strip().strip('"'))
    if not n or len(n) > MAXLEN or BAD.match(n) or "://" in n:
        return None
    if n.lower().startswith(("http", "www.")):
        return None
    return n


def tidy(name):
    n = re.sub(r"\s*[\(\[]?(copy|old|new|backup|dup|duplicate|\d+)[\)\]]?\s*$",
               "", name, flags=re.I)
    return re.sub(r"\s+", " ", n).strip() or name


def disambiguator(item, brand, used, port_first=False, room=MAXLEN):
    """A detail that tells this entry apart and fits whole into `room`
    characters. When every entry of a group sits on one host the port is the
    only real signal, so it is tried first."""
    host, port, path = urls.first(item)
    user = ((item.get("login") or {}).get("username") or "").split("@")[0]
    sub = subdomain(host, brand)
    port = f"port {port}" if port else ""
    path = cut(path, 18)
    order = [port, sub, user, path, host] if port_first else [sub, user, port, path, host]
    for candidate in order:
        c = (candidate or "").strip()
        if c and len(c) <= room and c.lower() not in used:
            return c
    return ""


def numbered(base, n):
    """The name with a number, at most MAXLEN long. The name gives way, at the
    end of a word if it has one there, and never the number, or two entries with
    one long name could not be told apart."""
    tail = f" ({n})"
    room = MAXLEN - len(tail)
    return (cut(base, room) or base[:room]) + tail


def build_plan(items, proposed):
    """items + the model's proposals -> [{id, from, to, brand}], with names
    unique inside every brand. Pure."""
    renames = []
    for brand, members in brand_groups(items):
        used = set()
        hosts = {urls.first(i)[0] for i in members}
        ports = {urls.first(i)[1] for i in members}
        port_first = len(hosts) == 1 and len(ports) > 1
        for it in members:
            base = new = sane(proposed.get(it["id"])) or tidy(it["name"])
            if new.lower() in used:
                d = disambiguator(it, brand, used, port_first, MAXLEN - len(f"{base} ()"))
                new = f"{base} ({d})" if d else numbered(base, len(used) + 1)
            n = 2
            while new.lower() in used:
                new = numbered(base, n)
                n += 1
            used.add(new.lower())
            if new != it["name"]:
                renames.append({"id": it["id"], "from": it["name"], "to": new, "brand": brand})
    return renames


def write_plan(items, renames):
    touched = {r["id"] for r in renames}
    salt = store.new_salt()
    store.write_json(PLAN, {
        "kind": "rename",
        "created": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "salt": salt,
        "seen": store.seen(salt, [it for it in items if it["id"] in touched]),
        "renames": renames})


def cmd_plan(args):
    store.require_private_cwd()
    model.require_model()
    vault.require_unlocked()
    items = vault.mine(vault.items())
    groups = brand_groups(items)
    print(f"{count(len(items), 'item')} in {count(len(groups), 'brand group')}.")

    batches, current, size = [], [], 0
    for group in groups:
        if size and size + len(group[1]) > TARGET:
            batches.append(current)
            current, size = [], 0
        current.append(group)
        size += len(group[1])
    if current:
        batches.append(current)

    proposed = {}
    for n, batch in enumerate(batches, 1):
        print(f"  batch {n} of {len(batches)}: "
              f"{count(sum(len(m) for _, m in batch), 'entry', 'entries')}")
        try:
            proposed.update(propose(batch))
        except Exception as e:      # the model's reply is untrusted input
            print(f"    failed ({type(e).__name__}): the model named nothing in this batch, "
                  "so only the fixed rules apply to it",
                  file=sys.stderr)

    renames = build_plan(items, proposed)
    write_plan(items, renames)
    print(f"\n{len(renames)} of {count(len(items), 'item')} would be renamed:")
    for r in renames[:45]:
        print(f"  {r['from'][:38]:<38} -> {r['to']}")
    if len(renames) > 45:
        print(f"  ... {len(renames) - 45} more in {PLAN}")
    print(f"\nNothing was changed. Edit {PLAN} if you disagree.\n"
          "Then: bwtidy rename apply --dry-run")


def cmd_apply(args):
    store.require_private_cwd()
    vault.require_unlocked()
    plan = store.read_plan(PLAN, "rename", "rename")
    renames = plan["renames"]
    if not renames:
        return print("Nothing to rename.")
    live = {it["id"]: it for it in vault.items()}
    store.require_unchanged(plan, live, "rename", [r["id"] for r in renames])
    for r in renames:
        if not str(r["to"]).strip():
            sys.exit(f"{PLAN}: the new name for {r['from']!r} is empty. Nothing was changed.")
        print(f"  {r['from'][:38]:<38} -> {r['to']}")
    print(f"\n{count(len(renames), 'item')} to rename. Only the name field is written.")
    if not confirm.proceed(args, f"Rename {count(len(renames), 'item')}?"):
        return

    backup = store.write_backup("rename", [live[r["id"]] for r in renames], vault.folders())
    print(f"Backed up {count(len(renames), 'item')} to {backup}")
    done = 0
    try:
        for r in renames:
            vault.edit_item({**live[r["id"]], "name": r["to"]})
            done += 1
        vault.sync()
    except vault.BwError as e:
        sys.exit(f"{e}\nStopped after {done} of {len(renames)}. "
                 f"Undo with: bwtidy restore {backup}")
    print(f"Renamed {count(done, 'item')}. Undo with: bwtidy rename revert")


def cmd_revert(args):
    store.require_private_cwd()
    vault.require_unlocked()
    plan = store.read_plan(PLAN, "rename", "rename")
    live = {it["id"]: it for it in vault.items()}
    back, skipped = [], []
    for r in plan["renames"]:
        now = live[r["id"]]["name"] if r["id"] in live else None
        if now == r["to"]:
            back.append(r)
            print(f"  {r['to'][:38]:<38} -> {r['from']}")
        else:
            skipped.append("no longer in the vault" if now is None
                           else "already under the old name" if now == r["from"]
                           else "renamed again since apply")
    print(f"\n{count(len(back), 'name')} to put back{left_alone(skipped)}")
    if not back or not confirm.proceed(args, f"Put {count(len(back), 'name')} back?"):
        return

    backup = store.write_backup("rename-revert", [live[r["id"]] for r in back], vault.folders())
    done = 0
    try:
        for r in back:
            vault.edit_item({**live[r["id"]], "name": r["from"]})
            done += 1
        vault.sync()
    except vault.BwError as e:
        sys.exit(f"{e}\nStopped after {done} of {len(back)}. "
                 f"Undo with: bwtidy restore {backup}")
    print(f"Put {count(done, 'name')} back.")
