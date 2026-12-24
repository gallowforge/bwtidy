"""
bwtidy fix: repair rename_plan.json without the model.

A model sometimes disambiguates badly. This pass undoes that:
  - strips suffixes that repeat what is already in the name
  - strips truncated tails ("... (alex", "(sup.")
  - strips meaningless "(2)" numbering
  - shortens an email inside a name to its local part
then tells the entries of each brand apart again using only the details that
really differ inside that brand, and never cuts a name in the middle of a word.

It reads the vault and rewrites the plan file. It never writes to the vault.
"""

import re
from collections import defaultdict

from . import rename, store, urls, vault
from .text import count, cut

MAXLEN = rename.MAXLEN


def local(u):
    return (u or "").split("@")[0].strip()


def attrs(item, brand):
    host, port, path = urls.first(item)
    sub = rename.subdomain(host, brand)
    return {"sub": "" if sub == "www" else sub,
            "user": local((item.get("login") or {}).get("username")),
            "port": str(port) if port else "", "host": host, "path": cut(path, 15)}


def strip_mine(name, a):
    """Remove trailing brackets that only echo the item's own data, and any
    truncated tail. Keeps the model's own ones, like "(UK)"."""
    mine = {v.lower() for v in a.values() if v}
    if a["port"]:
        mine.add(f"port {a['port']}")
    while True:
        if name.count("(") > name.count(")"):       # an unclosed "(" near the end
            name = name[:name.rindex("(")].strip()
            continue
        m = re.search(r"\s*\(([^()]*)\)\s*$", name)
        if not m:
            break
        inner = m.group(1).strip()
        low = inner.lower()
        echo = (low in mine
                or re.fullmatch(r"\d+", inner)
                or re.fullmatch(r"port \d+", low)
                or ("@" in inner and local(inner).lower() in mine))
        if not echo or not name[:m.start()].strip():
            break
        name = name[:m.start()].strip()
    return re.sub(r"\s+", " ", name).strip()


def shorten_email(name):
    return re.sub(r"\(([^()@\s]+)@[^()\s]+\)", r"(\1)", name)


def malformed(name):
    return bool(len(name) >= MAXLEN or name.count("(") != name.count(")")
                or name.count("(") > 1 or re.search(r"\(\d+\)$", name) or "@" in name)


def repair(items, proposed):
    """items + {id: proposed name} -> {id: final name}, unique inside every
    brand. Whatever is added to a name, the result is at most MAXLEN long; a
    longer name that needs nothing added stays as it is. Pure."""
    final = {}
    for brand, members in rename.brand_groups(items):
        info = {it["id"]: attrs(it, brand) for it in members}
        varying = [k for k in ("sub", "user", "port")
                   if len({info[i["id"]][k] for i in members}) > 1]

        bases = {}
        for it in members:
            raw = proposed.get(it["id"], it["name"])
            bases[it["id"]] = ((shorten_email(strip_mine(raw, info[it["id"]])) or it["name"])
                               if malformed(raw) else raw)
        counts = defaultdict(int)
        for it in members:
            counts[bases[it["id"]].lower()] += 1

        used = set()
        for it in members:
            base = name = bases[it["id"]]
            if counts[base.lower()] > 1:
                a = info[it["id"]]
                parts = [f"port {a[k]}" if k == "port" else a[k] for k in varying if a[k]]
                while parts and len(f"{base} ({', '.join(parts)})") > MAXLEN:
                    parts.pop()             # drop whole parts, never half a word
                name = f"{base} ({', '.join(parts)})" if parts else base
                if not parts or name.lower() in used:
                    for extra in (a["host"], a["path"]):
                        alt = f"{base} ({extra})"
                        if extra and len(alt) <= MAXLEN and alt.lower() not in used:
                            name = alt
                            break
            n = 2
            while name.lower() in used:
                name = rename.numbered(base, n)
                n += 1
            used.add(name.lower())
            final[it["id"]] = name
    return final


def run(args):
    store.require_private_cwd()
    vault.require_unlocked()
    plan = store.read_plan(rename.PLAN, "rename", "rename")
    items = vault.mine(vault.items(), quiet=True)
    proposed = {r["id"]: r["to"] for r in plan["renames"]}
    final = repair(items, proposed)

    brand_of = {it["id"]: brand for brand, ms in rename.brand_groups(items) for it in ms}
    renames = [{"id": it["id"], "from": it["name"], "to": final[it["id"]],
                "brand": brand_of[it["id"]]}
               for it in items if final[it["id"]] != it["name"]]

    repaired = [(proposed[i], final[i]) for i in proposed if i in final and final[i] != proposed[i]]
    bad = sum(1 for name in proposed.values() if malformed(name))
    print(f"{count(len(proposed), 'rename')} in the plan, {bad} malformed. "
          f"{len(repaired)} repaired, {count(len(renames), 'rename')} in the new plan.")
    for was, now in repaired[:30]:
        print(f"  {was[:44]:<44} => {now}")
    if len(repaired) > 30:
        print(f"  ... {len(repaired) - 30} more")

    if args.dry_run:
        print("\nDry run: the plan file was not rewritten.")
        return
    rename.write_plan(items, renames)
    print(f"\nRewrote {rename.PLAN}. The vault was not touched. "
          "Next: bwtidy rename apply --dry-run")
