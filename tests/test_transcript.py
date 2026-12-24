"""
Everything bwtidy prints and writes, word for word.

The other suites look for the line that matters to them. This one compares the
whole output of a command, and cleanup.md, with tests/expected/*.txt: one pass
through every command on the sample vault, a vault that is large enough for
every list to be cut short, applies that `bw` stops half-way, and commands
with nothing to do. After a deliberate change to the wording, write the files
again and read the diff:

    python3 tests/test_transcript.py --write
"""
import datetime as dt
import json
import os
import re
import sys
import unittest

from helpers import FULL_PASS, HERE, Sandbox

EXPECTED = os.path.join(HERE, "expected")
WRITE = "--write" in sys.argv


def settled(text):
    """The text without the time of the run."""
    text = re.sub(r"\d{8}-\d{6}(-\d+)?", "<stamp>", text)
    return re.sub(r"Generated \d{4}-\d\d-\d\d \d\d:\d\d UTC", "Generated <time> UTC", text)


class Transcript(Sandbox):
    maxDiff = None

    def setUp(self):
        super().setUp()
        # Ages are counted from today, so every date but the oldest one moves along.
        then = dt.datetime.now(dt.UTC) - dt.timedelta(days=100, hours=1)
        self.recent = f"{then:%Y-%m-%dT%H:%M:%SZ}"

        def redate(state):
            for item in state["items"]:
                if item["name"] != "Old Forum":
                    item.update(revisionDate=self.recent, creationDate=self.recent)
        self.edit_vault(redate)
        self.got = []

    def step(self, *step, note="", **options):
        """Run one command and keep what it printed."""
        out = self.bwtidy(*step, **options)
        self.got += [f"$ bwtidy {' '.join(step)}{note and '   # ' + note}\n", out, "\n"]
        if step[0] == "dead":
            self.got += ["--- cleanup.md\n", self.read("cleanup.md"), "\n"]

    def compare(self, name):
        got = settled("".join(self.got))
        path = os.path.join(EXPECTED, name)
        if WRITE:
            with open(path, "w", encoding="utf-8") as f:
                f.write(got)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(got, f.read())

    def test_one_pass_through_every_command(self):
        for step in FULL_PASS:
            self.step(*step)
        self.compare("one-pass.txt")

    def item(self, n, name, uris=(), user="alex@example.com", password=None, **extra):
        return {"object": "item", "id": f"0b5e7a10-0000-4000-8000-{n:012}", "type": 1,
                "name": name, "folderId": None, "notes": None, "fields": [],
                "creationDate": self.recent, "revisionDate": self.recent,
                "login": {"username": user, "password": password or f"Invented-Pass-{n:03}!",
                          "totp": None, "uris": [{"uri": u, "match": None} for u in uris]},
                **extra}

    def crowd(self, state):
        """78 items: enough for every list to reach the length it is cut at."""
        many = [self.item(n, f"Site {n:02}.com", [f"https://site{n:02}.example"],
                          revisionDate=f"2019-01-{n % 28 + 1:02}T00:00:00.000Z" if n <= 42
                          else self.recent) for n in range(1, 48)]
        no_url = [self.item(n, f"Device {n}", user=f"device{n}") for n in range(50, 62)]
        odd = [self.item(n, f"Broken address {n}", [f"https://example.com:port{n}"],
                         user=f"broken{n}") for n in range(70, 80)]
        # Three on one site with one password, two more with another, and two that share a name.
        shop = [self.item(80 + n, name, [uri, f"https://shop.example/{n}", "https://a.example"],
                          password=password)
                for n, (name, uri, password) in enumerate((
                    ("Shop", "https://shop.example", "Same-Pass-1234!"),
                    ("Shop", "https://www.shop.example/a", "Same-Pass-1234!"),
                    ("Shop (2)", "https://id.shop.example", "Same-Pass-1234!")))]
        club = [self.item(90, "Club", ["https://club.example"], password="One-Pass-1234!"),
                self.item(91, "Club", ["https://www.club.example"], password="Two-Pass-1234!"),
                self.item(92, "Tennis", ["https://tennis.example"], user=None),
                self.item(93, "tennis (old)", user="sam")]
        shop[1]["login"]["totp"] = "GEZDGNBVGY3TQOJQ"
        shop[2]["notes"] = "recovery codes"
        state["items"] = [*many, *no_url, *odd, *shop, *club]

    def test_a_vault_that_is_too_large_for_the_lists(self):
        self.edit_vault(self.crowd)
        for step in (("audit",), ("dupes",), ("dead",), ("merge", "plan"), ("polish",),
                     ("folders", "plan"), ("folders", "apply", "--yes"), ("final", "plan"),
                     ("rename", "plan")):
            self.step(*step)
        plan = json.loads(self.read("rename_plan.json"))
        for r in plan["renames"][:32]:
            r["to"] += " (alex@example.com) (2"
        with open(self.path("rename_plan.json"), "w") as f:
            json.dump(plan, f)
        self.step("fix", note="32 names spoiled by hand")
        # A backup that knows more than the vault: everything it held is reported lost.
        saved = [self.item(200 + n, f"Lost {n:02}", [f"https://lost{n:02}.example/a?token=x"])
                 for n in range(13)]
        saved[0]["login"]["totp"] = "ONLY-IN-THE-BACKUP"
        saved[1]["notes"] = "ONLY-IN-THE-BACKUP"
        with open(self.path("saved.json"), "w") as f:
            json.dump({i["id"]: i for i in saved}, f)
        os.chmod(self.path("saved.json"), 0o600)
        self.step("polish", "saved.json", ok=False, note="a backup of things that are gone")
        self.assertEqual(self.code, 1)
        self.assertNotIn("ONLY-IN-THE-BACKUP", "".join(self.got))
        self.compare("crowded.txt")

    def stop(self, *step, at):
        """The same command while one `bw` call fails."""
        self.step(*step, ok=False, env=dict(self.env, BW_FAKE_FAIL=at), note=f"bw {at} fails")
        self.assertEqual(self.code, 1)

    def test_every_apply_that_is_stopped_half_way(self):
        ids = {it["name"]: it["id"] for it in self.live().values()}
        self.bwtidy("folders", "plan")
        self.stop("folders", "apply", "--yes", at="create folder")
        self.edit_vault(lambda s: s["folders"].append({"id": "shop", "name": "Shopping"}))
        self.stop("folders", "apply", "--yes", at=f"edit item {ids['Steam']}")
        self.edit_vault(lambda s: s["items"][7].update(folderId=None))
        self.stop("folders", "revert", "--yes", at=f"edit item {ids['Amazon (old)']}")
        self.bwtidy("restore", "--yes")
        self.bwtidy("rename", "plan")
        self.stop("rename", "apply", "--yes", at=f"edit item {ids['GitHub (copy)']}")
        self.stop("rename", "revert", "--yes", at=f"edit item {ids['github.com']}")
        self.bwtidy("rename", "revert", "--yes")
        self.bwtidy("merge", "plan")
        self.stop("merge", "apply", "--yes", at="edit item")
        self.bwtidy("restore", "--yes")
        self.bwtidy("merge", "plan")
        self.stop("merge", "apply", "--yes", at=f"delete item {ids['Shut Down Store']}")
        self.step("restore", "--yes", note="undoes the half that was done")
        self.bwtidy("final", "plan")
        self.stop("final", "apply", "--yes", at="edit item")
        self.stop("final", "apply", "--yes", at="delete folder")
        self.compare("stopped.txt")

    def test_commands_with_nothing_to_do(self):
        note = self.item(1, "Door code", login=None, type=2, folderId="unc")
        self.edit_vault(lambda s: s.update(
            items=[note], folders=[{"object": "folder", "id": "unc", "name": "Uncategorized"}]))
        for step in (("audit",), ("dupes",), ("dead",), ("folders", "plan"),
                     ("folders", "apply", "--yes"), ("folders", "verify"),
                     ("folders", "revert", "--yes"), ("rename", "plan"),
                     ("rename", "apply", "--yes"), ("rename", "revert", "--yes"), ("fix",),
                     ("merge", "plan"), ("merge", "apply", "--yes"), ("polish",),
                     ("final", "plan"), ("final", "apply", "--yes")):
            self.step(*step)
        self.assertEqual(self.writes(), [])
        self.compare("nothing.txt")

    def test_one_of_a_thing_is_never_a_plural(self):
        wrong = re.compile(r"(?<![\d.])1 (?:\w+ )?(?:items|entries|names|folders|groups|renames|"
                           r"moves|logins|domains|copies|files|URLs|passwords|classes|problems)\b")
        self.assertRegex("in 1 brand groups", wrong)
        for name in os.listdir(EXPECTED):
            with open(os.path.join(EXPECTED, name)) as f:
                self.assertEqual([line for line in f if wrong.search(line)], [], name)


if __name__ == "__main__":
    unittest.main(argv=[a for a in sys.argv if a != "--write"])
