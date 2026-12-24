"""
What bwtidy/store.py, clean.py and confirm.py read, write, refuse and say, in a
throwaway folder. The messages are compared whole: when bwtidy stops, the
message is what tells a reader what to do next.
"""
import argparse
import codecs
import contextlib
import datetime as dt
import hashlib
import io
import json
import os
import shutil
import stat
import tempfile
import types
import unittest
from unittest import mock

import helpers  # noqa: F401  (puts the repository on sys.path)

from bwtidy import clean, config, confirm, store


def mode(path):
    return stat.S_IMODE(os.lstat(path).st_mode)


class Folder(unittest.TestCase):
    """A private throwaway folder as the working folder."""

    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="bwtidy-files-"))
        self.addCleanup(shutil.rmtree, self.dir)
        self.addCleanup(os.chdir, os.getcwd())
        self.addCleanup(os.umask, os.umask(0))
        os.chdir(self.dir)

    def stops(self, call, *args):
        """What the call says when it exits, and what it printed before."""
        out = io.StringIO()
        with self.assertRaises(SystemExit) as stop, contextlib.redirect_stdout(out):
            call(*args)
        self.printed = out.getvalue()
        return stop.exception.code

    def put(self, path, text="{}", chmod=0o600):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(path, chmod)

    def someone_else(self):
        """From here on, every file here belongs to another user."""
        patch = mock.patch.object(os, "getuid", return_value=os.getuid() + 1)
        patch.start()
        self.addCleanup(patch.stop)


class WorkingFolder(Folder):
    def test_a_folder_of_your_own_is_accepted(self):
        for bits in (0o700, 0o755):
            os.chmod(".", bits)
            self.assertIsNone(store.require_private_cwd())

    def test_a_folder_others_can_write_to_is_refused(self):
        for bits in (0o720, 0o702, 0o777):
            os.chmod(".", bits)
            self.assertEqual(self.stops(store.require_private_cwd),
                             f"{self.dir} is writable by other users (mode {bits:o}). bwtidy keeps "
                             "plans and backups in the folder it runs in.\nRun: chmod go-w .   or "
                             "work in a fresh folder: mkdir -m 700 ~/bwtidy-work")

    def test_a_folder_of_another_user_is_refused(self):
        self.someone_else()
        self.assertEqual(self.stops(store.require_private_cwd),
                         f"{self.dir} belongs to another user. bwtidy keeps plans and backups in "
                         "the folder it runs in.\nWork in a folder of your own: "
                         "mkdir -m 700 ~/bwtidy-work")


class Writing(Folder):
    def test_json_is_written_for_people_to_read(self):
        store.write_json("plan.json", {"name": "Café", "ids": [1]})
        with open("plan.json", encoding="utf-8") as f:
            self.assertEqual(f.read(), '{\n  "name": "Café",\n  "ids": [\n    1\n  ]\n}\n')
        self.assertEqual(mode("plan.json"), 0o600)

    def test_a_write_that_fails_leaves_the_old_file_and_no_other(self):
        self.put("plan.json", "old")
        with mock.patch.object(os, "fsync", side_effect=OSError("disk full")), \
                self.assertRaises(OSError):
            store.write_private("plan.json", "new")
        self.assertEqual(os.listdir("."), ["plan.json"])
        with open("plan.json") as f:
            self.assertEqual(f.read(), "old")

    def test_the_temporary_file_is_next_to_the_real_one_and_private_from_the_start(self):
        os.mkdir("sub")
        seen = []

        def look(fd):
            seen.extend((name, mode(os.path.join("sub", name))) for name in os.listdir("sub"))
        with mock.patch.object(os, "fsync", look):
            store.write_private("sub/plan.json", "x")
        self.assertEqual(seen, [(f".plan.json.{os.getpid()}.tmp", 0o600)])
        self.assertEqual(os.listdir("sub"), ["plan.json"])

    def test_a_link_waiting_at_the_temporary_name_is_not_followed(self):
        self.put("target", "untouched")
        os.symlink("target", f".plan.json.{os.getpid()}.tmp")
        with self.assertRaises(FileExistsError):
            store.write_private("plan.json", "secret")
        with open("target") as f:
            self.assertEqual(f.read(), "untouched")


    def test_files_are_utf_8_whatever_the_locale_says(self):
        used = []

        def recorder(real):
            def opened(*args, encoding=None, **options):
                used.append(encoding and codecs.lookup(encoding).name)
                return real(*args, encoding=encoding, **options)
            return opened
        with mock.patch.object(os, "fdopen", recorder(os.fdopen)), \
                mock.patch("builtins.open", recorder(open)):
            store.write_json("bwtidy.json", {"to_note": ["Café"]})
            store.read_json("bwtidy.json", "missing")
            with mock.patch.dict(os.environ, {"BWTIDY_CONFIG": "bwtidy.json"}):
                self.assertEqual(config.load()["to_note"], ["Café"])
        self.assertEqual(used, ["utf-8"] * 3)


class Reading(Folder):
    def test_a_file_only_you_can_write_is_read(self):
        for bits in (0o600, 0o644, 0o755):
            self.put("a.json", '{"name": "Café"}', bits)
            self.assertEqual(store.read_json("a.json", "missing"), {"name": "Café"})

    def test_a_file_someone_else_could_have_written_is_refused(self):
        said = "a.json belongs to, or can be written by, another user. Refusing to act on it."
        for bits in (0o620, 0o602):
            self.put("a.json", chmod=bits)
            self.assertEqual(self.stops(store.read_json, "a.json", "missing"), said)
        self.put("a.json")
        self.someone_else()
        self.assertEqual(self.stops(store.read_json, "a.json", "missing"), said)

    def test_a_link_is_refused_even_when_it_points_at_a_file_of_yours(self):
        self.put("a.json")
        os.symlink("a.json", "link.json")
        self.assertEqual(self.stops(store.read_json, "link.json", "missing"),
                         "link.json is not a regular file. Refusing to read it.")

    def test_a_plan_must_come_from_the_plan_step_of_the_same_command(self):
        self.assertEqual(self.stops(store.read_plan, "plan.json", "folders", "folders"),
                         "No plan.json here. Run: bwtidy folders plan")
        for text in ("[]", '{"kind": "merge"}', "{}"):
            self.put("plan.json", text)
            self.assertEqual(self.stops(store.read_plan, "plan.json", "folders", "folders"),
                             "plan.json was not written by `bwtidy folders plan` of this version. "
                             "Run: bwtidy folders plan")
        self.put("plan.json", '{"kind": "folders", "moves": []}')
        self.assertEqual(store.read_plan("plan.json", "folders", "folders"),
                         {"kind": "folders", "moves": []})


class ChangeTokens(Folder):
    def setUp(self):
        super().setUp()
        self.items = [{"id": "1", "name": "Café"}, {"name": "b", "id": "2"}, {"id": "3"}]
        self.live = {it["id"]: it for it in self.items}
        self.plan = {"salt": "s", "seen": store.seen("s", self.items)}

    def test_a_token_is_the_salted_hash_of_the_whole_item(self):
        want = hashlib.sha256('s{"id": "1", "name": "Café"}'.encode()).hexdigest()
        self.assertEqual(self.plan["seen"]["1"], want)
        self.assertEqual(store.token("s", {"name": "Café", "id": "1"}), want)     # in any order
        salts = {store.new_salt() for _ in range(3)}
        self.assertEqual((len(salts), {len(s) for s in salts}), (3, {32}))

    def test_an_unchanged_vault_passes(self):
        self.assertIsNone(store.require_unchanged(self.plan, self.live, "merge", ["1", "2"]))
        self.live["new"] = {"id": "new"}         # an item the plan has nothing to do with
        self.assertIsNone(store.require_unchanged(self.plan, self.live, "merge", []))

    def test_what_changed_is_named(self):
        self.live["1"] = {**self.live["1"], "notes": "x"}
        self.live["3"] = {"id": "3", "notes": "x"}
        del self.live["2"]
        self.assertEqual(self.stops(store.require_unchanged, self.plan, self.live, "merge", ["1"]),
                         "2 changed and 1 disappeared since the plan was made. Nothing was "
                         "changed.\nRun: bwtidy merge plan")
        self.assertEqual(self.printed, "  changed since the plan: Café\n"
                                       "  changed since the plan: None\n")

    def test_one_disappeared_item_is_enough_to_stop(self):
        del self.live["2"]
        self.assertEqual(self.stops(store.require_unchanged, self.plan, self.live, "final", []),
                         "0 changed and 1 disappeared since the plan was made. Nothing was "
                         "changed.\nRun: bwtidy final plan")

    def test_an_item_the_plan_never_recorded_stops_it(self):
        self.live["4"] = {"id": "4"}
        self.assertEqual(
            self.stops(store.require_unchanged, self.plan, self.live, "merge", ["1", "4"]),
            "The plan names an item it was not made for, so it has been edited to cover more than "
            "was checked. Nothing was changed.\nRun: bwtidy merge plan")


class Clock(dt.datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 1, 2, 3, 4, 5, 678, tzinfo=tz)


class Backups(Folder):
    def write(self, kind="merge", items=(), folders=None):
        with mock.patch.object(store.dt, "datetime", Clock):
            return store.write_backup(kind, items, folders or {})

    def test_what_a_backup_holds(self):
        items = [{"id": "1", "folderId": "f1", "name": "Café"}, {"id": "2", "folderId": None}]
        path = self.write("final", items, {"f1": "Work", "f2": "Unused"})
        self.assertEqual(path, "backups/backup-final-20260102-030405.json")
        with open(path, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {
                "bwtidy_backup": 2, "kind": "final", "created": "2026-01-02T03:04:05+00:00",
                "folders": {"f1": "Work"}, "items": {"1": items[0], "2": items[1]}})
        self.assertEqual(store.read_backup(path), (path, {"1": items[0], "2": items[1]},
                                                   {"f1": "Work"}))

    def test_two_backups_in_one_second_get_their_own_names(self):
        self.assertEqual([self.write() for _ in range(3)], [
            f"backups/backup-merge-20260102-030405{n}.json" for n in ("", "-2", "-3")])

    def test_the_backup_folder_is_made_private_and_must_be_yours(self):
        with mock.patch.object(os, "chmod"):     # private from the start, not only afterwards
            self.write()
        self.assertEqual(mode("backups"), 0o700)
        for bits in (0o750, 0o701):
            os.chmod("backups", bits)
            self.write()
            self.assertEqual(mode("backups"), 0o700)
        self.someone_else()
        self.assertEqual(self.stops(self.write), "./backups belongs to another user.")

    def test_a_link_or_a_file_in_the_place_of_the_backup_folder_is_refused(self):
        said = "./backups is not a real folder. Refusing to write backups into it."
        self.put("backups")
        self.assertEqual(self.stops(self.write), said)
        os.unlink("backups")
        os.mkdir("elsewhere")
        for target in ("elsewhere", "nowhere"):
            os.symlink(target, "backups")
            self.assertEqual(self.stops(self.write), said)
            os.unlink("backups")
        self.assertEqual(os.listdir("elsewhere"), [])

    def backups(self):
        """Three backups, a revert's and one of version 1.0, written in this order."""
        os.mkdir("backups", 0o700)
        names = ["backups/backup-merge-20260105-000000.json", "backup-20260101-000000.json",
                 "backups/backup-folders-20260103-000000.json",
                 "backups/backup-folders-revert-20260102-000000.json",
                 "backups/backup-merge-20260104-000000.json"]
        for n, name in enumerate(names):
            self.put(name, json.dumps({"bwtidy_backup": 2, "items": {str(n): {}}}))
            os.utime(name, (n, n))
        return names

    def test_backups_are_listed_by_age_and_kind(self):
        names = self.backups()
        self.put("backups/notes.json")
        self.assertEqual(store.backups(), names)
        self.assertEqual(store.backups("folders"), [names[2]])
        self.assertEqual(store.backups("merge"), [names[0], names[1], names[4]])
        os.utime(names[1], (0, 0))               # the same age: the name decides
        self.assertEqual(store.backups("merge"), [names[1], names[0], names[4]])

    def test_the_newest_backup_of_the_kind_is_read_unless_one_is_named(self):
        self.assertEqual(self.stops(store.read_backup), "No backup in ./backups.")
        names = self.backups()
        self.assertEqual(store.read_backup(), (names[4], {"4": {}}, {}))
        self.assertEqual(store.read_backup(kind="folders"), (names[2], {"2": {}}, {}))
        self.assertEqual(store.read_backup(names[0], "folders"), (names[0], {"0": {}}, {}))
        self.assertEqual(self.stops(store.read_backup, "gone.json"), "No such backup: gone.json")

    def test_a_backup_of_version_1_0_is_the_items_alone(self):
        self.put("old.json", '{"1": {"name": "a"}}')
        self.assertEqual(store.read_backup("old.json"), ("old.json", {"1": {"name": "a"}}, {}))


class Confirm(unittest.TestCase):
    def ask(self, typed=None, **flags):
        """(what proceed returned or said on exit, what it printed)."""
        out = io.StringIO()
        stdin = io.StringIO(typed or "")
        stdin.isatty = lambda: typed is not None
        args = types.SimpleNamespace(**{"dry_run": False, "yes": False, **flags})
        with mock.patch("sys.stdin", stdin), contextlib.redirect_stdout(out):
            try:
                got = confirm.proceed(args, "Rename 2 items?")
            except SystemExit as e:
                got = e.code
        return got, out.getvalue()

    def test_every_way_the_question_can_end(self):
        asked = "\nRename 2 items? Type yes to continue: "
        self.assertEqual(self.ask("yes\n"), (True, asked))
        self.assertEqual(self.ask(" YES \n"), (True, asked))
        for answer in ("\n", "", "y\n", "no\n", "yes please\n"):
            self.assertEqual(self.ask(answer), ("Stopped. Nothing was changed.", asked), answer)
        self.assertEqual(self.ask(), (
            "\nNot a terminal, so nobody can confirm this. Nothing was changed.\n"
            "Read the list above, then run the command again with --yes.", ""))
        self.assertEqual(self.ask(yes=True), (True, ""))
        self.assertEqual(self.ask("yes\n", yes=True, dry_run=True),
                         (False, "\nDry run: nothing was changed.\n"))

    def test_the_question_is_on_the_screen_before_the_answer_is_read(self):
        events = mock.Mock()
        events.stdin.readline.return_value = "yes"
        with mock.patch("sys.stdin", events.stdin), mock.patch("sys.stdout", events.stdout):
            self.assertTrue(confirm.proceed(types.SimpleNamespace(dry_run=False, yes=False), "?"))
        self.assertEqual([c[0] for c in events.mock_calls][-2:],
                         ["stdout.flush", "stdin.readline"])

    def test_the_two_flags_are_off_until_given_and_explained(self):
        parser = argparse.ArgumentParser(prog="x")
        confirm.add_flags(parser)
        self.assertEqual(vars(parser.parse_args([])), {"dry_run": False, "yes": False})
        self.assertEqual(vars(parser.parse_args(["--dry-run", "--yes"])),
                         {"dry_run": True, "yes": True})
        self.assertIn("--dry-run   show what would change, then stop\n", parser.format_help())
        self.assertIn("--yes       do not ask for confirmation\n", parser.format_help())


class Clean(Folder):
    def run_clean(self, **flags):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertIsNone(clean.run(types.SimpleNamespace(
                **{"dry_run": False, "yes": True, **flags})))
        return out.getvalue()

    def test_only_what_bwtidy_wrote_is_listed_and_deleted(self):
        ours = ["plan.json", "fingerprint.json", "rename_plan.json", "merge_plan.json",
                "final_plan.json", "cleanup.md", "demo-vault.json", "backup-20260101-000000.json",
                "backup-20260102-000000.json", "backups/backup-final-20260101-000000.json",
                "backups/backup-merge-20260101-000000.json"]
        os.mkdir("backups", 0o700)
        for name in [*reversed(ours), "bitwarden_export.json", "backups/mine.txt"]:
            self.put(name)
        note = "  whole items in clear text"
        listed = "".join(f"  {n}{note if 'backup-' in n else ''}\n" for n in ours)
        listed += ("\n11 files to delete. After this, `bwtidy restore` has nothing left.\n")
        self.assertEqual(self.run_clean(dry_run=True),
                         listed + "\nDry run: nothing was changed.\n")
        self.assertEqual(store.written_files(), ours)
        self.assertEqual(self.run_clean(), listed + "Deleted 11 files.\n")
        self.assertEqual(sorted(os.listdir(".")), ["backups", "bitwarden_export.json"])
        self.assertEqual(os.listdir("backups"), ["mine.txt"])
        self.assertEqual(self.run_clean(), "Nothing of bwtidy's is in this folder.\n")

    def test_the_backup_folder_goes_when_it_is_empty(self):
        os.mkdir("backups", 0o700)
        self.put("backups/backup-merge-20260101-000000.json")
        self.assertIn("\n1 file to delete.", self.run_clean())
        self.assertEqual(os.listdir("."), [])

    def test_a_link_is_removed_and_what_it_points_at_is_not(self):
        os.mkdir("elsewhere")
        self.put("target")
        os.symlink("target", "plan.json")
        os.symlink("elsewhere", "backups")
        self.run_clean()
        self.assertEqual(sorted(os.listdir(".")), ["backups", "elsewhere", "target"])

    def test_the_question_says_how_many(self):
        self.put("plan.json")
        with mock.patch.object(confirm, "proceed", return_value=False) as asked:
            self.run_clean()
        self.assertEqual(asked.call_args.args[1], "Delete 1 file?")
        self.assertEqual(os.listdir("."), ["plan.json"])

    def test_it_refuses_to_work_in_a_folder_others_can_write_to(self):
        self.put("plan.json")
        os.chmod(".", 0o777)
        self.assertIn("is writable by other users",
                      self.stops(clean.run, types.SimpleNamespace(dry_run=False, yes=True)))
        self.assertEqual(os.listdir("."), ["plan.json"])


if __name__ == "__main__":
    unittest.main()
