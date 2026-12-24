"""
bwtidy/vault.py called directly: what each function hands to `bw`, and what a
failure is allowed to say. A recorder stands in for the client.
"""
import base64
import json
import os
import subprocess
import types
import unittest
from unittest import mock

import helpers  # noqa: F401  (puts the repository on sys.path)

from bwtidy import vault

KEY = "SESSION-KEY-0123456789"


class Client(unittest.TestCase):
    def setUp(self):
        self.calls, self.answer = [], (0, "{}", "")

        def run(command, **options):
            self.calls.append((command, options))
            if isinstance(self.answer, Exception):
                raise self.answer
            code, out, err = self.answer
            return subprocess.CompletedProcess(command, code, out, err)
        fake = types.SimpleNamespace(run=run, DEVNULL=subprocess.DEVNULL)
        for patch in (mock.patch.object(vault, "subprocess", fake),
                      mock.patch.object(vault, "EXPORT", None),
                      mock.patch.object(vault, "COMMAND", ["bw"]),
                      mock.patch.dict(os.environ, {"BW_SESSION": KEY})):
            patch.start()
            self.addCleanup(patch.stop)

    def stops(self, call, *args):
        with self.assertRaises(SystemExit) as stop:
            call(*args)
        return stop.exception.code

    def test_what_every_call_hands_to_the_client(self):
        self.answer = (0, '{"id": "new"}', "")
        item = {"id": "i1", "name": "Café"}
        for call, args, command, payload in (
                (vault.edit_item, (item,), ["edit", "item", "i1"], item),
                (vault.create_item, (item,), ["create", "item"], item),
                (vault.create_folder, ("Work",), ["create", "folder"], {"name": "Work"}),
                (vault.trash_item, ("i1",), ["delete", "item", "i1"], None),
                (vault.restore_item, ("i1",), ["restore", "item", "i1"], None),
                (vault.delete_folder, ("f1",), ["delete", "folder", "f1"], None),
                (vault.sync, (), ["sync"], None),
                (vault.items, (), ["list", "items"], None),
                (vault.trash, (), ["list", "items", "--trash"], None)):
            self.calls.clear()
            got = call(*args)
            (sent, options), = self.calls
            self.assertEqual(sent, ["bw", *command, "--nointeraction"])
            body = options.pop("input")
            self.assertEqual(options, {"capture_output": True, "text": True, "stdin":
                                       None if payload else subprocess.DEVNULL})
            self.assertEqual(json.loads(base64.b64decode(body)) if body else None, payload)
            if call is vault.create_folder:
                self.assertEqual(got, "new")

    def test_a_failure_names_the_step_and_the_first_line_only(self):
        for err, said in ((" Not found.\nitem secret\n", "Not found."), ("", "no message"),
                          ("e" * 300, "e" * 200)):
            self.answer = (1, "", err)
            with self.assertRaises(vault.BwError) as error:
                vault.trash_item("i1")
            self.assertEqual(str(error.exception), f"bw delete item failed: {said}")

    def test_no_part_of_the_session_key_is_ever_in_a_message(self):
        # The message is cut to 200 characters. The cut must not come first, or
        # the half of the key before it is printed.
        for before in range(150, 201):
            self.answer = (1, "", "x" * before + KEY)
            with self.assertRaises(vault.BwError) as error:
                vault.sync()
            self.assertNotIn("SESS", str(error.exception), before)
        self.answer = (1, "", f"bad key {KEY}, {KEY}!")
        with self.assertRaises(vault.BwError) as error:
            vault.sync()
        self.assertEqual(str(error.exception), "bw sync failed: bad key [session], [session]!")

    def test_what_stops_a_command_before_it_starts(self):
        for status, message in (
                ("unauthenticated", "bw is not logged in. Run: bw login"),
                ("locked", "The vault is locked, or BW_SESSION has expired. Unlock it again:\n"
                           '    export BW_SESSION="$(bw unlock --raw)"')):
            self.answer = (0, json.dumps({"status": status}), "")
            self.assertEqual(self.stops(vault.require_unlocked), message)
        self.assertEqual(self.calls[-1][0], ["bw", "status", "--nointeraction"])
        self.answer = (0, '{"status": "unlocked"}', "")
        self.assertIsNone(vault.require_unlocked())
        self.answer = (1, "", "server down")
        self.assertEqual(self.stops(vault.require_unlocked), "bw status failed: server down")
        self.answer = (0, "Hello", "")
        self.assertEqual(self.stops(vault.items), "Could not read the output of `bw list items`: "
                                                  "it is not JSON.")
        self.assertIn("`bw list items`: it is not JSON", self.stops(vault.trash))
        self.answer = FileNotFoundError("bw")
        self.assertEqual(self.stops(vault.sync), "The Bitwarden CLI `bw` is not on PATH. "
                                                 "Install it: https://bitwarden.com/help/cli/")
        self.calls.clear()
        with mock.patch.dict(os.environ, {"BW_SESSION": ""}):
            self.assertEqual(self.stops(vault.items),
                             "BW_SESSION is not set. Unlock the vault first:\n"
                             '    export BW_SESSION="$(bw unlock --raw)"')
        self.assertEqual(self.calls, [])

    def test_the_no_folder_row_is_not_a_folder(self):
        self.answer = (0, '[{"id": "f1", "name": "Work"}, {"id": null, "name": "No Folder"}]', "")
        self.assertEqual(vault.folders(), {"f1": "Work"})

    def test_an_export_is_read_without_the_client(self):
        with mock.patch.object(vault, "EXPORT", (["items"], {"f": "Work"})):
            vault.require_unlocked()
            self.assertEqual((vault.items(), vault.folders()), (["items"], {"f": "Work"}))
        self.assertEqual(self.calls, [])

    def test_items_of_an_organisation_are_never_yours(self):
        own, one, two = {"id": "1"}, {"organizationId": "o"}, {"organizationId": "p"}
        for items, options, said in (
                ([own], {}, []), ([own, one], {"quiet": True}, []),
                ([own, one], {}, ["1 organisation item left alone: "
                                  "bwtidy only changes items that are yours alone."]),
                ([one, own, two], {}, ["2 organisation items left alone: "
                                       "bwtidy only changes items that are yours alone."])):
            with mock.patch("builtins.print") as printed:
                self.assertEqual(vault.mine(items, **options), [own])
            self.assertEqual([c.args[0] for c in printed.call_args_list], said)


if __name__ == "__main__":
    unittest.main()
