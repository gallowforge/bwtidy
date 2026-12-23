"""
What a reviewer of a vault tool looks for first: where the session key and the
secrets can end up, who can read what is written, and when the tool refuses.
"""
import base64
import http.server
import json
import os
import stat
import threading
import unittest

import fake_lmstudio
from helpers import (
    FULL_PASS,
    ORG,
    SESSION,
    Sandbox,
    add_every_type_and_an_organisation,
    sample_secrets,
)

# Every command that changes the vault or deletes files, with the commands
# that have to run before it.
WRITERS = {
    ("folders", "apply"): [("folders", "plan")],
    ("folders", "revert"): [("folders", "plan"), ("folders", "apply", "--yes")],
    ("rename", "apply"): [("rename", "plan")],
    ("rename", "revert"): [("rename", "plan"), ("rename", "apply", "--yes")],
    ("merge", "apply"): [("merge", "plan")],
    ("final", "apply"): [("final", "plan")],
    ("restore",): [("merge", "plan"), ("merge", "apply", "--yes")],
    ("clean",): [("merge", "plan")],
}
APPLIES = ["folders", "rename", "merge", "final"]


def mode(path):
    return stat.S_IMODE(os.lstat(path).st_mode)


class SessionKey(Sandbox):
    def test_never_on_a_command_line(self):
        self.full_pass()
        calls = self.bw_calls()
        self.assertGreater(len(calls), 100)
        for argv in calls:
            self.assertNotIn("--session", argv)
            self.assertNotIn(SESSION, " ".join(argv))

    def test_never_printed_and_never_written_to_disk(self):
        out = self.full_pass()
        self.assertNotIn(SESSION, out)
        for folder, _, files in os.walk(self.dir):
            for name in files:
                with open(os.path.join(folder, name), "rb") as f:
                    self.assertNotIn(SESSION.encode(), f.read(), name)

    def test_never_in_an_error_message(self):
        # The fake fails the way a real client might: by quoting what it was given.
        out = self.bwtidy("audit", ok=False, env=dict(self.env, BW_FAKE_FAIL="list items"))
        self.assertIn("bw list items failed", out)
        self.assertNotIn(SESSION, out)


class ItemData(Sandbox):
    def test_never_on_a_command_line(self):
        self.full_pass()
        secrets = sample_secrets()
        encoded = [base64.b64encode(s.encode()).decode().rstrip("=")[:-2] for s in secrets]
        writes = self.writes()
        self.assertGreater(len(writes), 40)
        for argv in self.bw_calls():
            line = " ".join(argv)
            for secret in secrets + encoded:
                self.assertNotIn(secret, line)
            # Nothing longer than an item id is ever an argument.
            self.assertLessEqual(max(map(len, argv)), 36, argv)

    def test_a_failing_write_prints_no_item_data_and_names_the_backup(self):
        self.bwtidy("folders", "plan")
        out = self.bwtidy("folders", "apply", "--yes", ok=False,
                          env=dict(self.env, BW_FAKE_FAIL="edit item"))
        self.assertIn("bw edit item failed: Something went wrong.", out)
        self.assertIn("Stopped after 0 of 14 moves. Undo with: bwtidy restore backups/", out)
        for secret in sample_secrets():
            self.assertNotIn(secret, out)
        self.assertNotIn("eyJ", out)                 # no base64 JSON either

    def test_no_report_or_plan_output_shows_a_secret(self):
        out = self.full_pass()
        for secret in sample_secrets():
            self.assertNotIn(secret, out)

    def test_only_backups_hold_secrets(self):
        self.full_pass()
        secrets = sample_secrets()
        for name in ("plan.json", "fingerprint.json", "rename_plan.json", "merge_plan.json",
                     "final_plan.json", "cleanup.md"):
            text = self.read(name)
            for secret in secrets:
                self.assertNotIn(secret, text, name)
        backups = os.listdir(self.path("backups"))
        self.assertTrue(any("Tr4in-Lamp-Orbit-Velvet-92" in self.read("backups", b)
                            for b in backups))

    def test_secrets_inside_a_url_are_never_shown_or_sent_to_the_model(self):
        def add(state):
            for n in (0, 1):                         # github.com and its copy
                state["items"][n]["login"]["uris"] = [{
                    "uri": "https://alex:INVENTED-URL-PASSWORD@github.com/x?token=INVENTED-TOKEN"
                           "#INVENTED-FRAGMENT", "match": None}]
            state["items"][12]["login"]["uris"] = [{"uri": "INVENTED not a url", "match": None}]
        self.edit_vault(add)
        fake_lmstudio.REQUESTS.clear()
        out = self.full_pass() + self.read("cleanup.md")
        self.assertNotIn("INVENTED", out)
        self.assertIn("github.com/x", out)           # the host and path are still shown
        sent = "\n".join(m["content"] for r in fake_lmstudio.REQUESTS for m in r["messages"])
        self.assertNotIn("INVENTED", sent)
        for name in ("plan.json", "rename_plan.json", "merge_plan.json", "final_plan.json"):
            self.assertNotIn("INVENTED", self.read(name), name)
        # ... while the merge itself still wrote the full address to the vault
        self.assertIn("1 merged", out)
        kept = [[u["uri"] for u in it["login"]["uris"]] for it in self.live().values()
                if "INVENTED-TOKEN" in json.dumps(it)]
        self.assertTrue(kept)
        for uris in kept:
            self.assertEqual(uris, ["https://alex:INVENTED-URL-PASSWORD@github.com/x"
                                    "?token=INVENTED-TOKEN#INVENTED-FRAGMENT"])

    def test_terminal_escape_sequences_in_a_name_never_reach_the_terminal(self):
        self.edit_vault(lambda s: s["items"][2].update(
            name="PayPal\x1b[2J\x1b]0;owned\x07\u202egnp.exe"))
        out = self.bwtidy("audit") + self.bwtidy("dupes") + self.bwtidy("merge", "plan")
        for bad in ("\x1b", "\x07", "\u202e"):
            self.assertNotIn(bad, out)
        self.assertIn("PayPal?[2J", out)


    def test_an_internal_error_prints_no_traceback_and_no_vault_data(self):
        # An item without a name cannot come from a real vault; it stands in
        # for any bug that raises in the middle of a report.
        self.edit_vault(lambda s: s["items"][2].pop("name"))
        out = self.bwtidy("audit", ok=False)
        self.assertIn("bwtidy stopped on an internal error: KeyError at audit.py:", out)
        self.assertNotIn("Traceback", out)
        for secret in sample_secrets():
            self.assertNotIn(secret, out)
        debug = self.bwtidy("audit", ok=False, env=dict(self.env, BWTIDY_DEBUG="1"))
        self.assertIn("Traceback", debug)

    def test_output_of_bw_that_is_not_json_is_reported_plainly(self):
        with open(self.vault, "w") as f:
            f.write("{")                             # the fake now prints a Python error
        out = self.bwtidy("audit", ok=False)
        self.assertIn("bw list items failed", out)
        self.assertNotIn("Traceback (most recent call last):\n  File \"" + self.dir, out)


class Files(Sandbox):
    def setUp(self):
        super().setUp()
        self.old_umask = os.umask(0)                 # the most careless umask there is
        os.chmod(self.dir, 0o700)

    def tearDown(self):
        os.umask(self.old_umask)
        super().tearDown()

    def test_everything_written_is_owner_only(self):
        self.full_pass()
        ours = ["plan.json", "fingerprint.json", "rename_plan.json", "merge_plan.json",
                "final_plan.json", "cleanup.md"]
        for name in ours:
            self.assertEqual(mode(self.path(name)), 0o600, name)
        self.assertEqual(mode(self.path("backups")), 0o700)
        backups = os.listdir(self.path("backups"))
        self.assertEqual(len(backups), 6)             # one for each apply and revert
        for name in backups:
            self.assertEqual(mode(self.path("backups", name)), 0o600, name)
        leftovers = [n for n in os.listdir(self.dir) if n.endswith(".tmp")]
        self.assertEqual(leftovers, [])

    def test_a_readable_file_from_before_is_replaced_by_a_private_one(self):
        for name in ("plan.json", "cleanup.md"):
            with open(self.path(name), "w") as f:
                f.write("old")
            os.chmod(self.path(name), 0o644)
        self.bwtidy("folders", "plan")
        self.bwtidy("dead")
        self.assertEqual(mode(self.path("plan.json")), 0o600)
        self.assertEqual(mode(self.path("cleanup.md")), 0o600)

    def test_a_wide_open_backups_folder_is_tightened(self):
        os.mkdir(self.path("backups"), 0o755)
        self.bwtidy("merge", "plan")
        self.bwtidy("merge", "apply", "--yes")
        self.assertEqual(mode(self.path("backups")), 0o700)

    def test_backups_are_never_written_through_a_symlink(self):
        os.mkdir(self.path("elsewhere"))
        os.symlink(self.path("elsewhere"), self.path("backups"))
        self.bwtidy("merge", "plan")
        out = self.bwtidy("merge", "apply", "--yes", ok=False)
        self.assertIn("is not a real folder", out)
        self.assertEqual(os.listdir(self.path("elsewhere")), [])
        self.assertEqual(self.writes(), [])

    def test_a_plan_is_never_written_through_a_symlink(self):
        with open(self.path("target.txt"), "w") as f:
            f.write("untouched")
        os.symlink(self.path("target.txt"), self.path("plan.json"))
        self.bwtidy("folders", "plan")
        self.assertEqual(self.read("target.txt"), "untouched")
        self.assertFalse(os.path.islink(self.path("plan.json")))

    def test_refuses_a_folder_other_users_can_write_to(self):
        os.chmod(self.dir, 0o777)
        for command in (("dead",), ("folders", "plan"), ("merge", "apply", "--yes")):
            out = self.bwtidy(*command, ok=False)
            self.assertIn("is writable by other users (mode 777)", out)
        self.assertEqual(self.bw_calls(), [])        # refused before the vault was read
        self.bwtidy("audit")                         # the report writes nothing, so it runs

    def test_refuses_a_plan_that_someone_else_could_have_written(self):
        self.bwtidy("merge", "plan")
        os.chmod(self.path("merge_plan.json"), 0o666)
        out = self.bwtidy("merge", "apply", "--yes", ok=False)
        self.assertIn("can be written by, another user", out)
        self.assertEqual(self.writes(), [])

    def test_nothing_is_written_to_the_system_temp_directory(self):
        tmp = self.path("tmp")
        os.mkdir(tmp)
        self.full_pass(env=dict(self.env, TMPDIR=tmp, TEMP=tmp, TMP=tmp))
        self.assertEqual(os.listdir(tmp), [])


class Refusals(Sandbox):
    def fresh(self):
        """A new sandbox, for tests that go through several commands in turn."""
        self.tearDown()
        self.setUp()

    def nothing_changed(self, before):
        self.assertEqual(self.writes(), [])
        self.assertEqual(before, self.snapshot())
        self.assertFalse(os.path.exists(self.path("backups")))

    def test_without_a_session(self):
        env = dict(self.env)
        del env["BW_SESSION"]
        for command in (("audit",), ("folders", "plan"), ("merge", "apply", "--yes")):
            out = self.bwtidy(*command, ok=False, env=env)
            self.assertIn("BW_SESSION is not set. Unlock the vault first:", out)
        self.assertEqual(self.bw_calls(), [])

    def test_with_a_locked_vault(self):
        before = self.snapshot()
        self.bwtidy("merge", "plan")
        env = dict(self.env, BW_FAKE_STATUS="locked")
        for command in (("audit",), ("dupes",), ("dead",), ("folders", "plan"),
                        ("rename", "plan"), ("merge", "apply", "--yes"), ("restore", "--yes"),
                        ("polish",), ("final", "plan")):
            out = self.bwtidy(*command, ok=False, env=env)
            self.assertIn("The vault is locked, or BW_SESSION has expired.", out)
        self.nothing_changed(before)
        self.assertFalse(os.path.exists(self.path("cleanup.md")))

    def test_when_not_logged_in(self):
        env = dict(self.env, BW_FAKE_STATUS="unauthenticated")
        self.assertIn("bw is not logged in. Run: bw login",
                      self.bwtidy("audit", ok=False, env=env))

    def test_when_bw_is_not_installed(self):
        empty = self.path("no-programs")
        os.mkdir(empty)
        out = self.bwtidy("audit", ok=False, env=dict(self.env, PATH=empty))
        self.assertIn("The Bitwarden CLI `bw` is not on PATH.", out)

    def test_an_item_changed_between_plan_and_apply(self):
        for command in APPLIES:
            with self.subTest(command=command):
                self.fresh()
                self.bwtidy(command, "plan")
                # Another client changes the password of an item the plan touches.
                name = "Corner Shop" if command == "final" else "github.com"
                touched = next(n for n, it in enumerate(self.state()["items"])
                               if it["name"] == name)
                self.edit_vault(lambda s, n=touched: s["items"][n]["login"].update(
                    password="changed-elsewhere"))
                before = self.snapshot()
                out = self.bwtidy(command, "apply", "--yes", ok=False)
                self.assertIn(f"changed since the plan: {name}", out)
                self.assertIn("1 changed and 0 disappeared since the plan was made. "
                              "Nothing was changed.", out)
                self.assertIn(f"Run: bwtidy {command} plan", out)
                self.nothing_changed(before)

    def test_an_item_deleted_between_plan_and_apply(self):
        self.bwtidy("merge", "plan")
        self.edit_vault(lambda s: s["items"].pop(1))            # GitHub (copy)
        before = self.snapshot()
        out = self.bwtidy("merge", "apply", "--yes", ok=False)
        self.assertIn("0 changed and 1 disappeared since the plan was made.", out)
        self.nothing_changed(before)

    def test_a_plan_edited_to_name_another_item_is_refused(self):
        # Editing a plan may take steps out. It may not point a step at an item
        # the plan never recorded, because nothing proves that item is unchanged.
        self.bwtidy("merge", "plan")
        with open(self.path("merge_plan.json")) as f:
            plan = json.load(f)
        paypal = self.by_name()["PayPal"]["id"]
        self.assertNotIn(paypal, plan["seen"])
        plan["deletes"].append({"id": paypal, "name": "PayPal", "reason": "added by hand"})
        with open(self.path("merge_plan.json"), "w") as f:
            json.dump(plan, f)
        before = self.snapshot()
        out = self.bwtidy("merge", "apply", "--yes", ok=False)
        self.assertIn("The plan names an item it was not made for", out)
        self.assertIn("Nothing was changed.", out)
        self.nothing_changed(before)

    def test_a_plan_with_a_step_taken_out_still_applies(self):
        self.bwtidy("merge", "plan")
        with open(self.path("merge_plan.json")) as f:
            plan = json.load(f)
        plan["deletes"] = [d for d in plan["deletes"] if d["name"] != "Old Webhost"]
        with open(self.path("merge_plan.json"), "w") as f:
            json.dump(plan, f)
        self.bwtidy("merge", "apply", "--yes")
        self.assertIn("Old Webhost", self.by_name())
        self.assertNotIn("Shut Down Store", self.by_name())

    def test_a_plan_from_another_command_or_version(self):
        self.bwtidy("rename", "plan")
        os.replace(self.path("rename_plan.json"), self.path("merge_plan.json"))
        out = self.bwtidy("merge", "apply", "--yes", ok=False)
        self.assertIn("was not written by `bwtidy merge plan` of this version", out)
        with open(self.path("plan.json"), "w") as f:
            f.write("[]")                            # the 1.0 format
        os.chmod(self.path("plan.json"), 0o600)
        out = self.bwtidy("folders", "apply", "--yes", ok=False)
        self.assertIn("was not written by `bwtidy folders plan` of this version", out)
        self.assertEqual(self.writes(), [])

    def test_no_plan(self):
        for command in APPLIES:
            out = self.bwtidy(command, "apply", "--yes", ok=False)
            self.assertIn(f"Run: bwtidy {command} plan", out)
        self.assertIn("No backup in ./backups.", self.bwtidy("restore", "--yes", ok=False))

    def test_every_writer_stops_at_a_dry_run(self):
        for command, first in WRITERS.items():
            with self.subTest(command=command):
                self.fresh()
                for step in first:
                    self.bwtidy(*step)
                before, calls = self.snapshot(), len(self.writes())
                files = sorted(os.listdir(self.dir))
                out = self.bwtidy(*command, "--dry-run")
                self.assertIn("Dry run: nothing was changed.", out)
                self.assertEqual(len(self.writes()), calls)
                self.assertEqual(before, self.snapshot())
                self.assertEqual(files, sorted(os.listdir(self.dir)))

    def test_every_writer_refuses_when_nobody_can_confirm(self):
        for command, first in WRITERS.items():
            with self.subTest(command=command):
                self.fresh()
                for step in first:
                    self.bwtidy(*step)
                before, calls = self.snapshot(), len(self.writes())
                files = sorted(os.listdir(self.dir))
                out = self.bwtidy(*command, ok=False)          # stdin is not a terminal
                self.assertIn("Not a terminal, so nobody can confirm this. "
                              "Nothing was changed.", out)
                self.assertEqual(len(self.writes()), calls)
                self.assertEqual(before, self.snapshot())
                self.assertEqual(files, sorted(os.listdir(self.dir)))

    def test_at_a_terminal_only_yes_goes_ahead(self):
        self.bwtidy("merge", "plan")
        before = self.snapshot()
        for answer in ("", "n", "y", "no", "yes please"):
            out = self.at_terminal("merge", "apply", answer=answer)
            self.assertIn("Update 1 and trash 3? Type yes to continue:", out)
            self.assertIn("Stopped. Nothing was changed.", out)
            self.assertNotEqual(self.code, 0)
        self.nothing_changed(before)
        out = self.at_terminal("merge", "apply", answer="yes")
        self.assertEqual(self.code, 0, out)
        self.assertEqual(len(self.live()), len(before) - 3)


class Model(Sandbox):
    def test_never_receives_a_password_totp_seed_or_note(self):
        fake_lmstudio.REQUESTS.clear()
        self.bwtidy("folders", "plan")
        self.bwtidy("rename", "plan")
        self.bwtidy("folders", "apply", "--yes")
        self.bwtidy("final", "plan")                 # asks again about Uncategorized
        kinds = [r["response_format"]["json_schema"]["name"] for r in fake_lmstudio.REQUESTS]
        self.assertEqual(sorted(set(kinds)), ["assignments", "renames"])
        self.assertGreaterEqual(len(kinds), 3)
        sent = "\n".join(m["content"] for r in fake_lmstudio.REQUESTS for m in r["messages"])
        self.assertIn("github.com", sent)            # metadata does reach the model
        for secret in sample_secrets():
            self.assertNotIn(secret, sent)

    def test_a_model_that_is_not_on_this_machine_is_refused(self):
        for name in ("BWTIDY_MODEL_URL", "LMSTUDIO_URL"):
            env = dict(self.env, **{name: "http://203.0.113.10:1234/v1"})
            env.pop("BWTIDY_MODEL_URL" if name == "LMSTUDIO_URL" else "LMSTUDIO_URL", None)
            for command in ("folders", "rename"):
                out = self.bwtidy(command, "plan", ok=False, env=env)
                self.assertIn("Refusing to send vault metadata to http://203.0.113.10:1234/v1", out)
        self.assertFalse(os.path.exists(self.path("plan.json")))
        self.assertEqual(self.bw_calls(), [])        # refused before the vault was read

    def test_proxy_settings_cannot_carry_the_request_away(self):
        # With these set, a plain urllib request to 127.0.0.1 would go to the proxy.
        env = dict(self.env, http_proxy="http://127.0.0.1:9", HTTP_PROXY="http://127.0.0.1:9",
                   all_proxy="http://127.0.0.1:9")
        self.assertIn("14 of 16 items would move", self.bwtidy("folders", "plan", env=env))

    def test_a_redirect_is_not_followed(self):
        target = self.llm_url

        class Redirect(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(307)
                self.send_header("Location", target + "/models")
                self.end_headers()
            do_POST = do_GET

            def log_message(self, *_):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            env = dict(self.env, BWTIDY_MODEL_URL=f"http://127.0.0.1:{server.server_address[1]}/v1")
            out = self.bwtidy("folders", "plan", ok=False, env=env)
        finally:
            server.shutdown()
            server.server_close()
        self.assertIn("Cannot reach a model server", out)
        self.assertEqual(self.bw_calls(), [])

    def test_the_only_model_is_used_and_several_must_be_chosen_from(self):
        self.assertIn("model: stand-in-keyword-rules", self.bwtidy("folders", "plan"))
        fake_lmstudio.MODELS = ["model-a", fake_lmstudio.MODEL]
        try:
            out = self.bwtidy("folders", "plan", ok=False)
            self.assertIn("offers 2 models:\n  model-a\n  stand-in-keyword-rules", out)
            self.assertIn("Pick one: export BWTIDY_MODEL=<name>", out)
            env = dict(self.env, BWTIDY_MODEL=fake_lmstudio.MODEL)
            self.assertIn("model: stand-in-keyword-rules", self.bwtidy("folders", "plan", env=env))
            env = dict(self.env, BWTIDY_MODEL="model-z")
            self.assertIn("Model model-z is not available",
                          self.bwtidy("folders", "plan", ok=False, env=env))
        finally:
            fake_lmstudio.MODELS = [fake_lmstudio.MODEL]

    def test_no_model_server(self):
        env = dict(self.env, BWTIDY_MODEL_URL="http://127.0.0.1:9/v1")
        self.assertIn("Cannot reach a model server at http://127.0.0.1:9/v1",
                      self.bwtidy("rename", "plan", ok=False, env=env))

    def test_a_folder_list_of_your_own(self):
        with open(self.path("bwtidy.json"), "w") as f:
            f.write('{"folders": ["Shopping", "Gaming"]}')
        env = dict(self.env, BWTIDY_CONFIG=self.path("bwtidy.json"))
        fake_lmstudio.REQUESTS.clear()
        self.bwtidy("folders", "plan", env=env)
        request = fake_lmstudio.REQUESTS[0]
        allowed = (request["response_format"]["json_schema"]["schema"]["properties"]
                   ["assignments"]["items"]["properties"]["folder"]["enum"])
        self.assertEqual(allowed, ["Shopping", "Gaming", "Uncategorized"])
        targets = {m["to"] for m in json.loads(self.read("plan.json"))["moves"]}
        self.assertLessEqual(targets, set(allowed))  # the stand-in's other answers were refused


# Loaded into every command through PYTHONPATH by Network. Any connection or
# name lookup that is not loopback is logged and refused.
EGRESS_GUARD = """
import ipaddress, os, socket

def _local(host):
    host = str(host).split("%")[0]
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False

def _block(what, host):
    with open(os.environ["BWTIDY_EGRESS_LOG"], "a") as f:
        f.write(f"{what} {host}\\n")
    raise OSError(f"egress blocked by test: {what} {host}")

_connect, _resolve = socket.socket.connect, socket.getaddrinfo

def connect(self, address):
    if self.family in (socket.AF_INET, socket.AF_INET6) and not _local(address[0]):
        _block("connect", address[0])
    return _connect(self, address)

def getaddrinfo(host, *args, **kwargs):
    if host is not None and not _local(host):
        _block("resolve", host)
    return _resolve(host, *args, **kwargs)

socket.socket.connect, socket.getaddrinfo = connect, getaddrinfo
"""


class Network(Sandbox):
    def test_nothing_leaves_the_machine_unless_dns_is_asked_for(self):
        guard, log = self.path("guard"), self.path("egress.log")
        os.mkdir(guard)
        with open(os.path.join(guard, "sitecustomize.py"), "w") as f:
            f.write(EGRESS_GUARD)
        env = dict(self.env, PYTHONPATH=guard, BWTIDY_EGRESS_LOG=log)
        self.full_pass(env=env)
        self.assertEqual(len(FULL_PASS), 21)
        self.assertFalse(os.path.exists(log), "a command tried to reach a non-loopback host")
        # The guard itself works: the opt-in DNS checks are caught by it.
        self.bwtidy("dead", "--dns", env=env)
        self.bwtidy("merge", "plan", "--dns", env=env)
        log_text = self.read("egress.log")
        self.assertIn("resolve github.com", log_text)
        self.assertIn("resolve shut-down-store.example", log_text)


class OtherPeoplesItems(Sandbox):
    def setUp(self):
        super().setUp()
        self.edit_vault(add_every_type_and_an_organisation)

    def test_every_item_type_goes_through_every_command(self):
        before = self.snapshot()
        out = self.full_pass()
        self.assertIn("PASS: all 23 items present, every credential byte-identical.", out)
        after = self.snapshot()
        for name in ("Example Bank debit card", "Alex (home address)", "Build server SSH key",
                     "Passkey only", "Door code"):
            item = next(it for it in after.values() if it["name"] == name)
            self.assertEqual({**item, "folderId": None},
                             {**before[item["id"]], "folderId": None}, name)

    def test_organisation_items_are_reported_but_never_changed(self):
        audit = self.bwtidy("audit")
        self.assertIn("github.com (team)", audit)    # the reuse across the two is found
        out = self.full_pass()
        self.assertIn("2 organisation items left alone", out)
        touched = {argv[2] for argv in self.writes() if len(argv) > 2}
        self.assertFalse(touched & {"org-twin", "org-webhost"})
        state = {i["id"]: i for i in self.state()["items"]}
        self.assertEqual(state["org-twin"]["organizationId"], ORG)
        self.assertIsNone(state["org-twin"].get("deletedDate"))
        self.assertIsNone(state["org-webhost"].get("deletedDate"))
        self.assertEqual(state["org-twin"]["name"], "github.com (team)")
        self.assertIsNone(state["org-twin"]["folderId"])


if __name__ == "__main__":
    unittest.main()
