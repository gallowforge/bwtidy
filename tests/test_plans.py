"""
The plan files, key by key, what the model is asked, and the steps that need a
name lookup. A plan is what a person reads before a change and what the apply
trusts, so its whole content is compared, not only the counts.
"""
import datetime as dt
import json
import os
import subprocess
import unittest
from unittest import mock

import fake_lmstudio
from helpers import CONFIG, Sandbox, bwtidy_in_process

from bwtidy import folders, model, rename, store


class Plans(Sandbox):
    def setUp(self):
        super().setUp()
        self.ids = {name: it["id"] for name, it in self.by_name().items()}

    def plan(self, path, kind, touched):
        """The plan's own steps, after checking the part every plan shares."""
        plan = json.loads(self.read(path))
        self.assertEqual(plan.pop("kind"), kind)
        created = dt.datetime.fromisoformat(plan.pop("created"))
        self.assertEqual((created.utcoffset(), created.microsecond), (dt.timedelta(0), 0))
        self.assertLess(abs(dt.datetime.now(dt.UTC) - created), dt.timedelta(minutes=5))
        live, salt = self.live(), plan.pop("salt")
        self.assertRegex(salt, "^[0-9a-f]{32}$")
        self.assertEqual(plan.pop("seen"),
                         store.seen(salt, [live[self.ids[name]] for name in touched]))
        return plan

    def settings(self, **keys):
        """The example settings with these keys changed."""
        with open(CONFIG) as f:
            settings = {**json.load(f), **keys}
        with open(self.path("bwtidy.json"), "w") as f:
            json.dump(settings, f)
        self.env = dict(self.env, BWTIDY_CONFIG=self.path("bwtidy.json"))

    def test_folders(self):
        self.edit_vault(lambda s: s["items"][3].update(folderId=s["folders"][2]["id"]))   # Misc
        self.bwtidy("folders", "plan")
        placed = {"github.com": "Development", "GitHub (copy)": "Development",
                  "Amazon": "Shopping", "Reddit": "Social", "Amazon (old)": "Shopping",
                  "Steam": "Gaming", "Router admin": "Infrastructure", "Old Forum": "Social",
                  "Old Webhost": "Infrastructure", "NAS (old port)": "Infrastructure",
                  "Laptop recovery key": "Uncategorized", "Corner Shop": "Shopping",
                  "Shut Down Store": "Shopping", "Wi-Fi": "Uncategorized"}
        self.assertEqual(self.plan("plan.json", "folders", placed), {"moves": [
            {"id": self.ids[n], "name": n, "from": "Misc" if n == "Amazon" else "(none)", "to": to}
            for n, to in placed.items()]})
        saved = json.loads(self.read("fingerprint.json"))
        self.assertEqual(saved, {"salt": saved["salt"], "items": folders.secret_fingerprint(
            saved["salt"], self.live().values())})
        self.assertEqual(saved["salt"], json.loads(self.read("plan.json"))["salt"])

    def test_revert_makes_a_folder_again_that_is_gone(self):
        self.edit_vault(lambda s: [s["items"][n].update(folderId=s["folders"][2]["id"])
                                   for n in (3, 4)])               # Amazon and Reddit in Misc
        self.bwtidy("folders", "plan")
        self.bwtidy("folders", "apply", "--yes")
        self.edit_vault(lambda s: s["folders"].pop(2))
        out = self.bwtidy("folders", "revert", "--yes")
        self.assertIn("  Amazon                                  Shopping -> Misc\n", out)
        names = self.folder_names()
        self.assertEqual(sorted(names.values()).count("Misc"), 1)
        placed = {n: names.get(it["folderId"]) for n, it in self.by_name().items()}
        self.assertEqual([placed[n] for n in ("Amazon", "Reddit", "Steam")],
                         ["Misc", "Misc", None])
        backup, = (n for n in os.listdir(self.path("backups")) if "revert" in n)
        saved = json.loads(self.read("backups", backup))
        self.assertEqual((saved["kind"], len(saved["items"])), ("folders-revert", 14))
        self.assertEqual(self.bw_calls()[-1][0], "sync")

    def test_rename(self):
        self.bwtidy("rename", "plan")
        self.assertEqual(self.plan("rename_plan.json", "rename", ["github.com", "GitHub (copy)",
                                                                  "Amazon (old)"]),
                         {"renames": [{"id": self.ids[was], "from": was, "to": to, "brand": brand}
                                      for was, to, brand in (
                             ("Amazon (old)", "Amazon (alex)", "amazon.com"),
                             ("github.com", "GitHub", "github.com"),
                             ("GitHub (copy)", "GitHub (alex)", "github.com"))]})
        self.bwtidy("fix")
        self.assertEqual([(r["id"], r["from"], r["to"], r["brand"]) for r in
                          self.plan("rename_plan.json", "rename", [
                              "github.com", "GitHub (copy)", "Amazon (old)"])["renames"]],
                         [(self.ids["github.com"], "github.com", "GitHub", "github.com"),
                          (self.ids["GitHub (copy)"], "GitHub (copy)", "GitHub (alex)",
                           "github.com"),
                          (self.ids["Amazon (old)"], "Amazon (old)", "Amazon (alex)",
                           "amazon.com")])

    def test_what_the_model_is_asked_for_names(self):
        self.edit_vault(lambda s: s.update(items=s["items"][:2] + s["items"][10:12]))
        fake_lmstudio.REQUESTS.clear()
        self.bwtidy("rename", "plan")
        request, = fake_lmstudio.REQUESTS
        self.assertEqual(request["response_format"]["json_schema"],
                         {"name": "renames", "strict": True, "schema": rename.SCHEMA})
        system, user = request["messages"]
        self.assertEqual(system, {"role": "system", "content": rename.SYSTEM_PROMPT})
        i = self.ids
        self.assertEqual(user["content"], "\n".join([
            "", "GROUP: github.com  (2 entries)",
            f"  id={i['github.com']} | current='github.com' | path=login, user=alex@example.com",
            f"  id={i['GitHub (copy)']} | current='GitHub (copy)' | user=alex@example.com",
            "", "GROUP: home.arpa  (1 entry)",
            f"  id={i['NAS (old port)']} | current='NAS (old port)' | "
            "subdomain=nas, port=8447, user=admin",
            "", "GROUP: ~laptop recovery key  (1 entry)",
            f"  id={i['Laptop recovery key']} | current='Laptop recovery key' | no extra detail",
            "", "Return exactly 4 renames."]))

    def test_merge(self):
        self.edit_vault(lambda s: (
            s["items"][0]["login"].update(uris=[
                {"uri": "https://github.com/login?token=x", "match": 3}, {"uri": None}]),
            s["items"][1].update(name="GitHub (copy)")))
        self.bwtidy("merge", "plan")
        gone = [{"id": self.ids["Old Webhost"], "name": "Old Webhost",
                 "reason": "moved to a new hosting provider"},
                {"id": self.ids["Shut Down Store"], "name": "Shut Down Store",
                 "reason": "shut-down-store.example is listed in dead_domains"}]
        self.assertEqual(
            self.plan("merge_plan.json", "merge",
                      ["github.com", "GitHub (copy)", "Old Webhost", "Shut Down Store"]),
            {"merges": [{"brand": "github.com", "keep_id": self.ids["github.com"],
                         "keep_name": "github.com", "urls": ["github.com/login", "github.com"],
                         "drop": [{"id": self.ids["GitHub (copy)"], "name": "GitHub (copy)"}]}],
             "deletes": gone})
        self.bwtidy("merge", "apply", "--yes")
        # The survivor keeps its own entry with its match rule. The copy's is added as new.
        self.assertEqual(self.by_name()["github.com"]["login"]["uris"], [
            {"uri": "https://github.com/login?token=x", "match": 3},
            {"uri": "https://github.com", "match": None}])
        self.assertEqual(self.bw_calls()[-1][0], "sync")

    def test_a_merge_that_is_held_back_does_not_stop_the_others(self):
        def add(state):
            state["items"][1]["notes"] = "recovery codes"          # GitHub (copy): held back
            for n in (6, 6):                                       # two more of Steam
                twin = json.loads(json.dumps(state["items"][n]))
                twin.update(id=f"steam-{len(state['items'])}", name="Steam (2)",
                            revisionDate="2020-01-01T00:00:00.000Z")
                state["items"].append(twin)
        self.settings(decommissioned={"steam (2)": "a copy"}, dead_domains=[])
        self.edit_vault(add)
        out = self.bwtidy("merge", "plan")
        plan = json.loads(self.read("merge_plan.json"))
        # What a merge absorbs is not also listed as dead.
        self.assertEqual(([m["keep_name"] for m in plan["merges"]], plan["deletes"]),
                         (["Steam"], []))
        self.assertIn("MERGE (1 group, 2 copies to the trash)\n  Steam keeps 1 URL\n", out)
        self.assertIn("\nNOT MERGED: the copies of github.com hold data the survivor lacks:\n"
                      "  GitHub (copy): a different note\n\n18 items now, 16 after apply.\n", out)
        out = self.bwtidy("merge", "apply", "--yes")
        self.assertIn("\n1 entry to update, 2 to move to the Bitwarden trash.\n", out)
        self.assertIn("\n1 merged, 2 moved to the trash. ", out)
        self.assertEqual(len(self.live()), 16)

    def test_final(self):
        def change(state):
            state["folders"].append({"object": "folder", "id": "unc", "name": "Uncategorized"})
            for n in (6, 7, 11):                 # Steam, Router admin, Laptop recovery key
                state["items"][n].update(folderId="unc")
        self.edit_vault(change)
        fake_lmstudio.REQUESTS.clear()
        out = self.bwtidy("final", "plan")
        self.assertIn("16 items, 3 in Uncategorized.\n  asking about 1-3 of 3\n", out)
        self.assertIn("MOVE OUT OF UNCATEGORIZED (2)\n"
                      "  Steam                                   -> Gaming\n"
                      "  Router admin                            -> Infrastructure\n", out)
        self.assertEqual(self.plan("final_plan.json", "final", [
            "Steam", "Router admin", "Laptop recovery key", "Corner Shop"]), {
            "moves": [{"id": self.ids["Steam"], "name": "Steam", "to": "Gaming"},
                      {"id": self.ids["Router admin"], "name": "Router admin",
                       "to": "Infrastructure"}],
            "add_url": [{"id": self.ids["Corner Shop"], "name": "Corner Shop",
                         "url": "https://shop.example.com"}],
            "to_note": [{"id": self.ids["Laptop recovery key"], "name": "Laptop recovery key"}],
            "drop_folders": [{"id": self.state()["folders"][2]["id"], "name": "Misc"}]})
        request, = fake_lmstudio.REQUESTS
        self.assertIn("ENTRIES:\n1. id=" + self.ids["Steam"] + " | name='Steam' | "
                      "user='alex@example.com' | host='store.steampowered.com'\n",
                      request["messages"][1]["content"])
        before = self.live()
        out = self.bwtidy("final", "apply", "--yes")
        self.assertIn("\n2 moved, 1 URL added, 1 converted, 1 folder deleted.\n", out)
        names, items = self.folder_names(), self.live()
        self.assertEqual([names[items[self.ids[n]]["folderId"]] for n in
                          ("Steam", "Router admin", "Laptop recovery key")],
                         ["Gaming", "Infrastructure", "Uncategorized"])
        key = {**before[self.ids["Laptop recovery key"]], "type": 2, "login": None,
               "secureNote": {"type": 0}, "notes": "value: ABCD-EFGH-IJKL-MNOP"}
        shop = before[self.ids["Corner Shop"]]
        shop["login"]["uris"] = [{"uri": "https://shop.example.com", "match": None}]
        for want in (key, shop):
            self.assertEqual({**items[want["id"]], "revisionDate": ""},
                             {**want, "revisionDate": ""})
        self.assertEqual(self.bw_calls()[-1][0], "sync")

    def test_final_does_two_things_to_one_entry(self):
        def change(state):
            state["folders"].append({"object": "folder", "id": "unc", "name": "Uncategorized"})
            state["items"][12].update(folderId="unc")              # Corner Shop
        self.edit_vault(change)
        self.settings(to_note=["Corner Shop"])
        self.bwtidy("final", "plan")
        self.bwtidy("final", "apply", "--yes")
        shop = self.by_name()["Corner Shop"]
        self.assertEqual(self.folder_names()[shop["folderId"]], "Shopping")
        self.assertEqual((shop["type"], shop["notes"]), (2, "\n".join([
            "username: alex", "value: Corner-Shop-5512!", "url: https://shop.example.com"])))

    def test_a_folder_is_only_empty_when_nothing_at_all_is_in_it(self):
        # An item of an organisation in the folder counts, and so does a planned move into it.
        def change(state):
            state["folders"] += [{"object": "folder", "id": "unc", "name": "Uncategorized"},
                                 {"object": "folder", "id": "game", "name": "Gaming"}]
            state["items"][6].update(folderId="unc")               # Steam, on its way to Gaming
            state["items"][8].update(folderId=state["folders"][2]["id"], organizationId="o")
        self.edit_vault(change)
        out = self.bwtidy("final", "plan")
        self.assertIn("1 organisation item left alone", out)
        self.assertNotIn("DELETE EMPTY FOLDER", out)
        # A folder that was deleted elsewhere in the meantime is not deleted twice.
        plan = json.loads(self.read("final_plan.json"))
        plan["drop_folders"] = [{"id": "gone", "name": "Gone"}]
        with open(self.path("final_plan.json"), "w") as f:
            json.dump(plan, f)
        self.assertNotIn("Gone", self.bwtidy("final", "apply", "--yes"))

    def test_the_question_before_each_apply(self):
        for command, action, question in (
                ("folders", "apply", "Move 14 items?"),
                ("folders", "revert", "Move 14 items back?"),
                ("rename", "apply", "Rename 3 items?"), ("rename", "revert", "Put 3 names back?"),
                ("merge", "apply", "Update 1 and trash 3?"),
                ("final", "apply", "Make these changes?")):
            if action != "revert":
                self.bwtidy(command, "plan")
            out = self.at_terminal(command, action, answer="no")
            self.assertIn(f"\n{question} Type yes to continue: Stopped. Nothing was changed.", out)
            self.bwtidy(command, action, "--yes")


class Patched(Sandbox):
    """Commands run inside this process, whatever the mode, with a part replaced."""

    def run_here(self, *args, env=None):
        p = bwtidy_in_process(args, self.dir, env or self.env, subprocess.DEVNULL)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout, p.stderr

    def resolver(self, *alive):
        self.asked = []

        def getaddrinfo(host, port):
            self.asked.append(host)
            if host not in alive:
                raise OSError("no such host")
        return mock.patch("socket.getaddrinfo", getaddrinfo)

    def test_dead_asks_about_each_public_host_once(self):
        with self.resolver("github.com", "www.paypal.com", "store.steampowered.com",
                           "www.amazon.com", "amazon.com", "www.reddit.com", "mail.proton.me",
                           "forum.example.org", "panel.old-webhost.example"):
            out, _ = self.run_here("dead", "--dns")
        self.assertTrue(out.startswith("Resolving 11 domains through your DNS resolver ...\n"))
        self.assertEqual((len(self.asked), len(set(self.asked))), (11, 11))
        self.assertNotIn("10.0.0.1", self.asked)
        self.assertNotIn("No DNS check was made", out)
        self.assertIn("\n  B    2  Domain no longer resolves\n", out)
        md = self.read("cleanup.md")
        self.assertIn("- [ ] **NAS (old port)**: port 8447 is no longer served on home.arpa; "
                      "nas.home.arpa does not resolve  \n", md)
        self.assertIn("- [ ] **Shut Down Store**: shut-down-store.example does not resolve  \n", md)

    def test_merge_trashes_a_listed_domain_only_while_it_does_not_resolve(self):
        for alive, trashed in (((), ["Old Webhost", "Shut Down Store"]),
                               (("shut-down-store.example",), ["Old Webhost"])):
            with self.resolver(*alive):
                out, _ = self.run_here("merge", "plan", "--dns")
            self.assertEqual(self.asked, ["shut-down-store.example"])
            self.assertIn("Resolving 1 listed domain through your DNS resolver ...\n", out)
            deletes = json.loads(self.read("merge_plan.json"))["deletes"]
            self.assertEqual([d["name"] for d in deletes], trashed)

    def test_a_model_that_fails_leaves_everything_where_it_is(self):
        def change(state):
            state["folders"].append({"object": "folder", "id": "unc", "name": "Uncategorized"})
            state["items"][6].update(folderId="unc")
        self.edit_vault(change)
        with mock.patch.object(model, "ask", side_effect=ValueError("bad reply")):
            out, err = self.run_here("rename", "plan")
            self.assertEqual(err, "    failed (ValueError): the model named nothing in this batch, "
                                  "so only the fixed rules apply to it\n")
            # Without the model only the copy marks go, by fixed rules.
            self.assertIn("\n2 of 16 items would be renamed:\n"
                          "  Amazon (old)                           -> Amazon (alex)\n"
                          "  GitHub (copy)                          -> GitHub\n", out)
            _, err = self.run_here("final", "plan")
            self.assertEqual(err, "    failed (ValueError), these stay where they are\n")
            self.assertEqual(json.loads(self.read("final_plan.json"))["moves"], [])

    def test_what_is_said_while_a_batch_is_asked_for_again(self):
        self.edit_vault(lambda s: s.update(items=[{**s["items"][6], "name": "mute"},
                                                  s["items"][0]]))
        _, err = self.run_here("folders", "plan")
        self.assertEqual(err, "".join(
            f"    reply covered {got} of {want}, try {n} of 3\n"
            for got, want in ((1, 2), (0, 1)) for n in (1, 2, 3)))
        with mock.patch.object(model, "ask", side_effect=OSError("down")):
            _, err = self.run_here("folders", "plan")
        self.assertEqual(err, "".join(f"    batch failed (OSError), try {n} of 3\n"
                                      for _ in range(3) for n in (1, 2, 3)))


if __name__ == "__main__":
    unittest.main()
