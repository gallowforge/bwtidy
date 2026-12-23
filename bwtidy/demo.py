"""
bwtidy --demo: every command, on an invented vault.

    python3 bwtidy.py --demo audit

With --demo, bwtidy never runs the real `bw`. It runs the fake client in
tests/bin against ./demo-vault.json, a copy of examples/sample-vault.json made
on first use, and answers the model steps with the keyword rules in
tests/fake_lmstudio.py on a loopback port. Delete demo-vault.json to start
again. It needs a checkout of the repository, because that is where the fake
client and the sample vault are.
"""

import os
import sys

from . import store, vault

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAKE_BW = os.path.join(ROOT, "tests", "bin", "bw")
SAMPLE = os.path.join(ROOT, "examples", "sample-vault.json")
EXAMPLE_CONFIG = os.path.join(ROOT, "examples", "bwtidy.example.json")
VAULT = "demo-vault.json"


def enable(needs_model):
    if not (os.path.exists(FAKE_BW) and os.path.exists(SAMPLE)):
        sys.exit("--demo needs a checkout of the repository: "
                 "git clone https://github.com/gallowforge/bwtidy")
    store.require_private_cwd()
    if not os.path.exists(VAULT):
        with open(SAMPLE, encoding="utf-8") as f:
            store.write_private(VAULT, f.read())
    vault.COMMAND = [sys.executable, FAKE_BW]
    os.environ["BW_FAKE_VAULT"] = os.path.abspath(VAULT)
    os.environ["BW_SESSION"] = "demo-session"
    if not os.path.exists("bwtidy.json"):
        os.environ.setdefault("BWTIDY_CONFIG", EXAMPLE_CONFIG)
    if needs_model:
        sys.path.insert(0, os.path.join(ROOT, "tests"))
        import fake_lmstudio
        _, url = fake_lmstudio.start()
        os.environ["BWTIDY_MODEL_URL"] = url
        for name in ("BWTIDY_MODEL", "LMSTUDIO_MODEL"):
            os.environ.pop(name, None)
    print(f"demo: invented vault in ./{VAULT}, fake bw. No real vault is touched.",
          file=sys.stderr)

