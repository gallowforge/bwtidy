"""
bwtidy folders: sort the vault into folders with a local model.

    bwtidy folders plan      ask the model, write plan.json and fingerprint.json
    bwtidy folders apply     move the items as planned
    bwtidy folders verify    prove every credential is byte-identical
    bwtidy folders revert    move every planned item back

The model sees each item's id, name, username and hostname, nothing else, and
its reply must name one of the folders below for every id it was given.
"""

import datetime as dt
import hashlib
import json
import sys

from . import config, confirm, model, store, urls, vault
from .text import count, left_alone

BATCH = 35
PLAN = "plan.json"
FINGERPRINT = "fingerprint.json"

FOLDERS = [
    "Financial", "Email", "Social", "Shopping", "Work", "Development",
    "Infrastructure", "Entertainment", "Government & Utilities", "Health",
    "Education", "Travel", "Gaming", "AI & SaaS Tools", "Archive", "Uncategorized",
]

SYSTEM_PROMPT = """You are a precise data classifier. You assign vault entries to folders.

RULES - follow exactly:
1. You MUST assign every entry you are given. Never skip one.
2. You MUST return the exact `id` string you were given, character for character.
3. The `folder` value MUST be copied verbatim from the ALLOWED FOLDERS list.
4. Judge from the entry's name, username, and hostname. The hostname is the strongest signal.
5. If an entry does not clearly belong anywhere, assign "Uncategorized". Guessing wrongly is worse.
6. Banks, cards, payment processors, brokerages, crypto exchanges, insurance -> "Financial".
7. Servers, VPS, routers, DNS, registrars, NAS, hypervisors, self-hosted services -> "Infrastructure".
8. Code hosting, package registries, CI, developer APIs -> "Development".
9. Output JSON only. No prose, no explanation, no markdown fences.
"""

USER_TEMPLATE = """ALLOWED FOLDERS (choose one, verbatim):
{folders}

ENTRIES:
{entries}

Return a JSON object: {{"assignments": [{{"id": "<exact id>", "folder": "<exact folder>"}}, ...]}}
Return exactly {n} assignments - one per entry, in the same order."""



def allowed_folders():
    """The folders the model may choose from: yours from bwtidy.json if you
    listed any, else the sixteen above. Uncategorized is always one of them."""
    listed = [str(f) for f in config.load()["folders"] if str(f).strip()]
    return list(dict.fromkeys([*(listed or FOLDERS), "Uncategorized"]))


def schema(allowed):
    return {
        "type": "object",
        "properties": {"assignments": {"type": "array", "items": {
            "type": "object",
            "properties": {"id": {"type": "string"},
                           "folder": {"type": "string", "enum": allowed}},
            "required": ["id", "folder"], "additionalProperties": False}}},
        "required": ["assignments"], "additionalProperties": False,
    }

# Everything that makes an item a credential. `verify` hashes exactly these.
SENSITIVE_KEYS = {"login", "notes", "fields", "card", "identity", "passwordHistory",
                  "attachments", "sshKey"}


def slim(item):
    """The four fields the model is allowed to see."""
    hosts = [h.removeprefix("www.") for h in urls.hosts(item)]
    return {"id": item["id"],
            "name": (item.get("name") or "").strip()[:80],
            "username": ((item.get("login") or {}).get("username") or "").strip()[:60],
            "hostname": ", ".join(dict.fromkeys(hosts))[:120]}


def classify(batch, allowed, system=SYSTEM_PROMPT):
    entries = "\n".join(
        f'{i + 1}. id={e["id"]} | name={e["name"]!r} | user={e["username"]!r} '
        f'| host={e["hostname"]!r}' for i, e in enumerate(batch))
    reply = model.ask("assignments", schema(allowed), system, USER_TEMPLATE.format(
        folders="\n".join(f"- {f}" for f in allowed), entries=entries, n=len(batch)))
    return reply["assignments"]


def classify_validated(batch, allowed, retries=3):
    """{id: folder} for every entry of the batch. A reply that skips an id or
    invents a folder is retried, then the batch is halved, and an entry the
    model still cannot place goes to Uncategorized."""
    want = {e["id"] for e in batch}
    for attempt in range(1, retries + 1):
        try:
            got = classify(batch, allowed)
            mapping = {a["id"]: a["folder"] for a in got
                       if a["id"] in want and a["folder"] in allowed}
        except Exception as e:      # the model's reply is untrusted input
            print(f"    batch failed ({type(e).__name__}), try {attempt} of {retries}",
                  file=sys.stderr)
            continue
        if set(mapping) == want:
            return mapping
        print(f"    reply covered {len(mapping)} of {len(want)}, try {attempt} of {retries}",
              file=sys.stderr)
    if len(batch) > 1:
        mid = len(batch) // 2
        return {**classify_validated(batch[:mid], allowed, retries),
                **classify_validated(batch[mid:], allowed, retries)}
    return {batch[0]["id"]: "Uncategorized"}


def secret_fingerprint(salt, items):
    out = {}
    for it in items:
        blob = json.dumps({k: v for k, v in it.items() if k in SENSITIVE_KEYS},
                          sort_keys=True, ensure_ascii=False)
        out[it["id"]] = hashlib.sha256((salt + blob).encode()).hexdigest()
    return out


def cmd_plan(args):
    store.require_private_cwd()
    model.require_model()
    vault.require_unlocked()
    everything, current = vault.items(), vault.folders()
    items, allowed = vault.mine(everything), allowed_folders()
    print(f"model: {model.model_id()}\nitems: {len(items)}")

    slims, assigned = [slim(i) for i in items], {}
    for i in range(0, len(slims), BATCH):
        chunk = slims[i:i + BATCH]
        print(f"  classifying {i + 1}-{i + len(chunk)} of {len(slims)}")
        assigned.update(classify_validated(chunk, allowed))
    if set(assigned) != {i["id"] for i in items}:
        sys.exit("The model's answers do not cover the vault. Nothing was written.")

    moves = [{"id": it["id"], "name": it["name"],
              "from": current.get(it.get("folderId"), "(none)"),
              "to": assigned[it["id"]]}
             for it in items
             if current.get(it.get("folderId"), "(none)") != assigned[it["id"]]]
    moving = {m["id"] for m in moves}
    salt = store.new_salt()
    store.write_json(PLAN, {
        "kind": "folders",
        "created": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "salt": salt,
        "seen": store.seen(salt, [it for it in items if it["id"] in moving]),
        "moves": moves})
    store.write_json(FINGERPRINT, {"salt": salt,
                                   "items": secret_fingerprint(salt, everything)})

    counts = {}
    for m in moves:
        counts[m["to"]] = counts.get(m["to"], 0) + 1
    print(f"\n{len(moves)} of {count(len(items), 'item')} would move:")
    for k in sorted(counts, key=lambda x: -counts[x]):
        print(f"  {counts[k]:>4}  {k}")
    print(f"\nNothing was changed. Read {PLAN}, then: bwtidy folders apply --dry-run")


def cmd_apply(args):
    store.require_private_cwd()
    vault.require_unlocked()
    plan = store.read_plan(PLAN, "folders", "folders")
    moves = plan["moves"]
    if not moves:
        return print("Nothing to do.")
    live, existing = {it["id"]: it for it in vault.items()}, vault.folders()
    store.require_unchanged(plan, live, "folders", [m["id"] for m in moves])

    by_name = {name: fid for fid, name in existing.items()}
    new = sorted({m["to"] for m in moves} - set(by_name))
    for name in new:
        print(f"  create folder: {name}")
    for m in moves:
        print(f"  {m['name'][:38]:<38}  {m['from']} -> {m['to']}")
    print(f"\n{count(len(moves), 'item')} to move, {count(len(new), 'folder')} to create.")
    if not confirm.proceed(args, f"Move {count(len(moves), 'item')}?"):
        return

    backup = store.write_backup("folders", [live[m["id"]] for m in moves], existing)
    print(f"Backed up {count(len(moves), 'item')} to {backup}")
    done = 0
    try:
        for name in new:
            by_name[name] = vault.create_folder(name)
        for m in moves:
            vault.edit_item({**live[m["id"]], "folderId": by_name[m["to"]]})
            done += 1
        vault.sync()
    except vault.BwError as e:
        sys.exit(f"{e}\nStopped after {done} of {count(len(moves), 'move')}. "
                 f"Undo with: bwtidy restore {backup}")
    print(f"Moved {count(done, 'item')}. Now run: bwtidy folders verify")


def cmd_revert(args):
    store.require_private_cwd()
    vault.require_unlocked()
    plan = store.read_plan(PLAN, "folders", "folders")
    live, existing = {it["id"]: it for it in vault.items()}, vault.folders()
    by_name = {name: fid for fid, name in existing.items()}

    back, skipped = [], []
    for m in plan["moves"]:
        item = live.get(m["id"])
        if not item:
            skipped.append("no longer in the vault")
            continue
        if m["to"] not in by_name or item.get("folderId") != by_name[m["to"]]:
            now = existing.get(item.get("folderId"), "(none)")
            skipped.append("already in the old folder" if now == m["from"]
                           else "moved again since apply")
            continue
        back.append(m)
        print(f"  {m['name'][:38]:<38}  {m['to']} -> {m['from']}")
    print(f"\n{count(len(back), 'item')} to move back{left_alone(skipped)}")
    if not back or not confirm.proceed(args, f"Move {count(len(back), 'item')} back?"):
        return

    backup = store.write_backup("folders-revert", [live[m["id"]] for m in back], existing)
    done = 0
    try:
        for m in back:
            if m["from"] == "(none)":
                target = None
            else:
                if m["from"] not in by_name:
                    by_name[m["from"]] = vault.create_folder(m["from"])
                target = by_name[m["from"]]
            vault.edit_item({**live[m["id"]], "folderId": target})
            done += 1
        vault.sync()
    except vault.BwError as e:
        sys.exit(f"{e}\nStopped after {done} of {len(back)}. "
                 f"Undo with: bwtidy restore {backup}")
    print(f"Moved {count(done, 'item')} back. Folders that apply created are left in place.")


def cmd_verify(args):
    store.require_private_cwd()
    vault.require_unlocked()
    saved = store.read_json(FINGERPRINT, f"No {FINGERPRINT} here. Run: bwtidy folders plan")
    before = saved["items"]
    after = secret_fingerprint(saved["salt"], vault.items())
    missing = set(before) - set(after)
    changed = [i for i in before if i in after and before[i] != after[i]]
    if missing:
        print(f"FAIL: {count(len(missing), 'item')} missing from the vault")
    if changed:
        print(f"FAIL: altered credentials in {count(len(changed), 'item')}")
    if not missing and not changed:
        print(f"PASS: {'all ' if len(before) != 1 else ''}{count(len(before), 'item')} present, "
              "every credential byte-identical.")
    return 1 if (missing or changed) else 0
