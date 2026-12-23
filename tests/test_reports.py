"""The three read-only reports: audit, dupes, dead."""
import os
import unittest

from helpers import Sandbox, sample_secrets


class Audit(Sandbox):
    def setUp(self):
        super().setUp()
        self.out = self.bwtidy("audit")

    def test_reused_passwords_are_grouped(self):
        self.assertIn("REUSED PASSWORDS (3 passwords shared across 6 entries)", self.out)
        rows = "\n".join(self.out.split("REUSED PASSWORDS", 1)[1].split("\n\n")[0].splitlines())
        for name in ("github.com", "GitHub (copy)", "PayPal", "Old Forum", "Amazon", "Reddit"):
            self.assertIn(name, rows)

    def test_a_group_with_a_critical_account_is_marked(self):
        line = next(x for x in self.out.splitlines() if "group 2" in x)
        self.assertIn("PayPal", line)
        self.assertIn("critical account", line)
        self.assertEqual(self.out.count("critical account"), 1)

    def test_weak_passwords(self):
        self.assertIn("WEAK PASSWORDS (5)", self.out)
        self.assertIn(" 8 chars, 2 classes  PayPal", self.out)
        self.assertIn("19 chars, 2 classes  Laptop recovery key", self.out)
        self.assertNotIn("Steam", self.out)          # 16 characters, four classes

    def test_critical_accounts_without_a_second_factor(self):
        block = self.out.split("NO SECOND FACTOR ON A CRITICAL ACCOUNT (2)")[1].split("\n\n")[0]
        self.assertIn("Personal mail", block)
        self.assertIn("PayPal", block)

    def test_logins_without_a_website(self):
        block = self.out.split("NO WEBSITE SET, AUTOFILL CANNOT WORK (2)")[1].split("\n\n")[0]
        self.assertIn("Laptop recovery key", block)
        self.assertIn("Corner Shop", block)

    def test_stale_entries_show_the_date_they_were_last_changed(self):
        self.assertIn("NOT CHANGED IN 3+ YEARS (1)\n  2019-03-02  Old Forum", self.out)

    def test_totals(self):
        self.assertIn("16 items scanned, 15 with a password, in 3 folders.", self.out)
        self.assertIn("13 flagged. Nothing was changed, and no password was printed.", self.out)

    def test_never_prints_a_password_totp_seed_or_note(self):
        for secret in sample_secrets():
            self.assertNotIn(secret, self.out)

    def test_reads_only(self):
        self.assertEqual(self.writes(), [])
        self.assertEqual(sorted(os.listdir(self.dir)), ["bw-calls.log", "vault.json"])

    def test_critical_folders_can_be_named_in_the_config(self):
        with open(self.path("mine.json"), "w") as f:
            f.write('{"critical_folders": ["Misc"]}')
        env = dict(self.env, BWTIDY_CONFIG=self.path("mine.json"))
        self.edit_vault(lambda s: s["items"][6].update(folderId=s["folders"][2]["id"]))  # Steam
        out = self.bwtidy("audit", env=env)
        self.assertIn("NO SECOND FACTOR ON A CRITICAL ACCOUNT (1)\n  Steam", out)

    def test_says_so_when_no_critical_folder_exists(self):
        self.edit_vault(lambda s: [f.update(name="Other " + f["name"]) for f in s["folders"]])
        out = self.bwtidy("audit")
        self.assertIn("Second factors were not checked: no folder here is named", out)
        self.assertIn("critical_folders", out)

    def test_a_clean_vault_reports_nothing(self):
        def keep_one(state):
            state["items"] = [i for i in state["items"] if i["name"] == "Steam"]
            state["items"][0]["login"]["totp"] = "JBSWY3DPEHPK3PXP"
        self.edit_vault(keep_one)
        self.assertIn("Nothing flagged.", self.bwtidy("audit"))


class Dupes(Sandbox):
    def test_tiers(self):
        out = self.bwtidy("dupes")
        exact, same_site = out.split("SAME SITE, SAME USER, DIFFERENT PASSWORD")
        self.assertIn("SAME SITE, SAME USER, SAME PASSWORD", exact)
        self.assertIn("github.com  [alex@example.com]", exact)
        self.assertIn("GitHub (copy)", exact)
        self.assertIn("amazon.com  [alex@example.com]", same_site)
        self.assertIn("Amazon (old)", same_site)
        self.assertIn("15 logins scanned. 2 entries would go", out)
        self.assertEqual(self.writes(), [])

    def test_subdomains_and_plus_tags_are_the_same_account(self):
        def add(state):
            twin = dict(state["items"][2], id="twin", name="PayPal (app)")
            twin["login"] = dict(twin["login"], username="Alex+pay@Example.com",
                                 uris=[{"uri": "https://login.paypal.com/signin", "match": None}])
            state["items"].append(twin)
        self.edit_vault(add)
        out = self.bwtidy("dupes")
        self.assertIn("paypal.com  [alex@example.com]", out)
        self.assertIn("PayPal (app)", out)

    def test_same_name_tier(self):
        def add(state):
            twin = dict(state["items"][6], id="twin", name="steam (old)")
            twin["login"] = dict(twin["login"], username="other", uris=[])
            state["items"].append(twin)
        self.edit_vault(add)
        out = self.bwtidy("dupes")
        self.assertIn("SAME NAME, DIFFERENT OR MISSING SITE", out)
        self.assertIn("steam (old)", out)


class Dead(Sandbox):
    def test_checklist_ranks_by_evidence(self):
        before = self.snapshot()
        out = self.bwtidy("dead")
        md = self.read("cleanup.md")
        self.assertIn("16 items, 5 flagged, written to cleanup.md", out)
        self.assertIn('**GitHub (copy)**: exact duplicate of "github.com"', md)
        self.assertIn("**Old Webhost**: moved to a new hosting provider", md)
        self.assertIn("**NAS (old port)**: port 8447 is no longer served on home.arpa", md)
        self.assertIn("**Old Forum**: not changed since 2019-03-02", md)
        self.assertIn("**Router admin**: local address", md)
        self.assertLess(md.index("## A."), md.index("## C."))
        self.assertLess(md.index("## C."), md.index("## D."))
        self.assertLess(md.index("## D."), md.index("## E."))
        self.assertNotIn("## B.", md)                # no DNS check was asked for
        self.assertEqual(before, self.snapshot())
        self.assertEqual(self.writes(), [])

    def test_checklist_holds_no_secret(self):
        self.bwtidy("dead")
        md = self.read("cleanup.md")
        for secret in sample_secrets():
            self.assertNotIn(secret, md)

    def test_without_a_config_only_generic_evidence_is_used(self):
        env = dict(self.env, BWTIDY_CONFIG=self.path("none.json"))
        self.assertIn("16 items, 3 flagged", self.bwtidy("dead", env=env))
        self.assertNotIn("## C.", self.read("cleanup.md"))

    def test_a_config_value_of_the_wrong_kind_is_refused(self):
        with open(self.path("bad.json"), "w") as f:
            f.write('{"dead_domains": "example.com"}')
        env = dict(self.env, BWTIDY_CONFIG=self.path("bad.json"))
        self.assertIn("dead_domains must be a list.", self.bwtidy("dead", ok=False, env=env))

    def test_unknown_config_key_is_refused(self):
        with open(self.path("bad.json"), "w") as f:
            f.write('{"dead_domain": ["example.com"]}')
        env = dict(self.env, BWTIDY_CONFIG=self.path("bad.json"))
        self.assertIn("unknown key(s): dead_domain", self.bwtidy("dead", ok=False, env=env))


if __name__ == "__main__":
    unittest.main()
