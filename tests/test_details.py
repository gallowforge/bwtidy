"""
Boundaries, exact wording and what happens to the second item of a list: the
small things a wrong character in the code would change without any other test
noticing.
"""
import contextlib
import hashlib
import io
import json
import os
import re
import tempfile
import unittest
from unittest import mock

from helpers import Sandbox, add_every_type_and_an_organisation
from test_units import login

from bwtidy import audit, config, dead, dupes, export, fix, folders, merge, model, rename, urls
from bwtidy.text import cut


def printed(run, *args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        run(*args)
    return out.getvalue()


class Config(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)

    def load(self, content, name="bwtidy.json", **env):
        with open(name, "w") as f:
            f.write(content)
        kept = {k: v for k, v in os.environ.items() if k != "BWTIDY_CONFIG"}
        with mock.patch.dict(os.environ, {**kept, **env}, clear=True):
            return config.load()

    def test_bwtidy_json_in_this_folder_is_read_without_being_asked(self):
        self.assertEqual(self.load('{"to_note": ["Wi-Fi"]}')["to_note"], ["Wi-Fi"])

    def test_every_refusal_says_what_is_wrong(self):
        for content, message in {
                "[]": "my.json: expected a JSON object.",
                '{"b": 1, "a": 2}': "my.json: unknown key(s): a, b",
                '{"add_url": []}': "my.json: add_url must be an object.",
                '{"to_note": {}}': "my.json: to_note must be a list."}.items():
            with self.assertRaises(SystemExit) as stop:
                self.load(content, "my.json", BWTIDY_CONFIG="my.json")
            self.assertEqual(stop.exception.code, message)
        with self.assertRaises(SystemExit) as stop:
            self.load("{", "my.json", BWTIDY_CONFIG="my.json")
        self.assertRegex(stop.exception.code, "^Cannot read my.json: ")


class Reports(unittest.TestCase):
    def test_a_login_without_a_password_does_not_end_the_search_for_duplicates(self):
        items = [login("empty", password=None), login("a", iid="1"), login("b", iid="2")]
        cfg = {"decommissioned": {}, "private_host": {}, "dns_false_positives": []}
        self.assertEqual(dead.evidence(items, cfg, None)[0], {"2": "A"})

    def dupes(self, *items):
        with mock.patch.object(dupes.vault, "require_unlocked"), \
                mock.patch.object(dupes.vault, "items", return_value=list(items)):
            return printed(dupes.run, None)

    def test_the_largest_group_is_shown_first_and_an_empty_tier_is_passed_over(self):
        out = self.dupes(
            *(login(f"small {n}", "https://a.example", password=str(n)) for n in range(2)),
            *(login(f"large {n}", "https://b.example", password=str(n)) for n in range(3)))
        self.assertNotIn("SAME PASSWORD", out)
        self.assertLess(out.index("b.example  [alex]"), out.index("a.example  [alex]"))
        self.assertIn("5 logins scanned. 3 entries would go", out)

    def test_one_entry_is_singular(self):
        out = self.dupes(*(login(n, "https://a.example") for n in "ab"))
        self.assertIn("2 logins scanned. 1 entry would go", out)

    def test_one_class_is_singular_in_the_audit(self):
        items = [login("a", password="abc"), login("b", password="abc1")]
        with mock.patch.object(audit.vault, "require_unlocked"), \
                mock.patch.object(audit.vault, "folders", return_value={}), \
                mock.patch.object(audit.vault, "items", return_value=items):
            out = printed(audit.run, None)
        self.assertIn(" 3 chars, 1 class  a\n", out)
        self.assertIn(" 4 chars, 2 classes  b\n", out)

    def test_an_export_may_name_its_collection_without_a_list(self):
        self.assertEqual(export._normalise({"collectionIds": "c1"}, 0)["collectionIds"], ["c1"])
        self.assertEqual(export._normalise({"collectionIds": ["c1", "c2"]}, 0)["collectionIds"],
                         ["c1", "c2"])

    def test_a_blank_address_is_no_address(self):
        self.assertEqual(urls.uris(login("a", [None, " ", " https://a.example "])),
                         ["https://a.example"])
        self.assertEqual(urls.parse("https:///path"), ("", None, "path"))
        self.assertEqual(urls.parse("https://a.example/X/shopX/"), ("a.example", None, "X/shopX"))


class Folders(unittest.TestCase):
    def test_the_model_must_answer_in_this_shape(self):
        self.assertEqual(folders.schema(["Work", "Email"]), {
            "type": "object", "additionalProperties": False, "required": ["assignments"],
            "properties": {"assignments": {"type": "array", "items": {
                "type": "object", "additionalProperties": False, "required": ["id", "folder"],
                "properties": {"id": {"type": "string"},
                               "folder": {"type": "string", "enum": ["Work", "Email"]}}}}}})

    def test_the_folders_are_listed_one_per_line(self):
        entry = {"id": "1", "name": "n", "username": "u", "hostname": "h"}
        with mock.patch.object(model, "ask", return_value={"assignments": []}) as ask:
            folders.classify([entry], ["Work", "Email"])
        self.assertIn("(choose one, verbatim):\n- Work\n- Email\n\nENTRIES:", ask.call_args[0][3])

    def test_a_blank_folder_name_in_the_settings_is_ignored(self):
        with mock.patch.object(config, "load", return_value={"folders": ["Work", " ", ""]}):
            self.assertEqual(folders.allowed_folders(), ["Work", "Uncategorized"])

    def test_both_halves_of_a_batch_get_the_same_number_of_tries(self):
        batch = [{"id": i} for i in "ab"]
        with mock.patch.object(folders, "classify", return_value=[]) as classify, \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(folders.classify_validated(batch, ["Work"], 1),
                             {"a": "Uncategorized", "b": "Uncategorized"})
        self.assertEqual(classify.call_count, 3)

    def test_a_fingerprint_is_the_same_whatever_the_order_of_the_keys(self):
        # Written out, because a file from an earlier version must still verify.
        want = hashlib.sha256('salt{"fields": [], "notes": "é"}'.encode()).hexdigest()
        for item in ({"id": "1", "notes": "é", "fields": []},
                     {"fields": [], "name": "x", "notes": "é", "id": "1"}):
            self.assertEqual(folders.secret_fingerprint("salt", [item]), {"1": want})


class Model(unittest.TestCase):
    URL = "http://localhost:9/v1"

    def refusal(self, reply, want=""):
        env = {k: v for k, v in os.environ.items() if k not in ("BWTIDY_MODEL", "LMSTUDIO_MODEL")}
        env.update(BWTIDY_MODEL_URL=self.URL, **({"BWTIDY_MODEL": want} if want else {}))
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(model, "_chosen", None), \
                mock.patch.object(model, "_OPENER") as opener:
            opener.open.side_effect = [reply]
            with self.assertRaises(SystemExit) as stop:
                model.require_model()
        opener.open.assert_called_once_with(f"{self.URL}/models", timeout=10)
        return stop.exception.code

    def test_every_refusal_says_what_to_do(self):
        def offers(*ids):
            return io.BytesIO(json.dumps({"data": [{"id": i} for i in ids]}).encode())
        self.assertEqual(self.refusal(ConnectionRefusedError()),
                         f"Cannot reach a model server at {self.URL} (ConnectionRefusedError).\n"
                         "Start the local server of LM Studio, Ollama or llama.cpp, and set "
                         "BWTIDY_MODEL_URL if it is not on that address.")
        self.assertEqual(self.refusal(offers()),
                         f"The server at {self.URL} has no model loaded. Load one first.")
        self.assertEqual(self.refusal(offers("a", "b")),
                         f"The server at {self.URL} offers 2 models:\n  a\n  b\n"
                         "Pick one: export BWTIDY_MODEL=<name>")
        self.assertEqual(self.refusal(offers("a", "b"), "c"),
                         f"Model c is not available at {self.URL}. Available:\n  a\n  b")

    def test_a_remote_address_is_refused_with_the_way_out(self):
        with mock.patch.dict(os.environ, {"BWTIDY_MODEL_URL": "http://model.example/v1"}), \
                self.assertRaises(SystemExit) as stop:
            os.environ.pop("BWTIDY_ALLOW_REMOTE_LLM", None)
            model.endpoint()
        self.assertEqual(stop.exception.code,
                         "Refusing to send vault metadata to http://model.example/v1: not a "
                         "loopback address. Set BWTIDY_ALLOW_REMOTE_LLM=1 if that host is yours.")

    def test_a_reply_may_take_ten_minutes_and_a_batch_of_names_fifteen(self):
        body = json.dumps({"choices": [{"message": {"content": '{"renames": []}'}}]}).encode()
        with mock.patch.object(model, "_OPENER") as opener, \
                mock.patch.object(model, "endpoint", return_value=self.URL):
            opener.open.side_effect = lambda *_, **__: io.BytesIO(body)
            model.ask("x", {}, "s", "u")
            rename.propose([("a.example", [login("x" * 60, "https://a.example", iid="1")])])
        self.assertEqual([c.kwargs["timeout"] for c in opener.open.call_args_list], [600, 900])
        asked = json.loads(opener.open.call_args[0][0].data)["messages"][1]["content"]
        self.assertIn(f"current={'x' * 50!r} |", asked)


class Names(unittest.TestCase):
    def test_two_long_names_that_are_equal_get_a_whole_number(self):
        for size in (36, 37, 39, 40, 41, 60):
            items = [login("x" * size, "https://a.example", iid=str(n)) for n in range(4)]
            for it in items:
                it["login"]["username"] = None
            first, *others = [it["name"] for it in items]
            got = {r["id"]: r["to"] for r in rename.build_plan(items, {})}
            names = [got.get(it["id"], it["name"]) for it in items]
            self.assertEqual(names[0], first)
            self.assertEqual(len(set(names)), 4, names)
            for name in names[2:]:
                self.assertRegex(name, r"^x{36} \([234]\)$")
            self.assertTrue(all(len(n) <= 40 for n in names[1:]), names)

    def test_no_space_is_left_where_a_name_was_cut(self):
        self.assertEqual(rename.numbered("x" * 35 + " yyyyy", 2), "x" * 35 + " (2)")

    def test_the_number_goes_up_by_one_until_it_is_free(self):
        items = [login(n, user=None, iid=str(k)) for k, n in enumerate(("s", "s ", " s", "s  "))]
        proposed = {"0": "S (4)", "1": "S (2)", "2": "S", "3": "S"}
        self.assertEqual([r["to"] for r in rename.build_plan(items, proposed)],
                         ["S (4)", "S (2)", "S", "S (3)"])

    def test_a_cut_ends_with_a_whole_word_and_a_closed_bracket(self):
        for text, room, want in (("Shop", 4, "Shop"), ("Shops", 4, ""), ("My Shop", 6, "My"),
                                 ("Shopping", 5, ""), ("FedEX north", 6, "FedEX"),
                                 ("My Shop", 2, "My"), ("My Shop", 3, "My"),
                                 ("Shop (UK) north", 12, "Shop (UK)"),
                                 ("Shop (UK north)", 11, "Shop"),
                                 ("Shop (UK) (north east)", 17, "Shop (UK)"),
                                 ("sign-in/now", 9, "sign-in"), ("", 5, "")):
            self.assertEqual(cut(text, room), want, (text, room))

    def test_a_detail_that_does_not_fit_whole_is_not_used(self):
        def second(name, *users):
            items = [login(name, "https://a.example", user, iid=str(n))
                     for n, user in enumerate(users)]
            return rename.build_plan(items, {})[0]["to"]
        # 28 + " (samantha)" is 39, 30 + " (samantha)" is 41.
        self.assertEqual(second("x" * 28, "kim", "samantha"), "x" * 28 + " (samantha)")
        self.assertEqual(second("x" * 29, "kim", "samantha"), "x" * 29 + " (samantha)")
        self.assertEqual(second("x" * 30, "kim", "samantha"), "x" * 30 + " (2)")
        # The name gives way at the end of a word.
        self.assertEqual(second("The Example Company Customer Portal Shop", "kim", "samantha"),
                         "The Example Company Customer Portal (2)")

    def test_fix_stays_within_forty_characters_when_it_adds_a_number(self):
        for name in ("The Example Company Customer Portal Shop", "x" * 40, "x" * 60, "x" * 38):
            got = self.repair(*((name, "https://a.example", "sam", name) for _ in range(4)))
            self.assertEqual(got[0], name)
            self.assertEqual(len(set(got)), 4, got)
            self.assertTrue(all(len(n) <= 40 for n in got[1:]), got)
            self.assertEqual([n[-4:] for n in got[1:]], [" (2)", " (3)", " (4)"])

    def test_quotes_are_stripped_from_a_name_and_nothing_else(self):
        self.assertEqual(rename.sane('"Xbox"'), "Xbox")
        self.assertEqual(rename.sane("FedEX"), "FedEX")

    def repair(self, *rows):
        items = [login(name, uri, user, iid=str(n)) for n, (name, uri, user, _) in enumerate(rows)]
        return list(fix.repair(items, {str(n): row[3] for n, row in enumerate(rows)}).values())

    def test_a_proposal_with_nothing_left_falls_back_to_the_present_name(self):
        self.assertEqual(self.repair(("My shop", "https://a.example", "sam", "(sam")), ["My shop"])

    def test_a_detail_two_entries_share_is_not_enough(self):
        site = "https://a.example"
        self.assertEqual(self.repair(("a", site, "sam", "Shop"), ("b", site, "sam", "Shop"),
                                     ("c", site, "kim", "Shop")),
                         ["Shop (sam)", "Shop (a.example)", "Shop (kim)"])

    def test_a_host_that_makes_exactly_forty_characters_is_used(self):
        site, base = "https://a.example", "x" * 28          # 28 + " (a.example)" is 40
        self.assertEqual(self.repair(("a", site, "sam", base), ("b", site, "sam", base)),
                         [base + " (a.example)", base])


class Lists(Sandbox):
    """Long lists are cut short on the screen, and say so only when they are."""

    def many(self, count, name):
        self.edit_vault(lambda s: s.update(items=[
            login(name(n), f"https://site{n}.example", iid=f"id-{n}") for n in range(count)]))

    def test_rename_plan_and_fix(self):
        for count, more in ((30, ()), (31, ("fix",)), (45, ("fix",)), (46, ("fix", "plan"))):
            self.many(count, lambda n: f"mysite{n}")
            out = self.bwtidy("rename", "plan")
            self.assertIn(f"{count} of {count} items would be renamed", out)
            self.assertEqual("  ... 1 more in rename_plan.json\n" in out, "plan" in more)
            self.assertEqual("  ... " in out, "plan" in more)
            plan = json.loads(self.read("rename_plan.json"))
            for r in plan["renames"]:
                r["to"] += " (2)"
            with open(self.path("rename_plan.json"), "w") as f:
                json.dump(plan, f)
            out = self.bwtidy("fix", "--dry-run")
            self.assertIn(f"{count} repaired", out)
            self.assertEqual(f"  ... {count - 30} more\n" in out, "fix" in more)
            self.assertEqual("  ... " in out, "fix" in more)

    def test_polish(self):
        for count in (25, 26):
            self.many(count, lambda n: f"mysite{n}")
            out = self.bwtidy("polish")
            self.assertIn(f"NAMES WORTH A SECOND LOOK ({count})", out)
            self.assertEqual("  ... 1 more\n" in out, count == 26)
            self.assertEqual("  ... " in out, count == 26)

    def test_which_names_are_worth_a_second_look(self):
        listed = ["Shop.COM", "abcde", "Shop (port 81)"]
        items = [login(n, "https://a.example", iid=n) for n in [*listed, "abcd", "Shop", "X (81)"]]
        self.edit_vault(lambda s: s.update(items=items))
        out = self.bwtidy("polish")
        self.assertIn("NAMES WORTH A SECOND LOOK (3)\n"
                      + "".join(f"  {n}\n" for n in sorted(listed)) + "\n", out)

    def test_polish_lists_the_most_repeated_name_first(self):
        self.edit_vault(lambda s: s.update(items=[
            login(n, "https://a.example", iid=str(k)) for k, n in enumerate("AABBBCC")]))
        self.assertIn("DUPLICATE NAMES\n  B  x3\n  A  x2\n  C  x2\n", self.bwtidy("polish"))

    def test_a_long_name_is_cut_so_that_the_columns_stay_straight(self):
        long = "Q" * 60
        self.edit_vault(lambda s: (
            s["folders"].append({"id": "u", "name": "Uncategorized"}),
            s.update(items=[
                login(f"{long} (old)", "https://steam.example", iid="1", password="a",
                      folderId="u"),
                login(f"{long} (copy)", "https://steam.example", iid="2", password="b"),
                login(f"{long} gone", "https://dead.example", iid="3", user="kim"),
                login(f"{long} bare", iid="4", user="kim")])))
        with open(self.path("bwtidy.json"), "w") as f:
            json.dump({"dead_domains": ["dead.example"],
                       "add_url": {f"{long} bare": "https://bare.example"}}, f)
        self.env = dict(self.env, BWTIDY_CONFIG=self.path("bwtidy.json"))

        def widths(*args):
            return {len(q) for q in re.findall("Q{20,}", self.bwtidy(*args))}
        self.assertEqual(widths("audit"), {28})
        self.assertEqual(widths("dupes"), {34})
        self.assertEqual(widths("final", "plan"), {38})
        self.assertEqual(widths("merge", "plan"), {38})
        self.assertEqual(widths("folders", "plan"), set())
        self.assertEqual(widths("folders", "apply", "--yes"), {38})
        self.assertEqual(widths("folders", "revert", "--yes"), {38})
        self.assertEqual(widths("rename", "plan"), {36, 38, 60})     # the new name is shown whole
        plan = json.loads(self.read("rename_plan.json"))
        for r in plan["renames"]:
            r["to"] = "Q" * 50 + f" {r['id']} (7)"
        with open(self.path("rename_plan.json"), "w") as f:
            json.dump(plan, f)
        self.assertEqual(widths("rename", "apply", "--yes"), {38, 50})
        self.assertEqual(widths("rename", "revert", "--yes"), {38, 60})
        self.assertEqual(widths("fix"), {44, 50})


class Wording(Sandbox):
    def test_a_step_without_its_plan_names_the_command_that_makes_it(self):
        for step, file, command in ((("folders", "revert"), "plan.json", "folders"),
                                    (("folders", "verify"), "fingerprint.json", "folders"),
                                    (("rename", "revert"), "rename_plan.json", "rename"),
                                    (("fix",), "rename_plan.json", "rename")):
            self.assertIn(f"No {file} here. Run: bwtidy {command} plan\n",
                          self.bwtidy(*step, ok=False), step)

    def test_verify_does_not_pass_when_an_item_is_gone(self):
        self.bwtidy("folders", "plan")
        self.edit_vault(lambda s: s["items"].pop())
        out = self.bwtidy("folders", "verify", ok=None)
        self.assertEqual((out, self.code), ("FAIL: 1 item missing from the vault\n", 1))
        self.edit_vault(lambda s: s["items"][0]["login"].update(password="other"))
        out = self.bwtidy("folders", "verify", ok=None)
        self.assertEqual((out, self.code), ("FAIL: 1 item missing from the vault\n"
                                            "FAIL: altered credentials in 1 item\n", 1))

    def test_an_answer_that_does_not_cover_the_vault_writes_nothing(self):
        with mock.patch.object(folders, "classify_validated", return_value={}), \
                mock.patch.object(folders.vault, "items", return_value=[login("a")]), \
                mock.patch.object(folders.vault, "folders", return_value={}), \
                mock.patch.object(folders.vault, "require_unlocked"), \
                mock.patch.object(folders.model, "require_model"), \
                mock.patch.object(folders.store, "require_private_cwd"), \
                mock.patch.object(folders.store, "write_json") as write, \
                contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as stop:
            folders.cmd_plan(None)
        self.assertEqual(stop.exception.code,
                         "The model's answers do not cover the vault. Nothing was written.")
        write.assert_not_called()

    def test_fix_does_not_mention_the_organisation_again(self):
        self.edit_vault(add_every_type_and_an_organisation)
        self.assertIn("organisation", self.bwtidy("rename", "plan"))
        self.assertNotIn("organisation", self.bwtidy("fix"))

    def test_the_first_heading_has_no_blank_line_above_it(self):
        gone = [{"name": "Shop", "reason": "gone"}]
        kept = [{"keep_name": "a", "urls": ["a.example"], "drop": [{"name": "b"}]}]
        self.assertTrue(printed(merge.show, [], gone).startswith("MOVE TO THE TRASH (1)\n"))
        self.assertIn("trashes: b\n\nMOVE TO THE TRASH (1)\n", printed(merge.show, kept, gone))


class Merges(Sandbox):
    def two_pairs(self):
        self.edit_vault(lambda s: s.update(items=[
            login(f"{site} {n}", [f"https://{site}.example/{n}"], iid=f"{site}{n}")
            for site in "ab" for n in (1, 2)]))

    def test_the_copies_of_every_group_are_counted(self):
        self.two_pairs()
        out = self.bwtidy("merge", "plan")
        self.assertIn("4 items now, 2 after apply.", out)
        self.assertEqual(len(json.loads(self.read("merge_plan.json"))["seen"]), 4)
        self.assertIn("\n2 entries to update, 2 to move", self.bwtidy("merge", "apply", "--yes"))
        self.assertEqual(len(self.live()), 2)

    def test_polish_needs_a_merge_backup_and_does_not_need_the_plan(self):
        self.two_pairs()
        self.bwtidy("folders", "plan")
        self.bwtidy("folders", "apply", "--yes")
        self.assertIn("No merge backup here", self.bwtidy("polish"))
        self.bwtidy("merge", "plan")
        self.bwtidy("merge", "apply", "--yes")
        self.bwtidy("folders", "revert", "--yes")               # a newer backup of another kind
        os.remove(self.path("merge_plan.json"))
        self.assertRegex(self.bwtidy("polish"),
                         r"MERGE INTEGRITY \(against backups/backup-merge-\S+, 4 items\)")


if __name__ == "__main__":
    unittest.main()
