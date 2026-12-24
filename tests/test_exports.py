"""
The reports on an export file, with no `bw` at all. The fixtures in
tests/fixtures are invented and built to the shapes Bitwarden documents; they
are not exports of anyone's vault.
"""
import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
import zipfile

from helpers import Sandbox, fixture

from bwtidy import export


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


class Reading(unittest.TestCase):
    """What export.load makes of a file, value by value."""

    def setUp(self):
        folder = tempfile.mkdtemp(prefix="bwtidy-export-")
        self.addCleanup(shutil.rmtree, folder)
        self.path = os.path.join(folder, "export.json")

    def load(self, data, mode=0o600):
        """(what load returned or said on exit, the notes on stderr)."""
        with open(self.path, "wb") as f:
            f.write(data if isinstance(data, bytes) else json.dumps(data).encode())
        os.chmod(self.path, mode)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            try:
                got = export.load(self.path)
            except SystemExit as e:
                got = e.code
        return got, err.getvalue()

    def test_what_is_missing_is_filled_in_and_nothing_else_changes(self):
        full = {"id": "1", "type": 1, "name": "Café", "folderId": "f", "collectionIds": ["c"],
                "login": {"username": "alex", "password": "pw", "totp": None, "extra": 1,
                          "uris": [{"uri": "https://example.com", "match": 3}]}}
        (items, folders), notes = self.load({"items": [
            full, {}, {"type": "2", "collectionIds": "c", "login": "?"},
            {"type": "card", "name": 7, "id": 7, "login": {"username": 1, "password": 2,
                                                           "totp": 3, "uris": ["a.example"]}},
            {"type": 1, "login": {}}]})
        self.assertEqual(folders, {})
        self.assertEqual(items, [
            full,
            {"id": "export-item-2", "name": "(no name)", "type": 0, "collectionIds": [],
             "login": None},
            {"id": "export-item-3", "name": "(no name)", "type": 2, "collectionIds": ["c"],
             "login": None},
            {"id": "7", "name": "7", "type": 0, "collectionIds": [],
             "login": {"username": "1", "password": "2", "totp": "3",
                       "uris": [{"uri": "a.example"}]}},
            {"id": "export-item-5", "name": "(no name)", "type": 1, "collectionIds": [],
             "login": {"uris": []}}])
        self.assertEqual(notes, "note: 2 item(s) have a type this version does not know. "
                                "They are counted and listed by name only.\n")

    def test_a_deleted_item_is_left_out_and_the_next_one_is_read(self):
        (items, _), notes = self.load({"items": [{"type": 1, "deletedDate": "2026-01-01"},
                                                 {"type": 5, "name": "key"}]})
        self.assertEqual([(i["id"], i["name"]) for i in items], [("export-item-2", "key")])
        self.assertEqual(notes, "")

    def test_folders_and_collections(self):
        named = [{"id": "f1", "name": "Work"}, {"id": "f2", "name": ""}, {"name": "No id"}, "odd"]
        (_, folders), _ = self.load({"items": [], "folders": named})
        self.assertEqual(folders, {"f1": "Work", "f2": "(no name)"})
        (items, folders), _ = self.load({
            "collections": [{"id": "c1", "name": "Team"}, {"id": "c2"}, "odd"],
            "folders": named, "items": [
                {"type": 1, "collectionIds": ["gone", "c2", "c1"]},
                {"type": 1, "collectionIds": ["c1"], "folderId": "f1"},
                {"type": 1, "collectionIds": ["gone"]}]})
        self.assertEqual(folders, {"c1": "Team", "c2": "(no name)", "f1": "Work",
                                   "f2": "(no name)"})
        self.assertEqual([i["folderId"] for i in items], ["c2", "f1", None])

    def test_the_byte_order_mark_some_editors_add_is_ignored(self):
        self.assertEqual(self.load(b"\xef\xbb\xbf" + b'{"items": []}'), (([], {}), ""))

    def test_the_whole_message_for_what_is_not_read(self):
        csv = "folder,favorite,login_username,login_password\nx,,alex,hunter2\n"
        for data, want in (
                (b"PK\x03\x04", "{} is a .zip export. Unzip it and pass the data.json inside."),
                (csv.encode(), "{} is a .csv export. bwtidy reads the .json export, which also "
                               "carries cards, identities, SSH keys and the dates.\n"
                               "Export again and choose the format .json."),
                (b"", "{} is not JSON, so it is not a Bitwarden .json export."),
                (b"\xff\xfe login", "{} is not JSON, so it is not a Bitwarden .json export."),
                (b"first line\nlogin_password", "{} is not JSON, so it is not a Bitwarden .json "
                                                "export."),
                (["PK"], "{} is JSON but not a Bitwarden export (expected an object)."),
                ({"encrypted": True, "passwordProtected": True},
                 "{} is an encrypted export (password protected). bwtidy cannot read it.\n"
                 "Export again as plain .json, or use the bw client instead of a file."),
                ({"encrypted": True},
                 "{} is an encrypted export (account restricted). bwtidy cannot read it.\n"
                 "Export again as plain .json, or use the bw client instead of a file."),
                ({"items": {}},
                 '{} has no "items" list, so it is not a Bitwarden .json export.'),
                ({"items": [{}, 3]}, "{}: item 2 is not an object.")):
            self.assertEqual(self.load(data), (want.format(self.path), ""), data)
        os.remove(self.path)
        with self.assertRaises(SystemExit) as stop:
            export.load(self.path)
        self.assertEqual(stop.exception.code,
                         f"Cannot read {self.path}: No such file or directory")

    def test_a_vault_in_clear_text_that_others_can_read_gets_a_warning(self):
        said = (f"note: {self.path} can be read by other users (mode {{}}) and holds your vault "
                f"in clear text.\n      Run: chmod 600 {self.path}   and delete it when you are "
                "done.\n")
        for mode in (0o640, 0o604, 0o601):
            self.assertEqual(self.load({"items": []}, mode), (([], {}), said.format(f"{mode:o}")))
        got, notes = self.load(b"login_password\nhunter2", 0o644)       # a .csv is clear text too
        self.assertIn("is a .csv export", got)
        self.assertEqual(notes, said.format("644"))


if __name__ == "__main__":
    unittest.main()
