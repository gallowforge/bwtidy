"""
The reports on an export file, with no `bw` at all. The fixtures in
tests/fixtures are invented and built to the shapes Bitwarden documents; they
are not exports of anyone's vault.
"""
import os
import shutil
import unittest
import zipfile

from helpers import Sandbox, fixture


class Exports(Sandbox):
    def setUp(self):
        super().setUp()
        # No client and no session: an export needs neither.
        empty = self.path("no-programs")
        os.mkdir(empty)
        self.env = {k: v for k, v in self.env.items() if not k.startswith("BW_")}
        self.env["PATH"] = empty

    def export(self, name, mode=0o600):
        path = self.path(name)
        shutil.copy(fixture(name), path)
        os.chmod(path, mode)
        return path

    def test_individual_export_with_every_item_type(self):
        out = self.bwtidy("audit", "--export", self.export("export-individual.json"))
        self.assertIn("REUSED PASSWORDS (2 passwords shared across 4 entries)", out)
        self.assertIn("Example Bank                  Financial               critical account", out)
        self.assertIn("NO SECOND FACTOR ON A CRITICAL ACCOUNT (1)\n  Example Bank", out)
        self.assertIn("2019-03-02  Old forum", out)
        # 11 items: 7 logins (one with only a passkey), a note, a card, an identity, an SSH key.
        self.assertIn("11 items scanned, 6 with a password, in 2 folders.", out)
        for secret in ("tulip-anchor", "4111111111111111", "JBSWY3DPEHPK3PXP",
                       "invented private key"):
            self.assertNotIn(secret, out)

    def test_app_identifiers_are_not_websites(self):
        out = self.bwtidy("audit", "--export", self.export("export-individual.json"))
        block = out.split("NO WEBSITE SET, AUTOFILL CANNOT WORK (1)")[1].split("\n\n")[0]
        self.assertIn("Phone app", block)

    def test_dupes_and_dead_read_an_export_too(self):
        path = self.export("export-individual.json")
        dupes = self.bwtidy("dupes", "--export", path)
        self.assertIn("shop.example  [alex@example.com]", dupes)
        self.assertIn("Example Shop (copy)", dupes)
        self.assertIn("11 items, 1 flagged, written to cleanup.md",
                      self.bwtidy("dead", "--export", path))
        self.assertIn("**Old forum**: not changed since 2019-03-02", self.read("cleanup.md"))

    def test_the_documented_import_shape_without_dates_or_the_encrypted_key(self):
        out = self.bwtidy("audit", "--export", self.export("export-individual-documented.json"))
        self.assertIn("REUSED PASSWORDS (1 password shared across 2 entries)", out)
        self.assertIn("5 items scanned, 2 with a password, in 1 folder.", out)
        self.assertNotIn("NOT CHANGED IN", out)      # this shape carries no dates

    def test_organisation_export_uses_collections_as_folders(self):
        out = self.bwtidy("audit", "--export", self.export("export-organization.json"))
        self.assertIn("Team bank                     Financial               critical account", out)
        self.assertIn("NO SECOND FACTOR ON A CRITICAL ACCOUNT (1)\n  Team bank", out)
        self.assertIn("4 items scanned, 3 with a password, in 2 folders.", out)

    def test_an_export_other_users_can_read_gets_a_warning(self):
        out = self.bwtidy("audit", "--export", self.export("export-individual.json", 0o644))
        self.assertIn("can be read by other users (mode 644)", out)
        self.assertIn("chmod 600", out)
        quiet = self.bwtidy("audit", "--export", self.export("export-individual.json", 0o600))
        self.assertNotIn("can be read by other users", quiet)

    def test_what_is_not_read_says_so(self):
        with zipfile.ZipFile(self.path("export.zip"), "w") as z:
            z.writestr("data.json", "{}")
        for name, text in (("garbage.txt", "not json at all"), ("list.json", "[1, 2]"),
                           ("empty.json", '{"folders": []}'),
                           ("broken.json", '{"items": ["x"]}')):
            with open(self.path(name), "w") as f:
                f.write(text)
        cases = {
            self.export("export-encrypted-account.json"):
                "is an encrypted export (account restricted). bwtidy cannot read it.",
            self.export("export-encrypted-password.json"):
                "is an encrypted export (password protected). bwtidy cannot read it.",
            self.export("export-individual.csv"):
                "is a .csv export. bwtidy reads the .json export",
            self.path("export.zip"): "is a .zip export. Unzip it",
            self.path("garbage.txt"): "is not JSON",
            self.path("list.json"): "is JSON but not a Bitwarden export",
            self.path("empty.json"): 'has no "items" list',
            self.path("broken.json"): "item 1 is not an object",
            self.path("missing.json"): "Cannot read",
        }
        for path, message in cases.items():
            with self.subTest(path=os.path.basename(path)):
                out = self.bwtidy("audit", "--export", path, ok=False)
                self.assertIn(message, out)
                self.assertNotIn("Traceback", out)

    def test_an_export_cannot_be_changed(self):
        out = self.bwtidy("merge", "plan", "--export", self.export("export-individual.json"),
                          ok=False)
        self.assertIn("unrecognized arguments: --export", out)

    def test_unknown_item_types_and_odd_values_do_not_stop_the_report(self):
        with open(self.path("odd.json"), "w") as f:
            f.write('{"items": [{"type": 9, "name": "From the future"},'
                    ' {"type": "1", "name": null, "login": {"password": 12345678,'
                    '  "uris": ["https://x.example.com", {"uri": null},'
                    '           {"uri": "https://[broken"}, {"uri": "https://y.example.com:port"}]}},'
                    ' {"type": 1, "name": "Trashed", "deletedDate": "2026-01-01T00:00:00Z",'
                    '  "login": {"password": "12345678"}}]}')
        os.chmod(self.path("odd.json"), 0o600)
        out = self.bwtidy("audit", "--export", self.path("odd.json"))
        self.assertIn("1 item(s) have a type this version does not know", out)
        self.assertIn("(no name)", out)
        self.assertIn("2 items scanned, 1 with a password, in 0 folders.", out)


if __name__ == "__main__":
    unittest.main()
