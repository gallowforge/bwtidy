"""Reading the URLs of a vault item. Pure functions, no I/O."""

import re
from urllib.parse import urlparse

# Second-level suffixes where the registrable domain is the third label.
MULTI_SUFFIX = {
    "co.uk", "org.uk", "ac.uk", "gov.uk", "me.uk", "net.uk", "sch.uk",
    "com.kw", "net.kw", "org.kw", "edu.kw", "gov.kw",
    "com.sa", "net.sa", "org.sa", "edu.sa", "gov.sa",
    "com.au", "net.au", "org.au", "edu.au", "gov.au",
    "co.jp", "or.jp", "ne.jp", "ac.jp", "go.jp",
    "com.br", "com.mx", "com.ar", "com.tr", "com.cn", "com.hk", "com.sg",
    "com.eg", "com.qa", "com.bh", "com.om", "com.jo", "com.lb",
    "co.in", "co.nz", "co.za", "co.kr", "co.il", "co.th", "co.id",
    "com.my", "com.ph", "com.vn", "com.pk", "com.bd",
    "org.nz", "org.il", "net.il", "gov.il",
}

# Services whose subdomains are separate accounts. Never collapsed.
KEEP_SUBDOMAIN = {
    "myshopify.com", "github.io", "herokuapp.com", "netlify.app", "vercel.app",
    "web.app", "firebaseapp.com", "pages.dev", "workers.dev", "ts.net",
    "duckdns.org", "sharepoint.com", "nabu.casa", "ui.nabu.casa",
}

IPV4 = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")
LOCAL = re.compile(r"^(localhost$|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)")
APP_ID = re.compile(r"^(android|androidapp|iosapp)://|^com\.[^/:]+$", re.I)


def uris(item):
    """The item's URI strings, in order, blanks dropped."""
    return [(u.get("uri") or "").strip()
            for u in ((item.get("login") or {}).get("uris") or [])
            if (u.get("uri") or "").strip()]


def parse(uri):
    """(host, port, path) of a web address. ("", None, "") for an app
    identifier or anything that does not parse."""
    if not uri or APP_ID.match(uri):
        return "", None, ""
    try:
        p = urlparse(uri if "://" in uri else "https://" + uri)
        host, port = (p.hostname or "").lower(), p.port
    except ValueError:              # a bad port or a broken IPv6 literal
        return "", None, ""
    return host, port, (p.path or "").strip("/")


def first(item):
    """(host, port, path) of the item's first web address."""
    for u in uris(item):
        parsed = parse(u)
        if parsed[0]:
            return parsed
    return "", None, ""


def host(item):
    return first(item)[0]


def hosts(item):
    out = []
    for u in uris(item):
        h = parse(u)[0]
        if h and h not in out:
            out.append(h)
    return out


def registrable(host):
    """login.example.co.uk -> example.co.uk. IP addresses and bare names pass through."""
    host = host.lower().strip(".")
    if not host or IPV4.match(host) or "." not in host:
        return host
    parts = host.split(".")
    for keep in sorted(KEEP_SUBDOMAIN, key=len, reverse=True):      # ui.nabu.casa before nabu.casa
        if host.endswith("." + keep):
            return ".".join(parts[-(keep.count(".") + 2):])
    if ".".join(parts[-2:]) in MULTI_SUFFIX and len(parts) >= 3:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def is_local(host):
    return bool(LOCAL.match(host))


def display(uri):
    """A URI that is safe to show: host, port and path only. A user name or
    password before the host, a query string and a fragment can all carry
    secrets, so they are never printed."""
    host, port, path = parse(uri)
    if not host:
        return "(app or other identifier)"
    shown = host + (f":{port}" if port else "") + (f"/{path}" if path else "")
    return shown[:60]
