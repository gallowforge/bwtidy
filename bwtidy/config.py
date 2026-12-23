"""
Settings that are about your vault, not about bwtidy.

Services you have moved off, domains you have confirmed dead and items to
convert live in a local JSON file, not in the code. Copy
examples/bwtidy.example.json to ./bwtidy.json and edit it, or point
BWTIDY_CONFIG at another path. Every key is optional; unknown keys are refused.
"""

import json
import os
import sys

DEFAULTS = {
    # folders where a login without a second factor is reported by `audit`
    "critical_folders": ["Financial", "Email", "Infrastructure", "Government & Utilities"],
    # the folders `folders` may sort into; empty means the built-in sixteen
    "folders": [],
    # substring of an item's name or host -> why it is considered gone
    "decommissioned": {},
    # domains confirmed dead; the only domains `merge` will ever trash
    "dead_domains": [],
    # hosts whose plain DNS lookup fails although the service is alive
    "dns_false_positives": ["microsoftonline.com"],
    # private host suffix and the ports still served under it; entries on
    # other ports are flagged by `dead`
    "private_host": {"suffix": "", "live_ports": []},
    # exact item name -> URL to add when the login has none (`final`)
    "add_url": {},
    # exact item names that are not website logins; converted to Secure Notes
    "to_note": [],
}


def load():
    path = os.environ.get("BWTIDY_CONFIG", "bwtidy.json")
    cfg = {k: (v.copy() if isinstance(v, (dict, list)) else v)
           for k, v in DEFAULTS.items()}
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                user = json.load(f)
        except (OSError, ValueError) as e:
            sys.exit(f"Cannot read {path}: {e}")
        if not isinstance(user, dict):
            sys.exit(f"{path}: expected a JSON object.")
        unknown = set(user) - set(DEFAULTS) - {"_comment"}
        if unknown:
            sys.exit(f"{path}: unknown key(s): {', '.join(sorted(unknown))}")
        for key, value in user.items():
            if key in DEFAULTS and not isinstance(value, type(DEFAULTS[key])):
                kind = "an object" if isinstance(DEFAULTS[key], dict) else "a list"
                sys.exit(f"{path}: {key} must be {kind}.")
        cfg.update({k: v for k, v in user.items() if k in DEFAULTS})
    return cfg
