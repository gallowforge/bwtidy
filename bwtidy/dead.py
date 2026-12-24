"""
bwtidy dead: a deletion checklist. It deletes nothing.

Ranks entries by how strong the evidence is that they are dead and writes
cleanup.md with the reason beside each one. You tick through it in the
Bitwarden app.

--dns does one DNS lookup for every unique domain in the vault. Those queries
leave the machine through your resolver. Leave it off if you would rather not
show anyone that list.
"""

import datetime as dt
import hashlib
import socket
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from . import config, store, urls, vault
from .text import count, parse_date

STALE_YEARS = 3
OUT = "cleanup.md"

NAMES = {
    "A": "Exact duplicates: same site, same login, same password",
    "B": "Domain no longer resolves",
    "C": "Services you have moved off",
    "D": f"Untouched for {STALE_YEARS}+ years",
    "E": "Local addresses: check these are still real machines",
}
ADVICE = {
    "A": "Safe to delete the listed copy. The original stays.",
    "B": "A strong signal, but check: a domain can fail to resolve for other reasons.",
    "C": "Matched `decommissioned` or the private-host ports in bwtidy.json. "
         "Skip anything still in use.",
    "D": "Age alone proves nothing. Skim for accounts you have really abandoned.",
    "E": "Not necessarily dead, only unreachable from anywhere else.",
}


def resolves(hosts):
    """{host: True/False}. The one place bwtidy itself uses the network, and
    only when --dns is given."""
    def check(h):
        try:
            socket.getaddrinfo(h, None)
            return h, True
        except (OSError, UnicodeError):
            return h, False
    with ThreadPoolExecutor(max_workers=20) as pool:
        return dict(pool.map(check, sorted(hosts)))


def moved_off(item, decommissioned):
    """Why the configuration says this service is gone, or None. A key counts
    when it is part of the entry's name or of a host, in any letter case. The
    path and the query of a URL do not count, and neither does a blank key."""
    places = [item["name"].lower(), *urls.hosts(item)]
    for key, why in decommissioned.items():
        part = key.strip().lower()
        if part and any(part in place for place in places):
            return why
    return None


def evidence(items, cfg, now, alive=None):
    """({item id: tier letter}, {item id: [reasons]}). Pure."""
    false_positives = {d.lower() for d in cfg["dns_false_positives"]}
    suffix = (cfg["private_host"].get("suffix") or "").lower().lstrip(".")
    live_ports = set(cfg["private_host"].get("live_ports") or [])
    tier, reasons = {}, defaultdict(list)

    def flag(it, t, why):
        reasons[it["id"]].append(why)
        if it["id"] not in tier or t < tier[it["id"]]:
            tier[it["id"]] = t

    # A: same host, port, user and password
    seen = defaultdict(list)
    for it in items:
        login = it.get("login") or {}
        if not login.get("password"):
            continue
        host, port, _ = urls.first(it)
        user = (login.get("username") or "").lower()
        if host or user:
            digest = hashlib.sha256(login["password"].encode()).hexdigest()
            seen[(host, port, user, digest)].append(it)
    for group in seen.values():
        for extra in group[1:]:
            flag(extra, "A", f"exact duplicate of \"{group[0]['name']}\"")

    for it in items:
        host, port, _ = urls.first(it)
        why = moved_off(it, cfg["decommissioned"])
        if why is not None:
            flag(it, "C", why)
        if (suffix and (host == suffix or host.endswith("." + suffix))
                and port and port not in live_ports):
            flag(it, "C", f"port {port} is no longer served on {suffix}")
        changed = parse_date(it.get("revisionDate"))
        if changed and (now - changed).days / 365.25 >= STALE_YEARS:
            flag(it, "D", f"not changed since {changed:%Y-%m-%d}")
        if host and urls.is_local(host):
            flag(it, "E", "local address, only valid on that network")
        if alive is not None and alive.get(host) is False and host not in false_positives:
            flag(it, "B", f"{host} does not resolve")
    return tier, reasons


def checklist(items, folders, tier, reasons, now):
    by_id = {it["id"]: it for it in items}
    grouped = defaultdict(list)
    for i, t in tier.items():
        grouped[t].append(i)
    lines = ["# Vault cleanup checklist", "",
             f"{count(len(items), 'item')} scanned, {len(tier)} flagged. "
             f"Generated {now:%Y-%m-%d %H:%M} UTC.", "",
             "Nothing has been deleted. Work from the top: tier A is the most certain.", ""]
    for t in "ABCDE":
        if not grouped.get(t):
            continue
        lines += [f"## {t}. {NAMES[t]} ({len(grouped[t])})", "", f"*{ADVICE[t]}*", ""]
        for i in sorted(grouped[t], key=lambda x: by_id[x]["name"].lower()):
            it = by_id[i]
            host, port, _ = urls.first(it)
            where = (host + (f":{port}" if port else "")) or "no url"
            folder = folders.get(it.get("folderId"), "no folder")
            lines.append(f"- [ ] **{it['name']}**: {'; '.join(reasons[i])}  ")
            lines.append(f"      `{where}`, {folder}")
        lines.append("")
    lines += ["## Not flagged", "",
              f"{count(len(items) - len(tier), 'entry', 'entries')} showed no evidence of "
              "being dead. That does not mean you want them, only that no tool can tell.", ""]
    return "\n".join(lines), grouped


def run(args):
    store.require_private_cwd()
    vault.require_unlocked()
    cfg = config.load()
    items, folders = vault.items(), vault.folders()
    now = dt.datetime.now(dt.UTC)

    alive = None
    if args.dns:
        hosts = {urls.host(it) for it in items} - {""}
        hosts = {h for h in hosts if not urls.is_local(h)}
        print(f"Resolving {count(len(hosts), 'domain')} through your DNS resolver ...")
        alive = resolves(hosts)

    tier, reasons = evidence(items, cfg, now, alive)
    text, grouped = checklist(items, folders, tier, reasons, now)
    store.write_private(OUT, text)

    print(f"{count(len(items), 'item')}, {len(tier)} flagged, written to {OUT}\n")
    for t in "ABCDE":
        if grouped.get(t):
            print(f"  {t}  {len(grouped[t]):>3}  {NAMES[t]}")
    if not args.dns:
        print("\nNo DNS check was made. Add --dns to also test for dead domains.")
    print(f"\nNothing was deleted. Open {OUT} and work through it in the app.")
