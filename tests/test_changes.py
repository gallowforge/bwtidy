"""
The commands that change the vault: folders, rename (and fix), merge (and
polish), final, restore, clean. Each one is taken through plan, dry run,
apply and undo.
"""
import json
import os
import unittest

from helpers import Sandbox


class Folders(Sandbox):
    def test_plan_changes_nothing(self):
        before = self.snapshot()
        out = self.bwtidy("folders", "plan")
        self.assertIn("14 of 16 items would move:", out)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(self.writes(), [])

    def test_dry_run_shows_every_move_and_changes_nothing(self):
        self.bwtidy("folders", "plan")
        before = self.snapshot()
        out = self.bwtidy("folders", "apply", "--dry-run")
        self.assertIn("create folder: Development", out)
        self.assertIn("github.com                              (none) -> Development", out)
        self.assertIn("14 items to move, 6 folders to create.", out)
        self.assertIn("Dry run: nothing was changed.", out)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(self.writes(), [])
        self.assertFalse(os.path.exists(self.path("backups")))

    def test_apply_verify_revert(self):
        original = {i: it.get("folderId") for i, it in self.live().items()}
        before = self.snapshot()
        self.bwtidy("folders", "plan")
        self.bwtidy("folders", "apply", "--yes")
        names = self.folder_names()
        placed = {n: names.get(it.get("folderId")) for n, it in self.by_name().items()}
        self.assertEqual(placed["github.com"], "Development")
        self.assertEqual(placed["Router admin"], "Infrastructure")
        self.assertEqual(placed["Steam"], "Gaming")
        self.assertEqual(placed["PayPal"], "Financial")           # already there, untouched
        # Only the folder changed, on every item.
        for i, it in self.snapshot().items():
            self.assertEqual({**it, "folderId": None}, {**before[i], "folderId": None})
        self.assertIn("PASS: all 16 items present", self.bwtidy("folders", "verify"))
        self.bwtidy("folders", "revert", "--yes")
        self.assertEqual(original, {i: it.get("folderId") for i, it in self.live().items()})

    def test_verify_detects_a_changed_credential(self):
        self.bwtidy("folders", "plan")
        self.edit_vault(lambda s: s["items"][6]["login"].update(password="changed"))
        out = self.bwtidy("folders", "verify", ok=False)
        self.assertIn("FAIL: altered credentials in 1 item", out)

    def test_verify_detects_a_missing_item(self):
        self.bwtidy("folders", "plan")
        self.edit_vault(lambda s: s["items"].pop())
        self.assertIn("FAIL: 1 item missing", self.bwtidy("folders", "verify", ok=False))

    def test_revert_leaves_items_that_moved_again(self):
        self.bwtidy("folders", "plan")
        self.bwtidy("folders", "apply", "--yes")
        self.edit_vault(lambda s: s["items"][6].update(folderId=None))      # Steam
        out = self.bwtidy("folders", "revert", "--yes")
        self.assertIn("\n13 items to move back, 1 left alone (1 already in the old folder).\n",
                      out)

    def test_revert_says_why_it_leaves_an_item_alone(self):
        self.bwtidy("folders", "plan")
        self.bwtidy("folders", "apply", "--yes")
        self.edit_vault(lambda s: (s["items"][6].update(folderId=None),             # Steam
                                   s["items"][4].update(folderId=None),             # Reddit
                                   s["items"][3].update(folderId=s["folders"][0]["id"]),
                                   s["items"].pop(0)))
        self.assertIn("\n10 items to move back, 4 left alone (1 no longer in the vault, "
                      "1 moved again since apply, 2 already in the old folder).\n",
                      self.bwtidy("folders", "revert", "--yes"))

    def test_revert_before_an_apply_says_that_nothing_was_moved(self):
        self.bwtidy("folders", "plan")
        self.assertEqual(self.bwtidy("folders", "revert", "--yes"),
                         "\n0 items to move back, 14 left alone (14 already in the old folder).\n")

    def test_a_model_that_skips_entries_cannot_lose_them(self):
        # The stand-in answers nothing for entries named "mute": the batch is
        # retried, halved, and the entry ends in Uncategorized.
        self.edit_vault(lambda s: s["items"][6].update(name="mute"))
        self.bwtidy("folders", "plan")
        plan = json.loads(self.read("plan.json"))
        self.assertEqual(next(m["to"] for m in plan["moves"] if m["name"] == "mute"),
                         "Uncategorized")


class Rename(Sandbox):
    def test_plan_dry_run_apply_revert(self):
        before = {i: it["name"] for i, it in self.live().items()}
        snapshot = self.snapshot()
        self.assertIn("3 of 16 items would be renamed", self.bwtidy("rename", "plan"))
        out = self.bwtidy("rename", "apply", "--dry-run")
        self.assertIn("github.com                             -> GitHub", out)
        self.assertEqual(self.writes(), [])
        self.bwtidy("rename", "apply", "--yes")
        after = [it["name"] for it in self.live().values()]
        self.assertEqual(len(after), len({n.lower() for n in after}), "names must be unique")
        self.assertIn("GitHub", after)
        # Only the name changed, on every item.
        for i, it in self.snapshot().items():
            self.assertEqual({**it, "name": ""}, {**snapshot[i], "name": ""})
        self.bwtidy("rename", "revert", "--yes")
        self.assertEqual(before, {i: it["name"] for i, it in self.live().items()})

    def test_fix_repairs_a_bad_plan_without_touching_the_vault(self):
        self.bwtidy("rename", "plan")
        path = self.path("rename_plan.json")
        plan = json.loads(self.read("rename_plan.json"))
        for r in plan["renames"]:
            if r["from"] == "GitHub (copy)":
                r["to"] = "GitHub (alex@example.com) (2"       # echoed email, cut-off tail
        with open(path, "w") as f:
            json.dump(plan, f)
        dry = self.bwtidy("fix", "--dry-run")
        self.assertIn("1 malformed", dry)
        self.assertIn("GitHub (alex@example.com) (2", self.read("rename_plan.json"))
        self.bwtidy("fix")
        fixed = {r["from"]: r["to"] for r in json.loads(self.read("rename_plan.json"))["renames"]}
        self.assertNotIn("@", fixed["GitHub (copy)"])
        self.assertEqual(fixed["GitHub (copy)"].count("("), fixed["GitHub (copy)"].count(")"))
        self.assertNotEqual(fixed["GitHub (copy)"].lower(), fixed["github.com"].lower())
        self.assertEqual(self.writes(), [])
        self.bwtidy("rename", "apply", "--yes")                # the repaired plan applies

    def test_an_empty_name_in_an_edited_plan_is_refused(self):
        self.bwtidy("rename", "plan")
        plan = json.loads(self.read("rename_plan.json"))
        plan["renames"][0]["to"] = "  "
        with open(self.path("rename_plan.json"), "w") as f:
            json.dump(plan, f)
        self.assertIn("is empty. Nothing was changed.",
                      self.bwtidy("rename", "apply", "--yes", ok=False))
        self.assertEqual(self.writes(), [])


class RenameRevert(Sandbox):
    def test_it_says_why_it_leaves_a_name_alone(self):
        self.bwtidy("rename", "plan")
        self.assertEqual(self.bwtidy("rename", "revert", "--yes"),
                         "\n0 names to put back, 3 left alone (3 already under the old name).\n")
        self.bwtidy("rename", "apply", "--yes")
        self.edit_vault(lambda s: (s["items"][1].update(name="Mine"), s["items"].pop(0)))
        self.assertIn("\n1 name to put back, 2 left alone (1 no longer in the vault, "
                      "1 renamed again since apply).\n",
                      self.bwtidy("rename", "revert", "--yes"))


class Merge(Sandbox):
    def test_plan_and_dry_run_change_nothing(self):
        before = self.snapshot()
        out = self.bwtidy("merge", "plan")
        self.assertIn("MERGE (1 group, 1 copy to the trash)", out)
        self.assertIn("takes over and trashes: GitHub (copy)", out)
        self.assertIn("16 items now, 13 after apply.", out)
        out = self.bwtidy("merge", "apply", "--dry-run")
        self.assertIn("1 entry to update, 3 to move to the Bitwarden trash.", out)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(self.writes(), [])

    def test_apply_polish_restore(self):
        before = self.snapshot()
        self.bwtidy("merge", "plan")
        self.bwtidy("merge", "apply", "--yes")
        names = set(self.by_name())
        self.assertEqual(len(self.live()), len(before) - 3)
        self.assertFalse(names & {"GitHub (copy)", "Old Webhost", "Shut Down Store"})
        keep = self.by_name()["github.com"]
        self.assertEqual([u["uri"] for u in keep["login"]["uris"]],
                         ["https://github.com/login", "https://github.com"])
        self.assertEqual(keep["login"]["totp"], "JBSWY3DPEHPK3PXP")
        # Trashed, not purged.
        trashed = [i["name"] for i in self.state()["items"] if i.get("deletedDate")]
        self.assertEqual(sorted(trashed), ["GitHub (copy)", "Old Webhost", "Shut Down Store"])
        self.assertNotIn(["delete", "item"], [c[:2] for c in self.bw_calls() if "--permanent" in c])
        polish = self.bwtidy("polish")
        self.assertIn("every URL preserved", polish)
        self.assertIn("every TOTP seed preserved", polish)
        self.assertIn("No data was lost in the merge.", polish)
        self.bwtidy("restore", "--yes")
        self.assertEqual(before, self.snapshot())

    def test_a_merge_of_one_entry_that_stops_counts_in_the_singular(self):
        self.edit_vault(lambda s: s.update(items=s["items"][:2]))
        self.bwtidy("merge", "plan")
        out = self.bwtidy("merge", "apply", "--yes", ok=False,
                          env=dict(self.env, BW_FAKE_FAIL="delete item"))
        self.assertIn("\nStopped with 0 of 1 entry trashed. Undo with: ", out)

    def test_old_restore_spelling_still_works(self):
        before = self.snapshot()
        self.bwtidy("merge", "plan")
        self.bwtidy("merge", "apply", "--yes")
        self.bwtidy("merge", "restore", "--yes")
        self.assertEqual(before, self.snapshot())

    def test_entries_on_different_ports_are_never_merged(self):
        def add(state):
            nas = next(i for i in state["items"] if i["name"] == "NAS (old port)")
            twin = json.loads(json.dumps(nas))
            twin.update(id="twin", name="NAS")
            twin["login"]["uris"] = [{"uri": "https://nas.home.arpa:8443", "match": None}]
            state["items"].append(twin)
        self.edit_vault(add)
        self.assertNotIn("NAS", self.bwtidy("merge", "plan").split("MOVE TO THE TRASH")[0])

    def test_a_merge_that_would_lose_a_totp_seed_is_not_planned(self):
        def give_copy_its_own_seed(state):
            state["items"][1]["login"]["totp"] = "GEZDGNBVGY3TQOJQ"
        self.edit_vault(give_copy_its_own_seed)
        out = self.bwtidy("merge", "plan")
        self.assertIn("NOT MERGED", out)
        self.assertIn("GitHub (copy): a different TOTP seed", out)
        self.assertNotIn("GEZDGNBVGY3TQOJQ", out)
        self.assertEqual(json.loads(self.read("merge_plan.json"))["merges"], [])

    def test_polish_reports_lost_data(self):
        self.bwtidy("merge", "plan")
        self.bwtidy("merge", "apply", "--yes")
        self.edit_vault(lambda s: s["items"][0]["login"].update(totp=None, uris=[]))
        out = self.bwtidy("polish", ok=False)
        self.assertIn("LOST URL: 2", out)
        self.assertIn("LOST TOTP seed: 1", out)
        self.assertNotIn("JBSWY3DPEHPK3PXP", out)

    def later_plan_that_names_the_survivor(self):
        """Merge, then plan again with GitHub listed as gone, then lose GitHub."""
        self.bwtidy("merge", "plan")
        self.bwtidy("merge", "apply", "--yes")
        with open(self.path("bwtidy.json"), "w") as f:
            json.dump({"decommissioned": {"github": "closed"}}, f)
        self.bwtidy("merge", "plan", env=dict(self.env, BWTIDY_CONFIG=self.path("bwtidy.json")))
        self.assertIn("github.com", self.read("merge_plan.json"))
        self.edit_vault(lambda s: s["items"].pop(0))

    def change_backup(self, change):
        name, = os.listdir(self.path("backups"))
        saved = json.loads(self.read("backups", name))
        saved = change(saved) or saved
        with open(self.path("backups", name), "w") as f:
            json.dump(saved, f)

    OTHER = "  merge_plan.json is not the plan this backup was made for, so it was not used.\n"
    UNKNOWN = ("  This backup does not say which entries were trashed as dead. If there were\n"
               "  any, they are counted as lost below.\n")

    def test_a_later_plan_cannot_hide_what_was_lost(self):
        self.later_plan_that_names_the_survivor()
        out = self.bwtidy("polish", ok=False)
        self.assertIn(f", 2 items)\n{self.OTHER}  LOST URL: 2\n", out)
        self.assertIn("  LOST TOTP seed: 1\n    github.com\n", out)
        self.assertNotIn("No data was lost", out)
        # What merge itself trashed as dead is still not called lost.
        self.assertNotIn("Webhost", out.split("DUPLICATE NAMES")[0])

    def test_a_backup_from_before_with_a_later_plan_excuses_nothing(self):
        self.later_plan_that_names_the_survivor()
        self.change_backup(lambda saved: saved.pop("trashed_as_dead") and None)
        out = self.bwtidy("polish", ok=False)
        self.assertIn(f", 4 items)\n{self.OTHER}{self.UNKNOWN}  LOST URL: 4\n", out)

    def test_a_backup_from_before_is_matched_to_its_own_plan(self):
        self.bwtidy("merge", "plan")
        self.bwtidy("merge", "apply", "--yes")
        own = self.bwtidy("polish")
        self.assertIn(", 2 items)\n  every URL preserved\n", own)
        self.change_backup(lambda saved: saved.pop("trashed_as_dead") and None)
        self.assertEqual(self.bwtidy("polish"), own)
        # One item that is not as the plan saw it, and it is no longer that plan.
        plan = json.loads(self.read("merge_plan.json"))
        plan["seen"][next(iter(plan["seen"]))] = "0" * 64
        with open(self.path("merge_plan.json"), "w") as f:
            json.dump(plan, f)
        self.assertIn(self.OTHER + self.UNKNOWN + "  LOST URL: 2\n",
                      self.bwtidy("polish", ok=False))
        os.remove(self.path("merge_plan.json"))
        self.assertIn(", 4 items)\n" + self.UNKNOWN + "  LOST URL: 2\n",
                      self.bwtidy("polish", ok=False))

    def test_a_plan_or_backup_of_version_1_0_is_not_trusted(self):
        self.bwtidy("merge", "plan")
        self.bwtidy("merge", "apply", "--yes")
        self.change_backup(lambda saved: saved["items"])
        plan = json.loads(self.read("merge_plan.json"))
        for old in ({"merges": plan["merges"], "deletes": plan["deletes"]}, [],
                    {**{k: v for k, v in plan.items() if k != "seen"}}):
            with open(self.path("merge_plan.json"), "w") as f:
                json.dump(old, f)
            self.assertIn("  merge_plan.json cannot be matched to this backup, so it was not "
                          "used.\n" + self.UNKNOWN, self.bwtidy("polish", ok=False))
        for change in ({"kind": "rename"}, {"salt": "0"}):
            with open(self.path("merge_plan.json"), "w") as f:
                json.dump({**plan, **change}, f)
            self.assertIn(self.OTHER + self.UNKNOWN, self.bwtidy("polish", ok=False))

    def test_restore_recreates_a_purged_item_and_its_folder(self):
        self.bwtidy("merge", "plan")
        self.bwtidy("merge", "apply", "--yes")

        def purge(state):
            state["items"] = [i for i in state["items"] if i["name"] != "Old Webhost"]
        self.edit_vault(purge)
        out = self.bwtidy("restore", "--yes")
        self.assertIn("Old Webhost                             create again", out)
        self.assertIn("Restored 3 in place, created 1 again.", out)
        again = self.by_name()["Old Webhost"]
        self.assertEqual(again["login"]["password"], "Webhost-Panel-2022-zz")


class Final(Sandbox):
    def test_plan_dry_run_apply_restore(self):
        before = self.snapshot()
        out = self.bwtidy("final", "plan")
        self.assertIn("ADD URL (1)", out)
        self.assertIn("CONVERT TO SECURE NOTE (1)", out)
        self.assertIn("DELETE EMPTY FOLDER (1)\n  Misc", out)
        self.assertIn("LEFT ALONE: same site and user, different password", out)
        self.assertIn("Dry run", self.bwtidy("final", "apply", "--dry-run"))
        self.assertEqual(before, self.snapshot())
        self.assertEqual(self.writes(), [])

        self.bwtidy("final", "apply", "--yes")
        items = self.by_name()
        note = items["Laptop recovery key"]
        self.assertEqual(note["type"], 2)
        self.assertIsNone(note["login"])
        self.assertEqual(note["notes"], "value: ABCD-EFGH-IJKL-MNOP")
        self.assertEqual(items["Corner Shop"]["login"]["uris"][0]["uri"],
                         "https://shop.example.com")
        self.assertNotIn("Misc", self.folder_names().values())

        self.bwtidy("restore", "--yes")
        self.assertEqual(before, self.snapshot())

    def test_uncategorized_entries_are_asked_about_again(self):
        self.bwtidy("folders", "plan")
        self.bwtidy("folders", "apply", "--yes")          # Wi-Fi and the key land in Uncategorized
        self.edit_vault(lambda s: [i.update(name="Shop key") for i in s["items"]
                                   if i["name"] == "Wi-Fi"])
        out = self.bwtidy("final", "plan")
        self.assertIn("MOVE OUT OF UNCATEGORIZED (1)", out)
        self.bwtidy("final", "apply", "--yes")
        names = self.folder_names()
        self.assertEqual(names[self.by_name()["Shop key"]["folderId"]], "Shopping")

    def test_a_folder_the_model_names_is_created_if_it_is_missing(self):
        def one_uncategorized(state):
            state["folders"].append({"object": "folder", "id": "unc", "name": "Uncategorized"})
            state["items"][6].update(folderId="unc")          # Steam
        self.edit_vault(one_uncategorized)
        self.assertNotIn("Gaming", self.folder_names().values())
        self.bwtidy("final", "plan")
        self.assertIn("create folder: Gaming", self.bwtidy("final", "apply", "--yes"))
        names = self.folder_names()
        self.assertEqual(names[self.by_name()["Steam"]["folderId"]], "Gaming")

    def test_a_conversion_to_a_note_loses_nothing(self):
        def fill(state):
            key = state["items"][11]                          # Laptop recovery key
            key["notes"] = "in the drawer"
            key["login"].update(username="alex", totp="JBSWY3DPEHPK3PXP", uris=[
                {"uri": "https://example.com/a?token=x", "match": None}, {"uri": "com.example"}])
        self.edit_vault(fill)
        out = self.bwtidy("final", "plan") + self.bwtidy("final", "apply", "--yes")
        self.assertNotIn("JBSWY3DPEHPK3PXP", out)
        self.assertEqual(self.by_name()["Laptop recovery key"]["notes"], "\n".join([
            "in the drawer", "username: alex", "value: ABCD-EFGH-IJKL-MNOP",
            "totp: JBSWY3DPEHPK3PXP", "url: https://example.com/a?token=x", "url: com.example"]))

    def test_an_entry_with_a_passkey_is_not_converted_to_a_note(self):
        self.edit_vault(lambda s: s["items"][11]["login"].update(
            fido2Credentials=[{"credentialId": "invented", "rpId": "example.com"}]))
        out = self.bwtidy("final", "plan")
        self.assertIn("NOT CONVERTED: Laptop recovery key holds a passkey", out)
        self.assertNotIn("CONVERT TO SECURE NOTE", out)
        self.assertEqual(json.loads(self.read("final_plan.json"))["to_note"], [])

    def test_a_url_is_only_added_to_a_login(self):
        self.edit_vault(lambda s: s["items"][15].update(name="Corner Shop", login=None))   # a note
        self.bwtidy("final", "plan")
        self.assertEqual([r["id"] for r in json.loads(self.read("final_plan.json"))["add_url"]],
                         [self.state()["items"][12]["id"]])
        self.bwtidy("final", "apply", "--yes")

    def test_a_folder_that_gained_an_item_is_kept(self):
        self.bwtidy("final", "plan")
        misc = next(fid for fid, n in self.folder_names().items() if n == "Misc")
        self.edit_vault(lambda s: s["items"][-1].update(folderId=misc))   # Wi-Fi, not in the plan
        out = self.bwtidy("final", "apply", "--yes")
        self.assertIn("keeping folder Misc: it is no longer empty", out)
        self.assertIn("Misc", self.folder_names().values())


class Restore(Sandbox):
    def backup(self, items, folders=None):
        """A backup of these items, written by hand."""
        with open(self.path("saved.json"), "w") as f:
            json.dump({"bwtidy_backup": 2, "folders": folders or {},
                       "items": {it["id"]: it for it in items}}, f)
        os.chmod(self.path("saved.json"), 0o600)

    def test_each_item_says_how_it_comes_back(self):
        steam, router, mail = (self.by_name()[n] for n in ("Steam", "Router admin",
                                                            "Personal mail"))
        gone = {**steam, "id": "gone", "name": "A name that is much longer than thirty letters",
                "deletedDate": "2026-01-01T00:00:00.000Z"}
        self.backup([steam, router, gone])

        def change(state):
            state["items"][6].update(name="Not Steam")
            state["items"][7].update(name="Not a router", deletedDate="2026-01-01T00:00:00.000Z")
        self.edit_vault(change)
        out = self.bwtidy("restore", "saved.json", "--yes")
        self.assertEqual(out, "\n".join([
            "Restoring 3 items from saved.json:",
            "  Steam                                   overwrite in place",
            "  Router admin                            out of the trash, then overwrite",
            "  A name that is much longer than thirty  create again", "",
            "Each item goes back to exactly what the backup holds.",
            "Changes made to these items since then are lost.",
            "Restored 2 in place, created 1 again.",
            "Items created again have new ids and identical contents.", ""]))
        items = self.by_name()
        self.assertEqual(items["Steam"]["id"], steam["id"])
        self.assertEqual(items["Router admin"]["id"], router["id"])
        self.assertEqual(items["Personal mail"], mail)
        again = items[gone["name"]]
        self.assertNotEqual(again["id"], "gone")
        self.assertEqual(again["login"], steam["login"])
        # What only the server may set was not sent.
        self.assertNotIn("creationDate", again)
        self.assertEqual(self.writes(), [
            ["edit", "item", steam["id"], "--nointeraction"],
            ["restore", "item", router["id"], "--nointeraction"],
            ["edit", "item", router["id"], "--nointeraction"],
            ["create", "item", "--nointeraction"]])
        self.assertEqual(self.bw_calls()[-1], ["sync", "--nointeraction"])

    def test_a_folder_is_found_by_its_id_then_its_name_then_made_again(self):
        steam, forum, mail, wifi = (self.by_name()[n] for n in ("Steam", "Old Forum",
                                                                "Personal mail", "Wi-Fi"))
        email = mail["folderId"]
        self.backup([mail, {**steam, "folderId": "old-1"}, {**forum, "folderId": "old-1"},
                     {**wifi, "folderId": "old-2"},
                     {**self.by_name()["Reddit"], "folderId": "never named"}],
                    {"old-1": "Games", "old-2": "Email"})
        self.bwtidy("restore", "saved.json", "--yes")
        items, names = self.by_name(), self.folder_names()
        self.assertEqual({n: names.get(items[n]["folderId"]) for n in
                          ("Personal mail", "Steam", "Old Forum", "Wi-Fi", "Reddit")},
                         {"Personal mail": "Email", "Steam": "Games", "Old Forum": "Games",
                          "Wi-Fi": "Email", "Reddit": None})
        self.assertEqual(items["Personal mail"]["folderId"], email)
        self.assertEqual(sorted(names.values()), ["Email", "Financial", "Games", "Misc"])

    def test_a_restore_that_stops_says_how_far_it_came(self):
        steam, reddit = self.by_name()["Steam"], self.by_name()["Reddit"]
        self.backup([steam, *({**steam, "id": f"gone-{n}"} for n in range(3)), reddit])
        env = dict(self.env, BW_FAKE_FAIL=f"edit item {reddit['id']}")
        out = self.bwtidy("restore", "saved.json", "--yes", ok=False, env=env)
        self.assertTrue(out.endswith("bw edit item failed: Something went wrong.\n"
                                     "Stopped after 4 of 5. The backup is untouched; "
                                     "run the command again.\n"), out)
        self.assertEqual(len(self.live()), 19)
        # Stopped a second time, it counts only what was left to do.
        out = self.bwtidy("restore", "saved.json", "--yes", ok=False, env=env)
        self.assertIn("\nStopped after 1 of 2. ", out)
        # Run again, it finishes the job and does not create the same three twice.
        out = self.bwtidy("restore", "saved.json", "--yes")
        self.assertEqual(out.count("  already created again\n"), 3)
        self.assertIn("\nRestored 2 in place, created 0 again.\n", out)
        self.assertEqual(len(self.live()), 19)

    def test_only_a_copy_that_an_earlier_restore_made_counts_as_already_there(self):
        steam = self.by_name()["Steam"]
        # Steam itself is in the backup, so it is not the copy of "gone" that was made before.
        self.backup([steam, {**steam, "id": "gone", "folderId": "elsewhere"}])
        self.assertIn("created 1 again", self.bwtidy("restore", "saved.json", "--yes"))
        self.assertIn("created 0 again", self.bwtidy("restore", "saved.json", "--yes"))
        self.backup([steam, *({**steam, "id": i} for i in ("gone", "gone-2"))])
        self.assertIn("created 1 again", self.bwtidy("restore", "saved.json", "--yes"))
        # One copy that was changed since is a different entry.
        self.edit_vault(lambda s: s["items"][-1].update(notes="changed since"))
        self.assertIn("created 1 again", self.bwtidy("restore", "saved.json", "--yes"))
        # An item in the trash comes out of it, whatever else looks like it.
        self.edit_vault(lambda s: s["items"].append(
            {**steam, "id": "binned", "deletedDate": "2026-01-01T00:00:00.000Z"}))
        self.backup([{**steam, "id": "binned"}])
        self.assertIn("Restored 1 in place, created 0 again.",
                      self.bwtidy("restore", "saved.json", "--yes"))

    def test_the_question(self):
        self.backup([self.by_name()["Steam"]])
        out = self.at_terminal("restore", "saved.json", answer="no")
        self.assertIn("Restoring 1 item from saved.json:\n", out)
        self.assertIn("\nRestore 1 item? Type yes to continue: Stopped.", out)
        self.assertEqual(self.writes(), [])
        out = self.bwtidy("restore", "saved.json", "--yes")
        self.assertTrue(out.endswith("Restored 1 in place, created 0 again.\n"), out)


class Clean(Sandbox):
    def test_clean_lists_then_deletes_what_bwtidy_wrote(self):
        self.bwtidy("dead")
        self.bwtidy("merge", "plan")
        self.bwtidy("merge", "apply", "--yes")
        with open(self.path("notes.txt"), "w") as f:
            f.write("mine")
        dry = self.bwtidy("clean", "--dry-run")
        self.assertIn("whole items in clear text", dry)
        self.assertTrue(os.path.exists(self.path("merge_plan.json")))
        self.bwtidy("clean", "--yes")
        self.assertEqual(sorted(os.listdir(self.dir)), ["bw-calls.log", "notes.txt", "vault.json"])


if __name__ == "__main__":
    unittest.main()
