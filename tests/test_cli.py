"""The command line itself: the one entry point, the 1.0 names, and --demo."""
import os
import subprocess
import sys
import unittest

from helpers import ROOT, Sandbox


class OneEntryPoint(Sandbox):
    def test_version_and_help(self):
        import bwtidy
        self.assertEqual(self.bwtidy("--version").strip(), f"bwtidy {bwtidy.__version__}")
        out = self.bwtidy("--help")
        for command in ("audit", "dupes", "dead", "folders", "rename", "fix", "merge",
                        "polish", "final", "restore", "clean"):
            self.assertIn(f"bwtidy {command}", out)
        self.assertIn("--dry-run", self.bwtidy("merge", "apply", "--help"))

    def test_the_version_is_the_same_everywhere_it_is_written(self):
        import tomllib

        import bwtidy
        with open(os.path.join(ROOT, "pyproject.toml"), "rb") as f:
            self.assertEqual(tomllib.load(f)["project"]["version"], bwtidy.__version__)
        with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as f:
            newest = next(line for line in f
                          if line.startswith("## ") and line != "## [Unreleased]\n")
        self.assertIn(f"[{bwtidy.__version__}]", newest)

    def test_runs_as_a_module(self):
        p = subprocess.run([sys.executable, "-m", "bwtidy", "audit"], cwd=self.dir,
                           env=dict(self.env, PYTHONPATH=ROOT), capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("13 flagged.", p.stdout)

    def test_runs_from_any_folder_through_a_symlink(self):
        os.symlink(os.path.join(ROOT, "bwtidy.py"), self.path("bwtidy"))
        p = subprocess.run([sys.executable, self.path("bwtidy"), "audit"], cwd=self.dir,
                           env=self.env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_an_unknown_command_is_an_error(self):
        self.assertIn("invalid choice", self.bwtidy("tidy", ok=False))
        self.assertIn("usage:", self.bwtidy(ok=False))


class OldNames(Sandbox):
    """Every command line documented for version 1.0 still works."""

    def old(self, script, *args, **kw):
        return self.bwtidy(*args, script=script, **kw)

    def test_reports(self):
        self.assertIn("13 flagged.", self.old("bwaudit.py"))
        self.assertIn("15 logins scanned.", self.old("bwdupes.py"))
        self.assertIn("written to cleanup.md", self.old("bwdead.py"))

    def test_bwtidy_plan_apply_verify_revert(self):
        self.assertIn("14 of 16 items would move", self.old("bwtidy.py", "plan"))
        self.assertIn("Moved 14 items.", self.old("bwtidy.py", "apply", "--yes"))
        self.assertIn("PASS", self.old("bwtidy.py", "verify"))
        self.assertIn("Moved 14 items back.", self.old("bwtidy.py", "revert", "--yes"))

    def test_bwrename_and_bwfix(self):
        self.old("bwrename.py", "plan")
        self.assertIn("Dry run", self.old("bwfix.py", "--dry"))
        self.old("bwfix.py")
        self.assertIn("Renamed 3 items.", self.old("bwrename.py", "apply", "--yes"))
        self.assertIn("Put 3 names back.", self.old("bwrename.py", "revert", "--yes"))

    def test_bwmerge_bwpolish_bwfinal(self):
        before = self.snapshot()
        self.old("bwmerge.py", "plan")
        self.old("bwmerge.py", "apply", "--yes")
        self.assertIn("No data was lost", self.old("bwpolish.py"))
        self.old("bwmerge.py", "restore", "--yes")
        self.assertEqual(before, self.snapshot())
        self.old("bwfinal.py", "plan")
        self.assertIn("1 URL added", self.old("bwfinal.py", "apply", "--yes"))

    def test_a_backup_written_by_version_1_0_is_still_restored(self):
        import json
        item = self.by_name()["Steam"]
        with open(self.path("backup-20261101-120000.json"), "w") as f:
            json.dump({item["id"]: item}, f)     # 1.0: a bare {id: item}
        os.chmod(self.path("backup-20261101-120000.json"), 0o600)
        self.edit_vault(lambda s: s["items"][6].update(name="Renamed since"))
        self.bwtidy("restore", "--yes")
        self.assertIn("Steam", self.by_name())

    def test_old_model_settings(self):
        env = dict(self.env, LMSTUDIO_URL=self.env["BWTIDY_MODEL_URL"],
                   LMSTUDIO_MODEL="stand-in-keyword-rules")
        del env["BWTIDY_MODEL_URL"]
        self.assertIn("model: stand-in-keyword-rules", self.bwtidy("folders", "plan", env=env))


class Demo(Sandbox):
    def setUp(self):
        super().setUp()
        # Nothing of the sandbox's: no client on PATH, no session, no settings.
        empty = self.path("no-programs")
        os.mkdir(empty)
        self.env = {k: v for k, v in self.env.items()
                    if not k.startswith(("BW", "LMSTUDIO"))}
        self.env["PATH"] = empty
        os.remove(self.vault)

    def test_demo_needs_no_client_no_session_and_no_model_server(self):
        out = self.bwtidy("--demo", "audit")
        self.assertIn("demo: invented vault in ./demo-vault.json, fake bw.", out)
        self.assertIn("13 flagged.", out)
        self.assertIn("14 of 16 items would move", self.bwtidy("--demo", "folders", "plan"))
        self.assertIn("Moved 14 items.", self.bwtidy("--demo", "folders", "apply", "--yes"))
        self.assertIn("PASS", self.bwtidy("--demo", "folders", "verify"))
        self.assertIn("MERGE (1 group", self.bwtidy("--demo", "merge", "plan"))
        self.assertIn("1 merged, 3 moved to the trash.",
                      self.bwtidy("--demo", "merge", "apply", "--yes"))
        self.assertIn("Restored 4 in place", self.bwtidy("--demo", "restore", "--yes"))
        self.assertIn("Deleted", self.bwtidy("--demo", "clean", "--yes"))
        self.assertEqual(os.listdir(self.dir), ["no-programs"])

    def test_demo_works_with_the_old_names_too(self):
        self.assertIn("13 flagged.", self.bwtidy("--demo", script="bwaudit.py"))


if __name__ == "__main__":
    unittest.main()
