"""The pure functions, without a vault: URL reading, matching, naming, files."""
import datetime as dt
import os
import stat
import tempfile
import unittest

import helpers  # noqa: F401  (puts the repository on sys.path)

from bwtidy import audit, dupes, fix, merge, rename, store, urls
from bwtidy.text import count, parse_date


def login(name, uri=None, user="alex", password="pw", iid=None, **extra):
    uris = [{"uri": u, "match": None} for u in ([uri] if isinstance(uri, str) else uri or [])]
    return {"id": iid or name, "type": 1, "name": name, "folderId": None, "notes": None,
            "fields": [], "login": {"username": user, "password": password, "totp": None,
                                    "uris": uris}, **extra}


class Urls(unittest.TestCase):
    def test_registrable_domain(self):
        cases = {
            "login.example.com": "example.com", "www.example.com": "example.com",
            "example.com": "example.com", "a.b.example.co.uk": "example.co.uk",
            "example.co.uk": "example.co.uk", "shop.example.com.au": "example.com.au",
            "alex.github.io": "alex.github.io", "x.alex.github.io": "alex.github.io",
            "nas.example-tailnet.ts.net": "example-tailnet.ts.net",
            "abc.ui.nabu.casa": "abc.ui.nabu.casa", "x.abc.ui.nabu.casa": "abc.ui.nabu.casa",
            "abc.nabu.casa": "abc.nabu.casa",
            "10.0.0.1": "10.0.0.1", "localhost": "localhost", "Example.COM.": "example.com",
            "": "",
        }
        for host, want in cases.items():
            self.assertEqual(urls.registrable(host), want, host)

    def test_parse(self):
        self.assertEqual(urls.parse("https://Example.com:8443/a/b?q=1#f"),
                         ("example.com", 8443, "a/b"))
        self.assertEqual(urls.parse("example.com/login"), ("example.com", None, "login"))
        self.assertEqual(urls.parse("https://alex:pw@example.com"), ("example.com", None, ""))
        self.assertEqual(urls.parse("http://[2001:db8::1]:8080/"), ("2001:db8::1", 8080, ""))
        for not_a_site in ("", "androidapp://com.example.app", "iosapp://com.example.app",
                           "com.example.app", "https://[broken", "https://example.com:port"):
            self.assertEqual(urls.parse(not_a_site), ("", None, ""), not_a_site)

    def test_display_drops_everything_that_can_carry_a_secret(self):
        shown = urls.display("https://alex:hunter2@example.com:8443/reset?token=abc#frag")
        self.assertEqual(shown, "example.com:8443/reset")
        self.assertEqual(urls.display("androidapp://com.example.app"),
                         "(app or other identifier)")
        self.assertLessEqual(len(urls.display("https://example.com/" + "a" * 200)), 60)

    def test_local_addresses(self):
        for host in ("localhost", "127.0.0.1", "10.1.2.3", "192.168.1.1", "172.16.0.1",
                     "172.31.255.1"):
            self.assertTrue(urls.is_local(host), host)
        for host in ("172.32.0.1", "11.0.0.1", "example.com", "localhost.example.com"):
            self.assertFalse(urls.is_local(host), host)

    def test_hosts_of_an_item_skip_blanks_and_repeats(self):
        item = login("x", ["https://a.example.com", " ", "a.example.com/x", "com.example.app",
                           "https://b.example.com"])
        item["login"]["uris"].append({"uri": None})
        self.assertEqual(urls.hosts(item), ["a.example.com", "b.example.com"])
        self.assertEqual(urls.hosts({"login": None}), [])


class Words(unittest.TestCase):
    def test_count(self):
        self.assertEqual(count(1, "item"), "1 item")
        self.assertEqual(count(0, "item"), "0 items")
        self.assertEqual(count(2, "entry", "entries"), "2 entries")

    def test_parse_date(self):
        utc = dt.UTC
        self.assertEqual(parse_date("2019-03-02T18:30:00.000Z"),
                         dt.datetime(2019, 3, 2, 18, 30, tzinfo=utc))
        self.assertEqual(parse_date("2024-05-01T12:34:56.1234567Z").microsecond, 123456)
        self.assertEqual(parse_date("2024-05-01T12:34:56.5Z").microsecond, 500000)
        self.assertEqual(parse_date("2024-05-01T12:34:56Z").tzinfo, utc)
        self.assertEqual(parse_date("2024-05-01").tzinfo, utc)
        for bad in ("", None, "yesterday"):
            self.assertIsNone(parse_date(bad))


class Matching(unittest.TestCase):
    def test_normalised_username(self):
        self.assertEqual(dupes.norm_user(" Alex+shop@Example.com "), "alex@example.com")
        self.assertEqual(dupes.norm_user("ex.am.ple@gmail.com"), "example@gmail.com")
        self.assertEqual(dupes.norm_user("a.lex@example.com"), "a.lex@example.com")
        self.assertEqual(dupes.norm_user(None), "")

    def test_password_strength_is_length_and_classes(self):
        self.assertEqual(audit.strength("abc"), (3, 1))
        self.assertEqual(audit.strength("Abc1!"), (5, 4))
        self.assertEqual(audit.strength("correct horse battery staple"), (28, 2))

    def test_audit_findings_on_items_with_missing_parts(self):
        items = [login("a", password=None), {"id": "n", "type": 2, "name": "note", "login": None},
                 login("b", "https://b.example.com", revisionDate="not a date")]
        found = audit.findings(items, {}, {"Financial"})
        self.assertEqual([i["name"] for i in found["logins"]], ["b"])
        self.assertEqual(found["stale"], [])

    def test_mergeable_needs_same_brand_user_and_password(self):
        a = login("a", "https://example.com/login", "Alex", "same", totp=None)
        b = login("b", "https://www.example.com", "alex", "same")
        other_pw = login("c", "https://example.com", "alex", "different")
        other_user = login("d", "https://example.com", "sam", "same")
        note = dict(login("e", "https://example.com", "alex", "same"), type=2)
        groups = merge.mergeable([a, b, other_pw, other_user, note])
        self.assertEqual(len(groups), 1)
        self.assertEqual({groups[0][1]["name"], groups[0][2][0]["name"]}, {"a", "b"})

    def test_mergeable_skips_ip_addresses_ports_and_missing_users(self):
        self.assertEqual(merge.mergeable([login("a", "http://10.0.0.1"),
                                          login("b", "http://10.0.0.1")]), [])
        self.assertEqual(merge.mergeable([login("a", "https://nas.example.com:8443"),
                                          login("b", "https://nas.example.com:9443")]), [])
        self.assertEqual(merge.mergeable([login("a", "https://example.com", user=""),
                                          login("b", "https://example.com", user="")]), [])

    def test_the_richest_entry_survives(self):
        plain = login("plain", "https://example.com")
        rich = login("rich", ["https://example.com", "https://example.com/login"])
        rich["login"]["totp"] = "seed"
        (_, keep, drop), = merge.mergeable([plain, rich])
        self.assertEqual(keep["name"], "rich")
        self.assertEqual(merge.lost_in_merge(keep, drop), [])

    def test_lost_in_merge_names_what_a_copy_alone_holds(self):
        keep = login("keep", "https://example.com")
        drop = dict(login("drop", "https://example.com"), notes="recovery codes",
                    fields=[{"name": "pin", "value": "1"}])
        drop["login"]["totp"] = "seed"
        lost = merge.lost_in_merge(keep, [drop])
        self.assertEqual(lost, ["drop: a different TOTP seed", "drop: a different note",
                                "drop: different custom fields"])

    def test_a_passkey_or_an_attachment_on_a_copy_also_holds_a_merge_back(self):
        keep = login("keep", "https://example.com")
        passkey = login("with passkey", "https://example.com")
        passkey["login"]["fido2Credentials"] = [{"credentialId": "invented", "rpId": "example.com"}]
        attached = dict(login("with file", "https://example.com"),
                        attachments=[{"id": "a1", "fileName": "codes.txt"}])
        self.assertEqual(merge.lost_in_merge(keep, [passkey, attached]),
                         ["with passkey: a passkey", "with file: an attachment"])
        self.assertEqual(merge.lost_in_merge(passkey, [dict(passkey, name="same passkey")]), [])


class Naming(unittest.TestCase):
    def test_names_inside_a_brand_are_always_unique(self):
        items = [login(f"entry {n}", f"https://s{n}.example.com", f"user{n}", iid=str(n))
                 for n in range(6)]
        for proposals in ({i["id"]: "Example" for i in items},            # all the same
                          {i["id"]: "x" * 60 for i in items},              # all too long
                          {i["id"]: "https://example.com" for i in items},
                          {i["id"]: "login" for i in items},               # a non-name
                          {}):                                             # no answer
            plan = rename.build_plan(items, proposals)
            final = {i["id"]: i["name"] for i in items}
            final.update({r["id"]: r["to"] for r in plan})
            names = [n.lower() for n in final.values()]
            self.assertEqual(len(names), len(set(names)), proposals)
            self.assertTrue(all(0 < len(n) <= rename.MAXLEN for n in names))
            self.assertFalse(any("://" in n for n in names))

    def test_same_host_entries_are_told_apart_by_port(self):
        items = [login("a", "https://nas.example.com:8443", iid="1"),
                 login("b", "https://nas.example.com:9443", iid="2")]
        plan = rename.build_plan(items, {"1": "NAS", "2": "NAS"})
        self.assertEqual([r["to"] for r in plan], ["NAS", "NAS (port 9443)"])

    def test_sane_rejects_what_is_not_a_name(self):
        for bad in ("", "  ", "untitled", "Login", "n/a", "https://example.com", "www.example.com",
                    "x" * 41, None):
            self.assertIsNone(rename.sane(bad), bad)
        self.assertEqual(rename.sane('  "GitHub"  '), "GitHub")

    def test_fix_strips_echoes_and_truncated_tails(self):
        a = {"sub": "", "user": "alex", "port": "8443", "host": "example.com", "path": ""}
        self.assertEqual(fix.strip_mine("Example (alex)", a), "Example")
        self.assertEqual(fix.strip_mine("Example (port 8443)", a), "Example")
        self.assertEqual(fix.strip_mine("Example (2)", a), "Example")
        self.assertEqual(fix.strip_mine("Example (UK)", a), "Example (UK)")
        self.assertEqual(fix.strip_mine("Example (UK) (alex", a), "Example (UK)")
        self.assertEqual(fix.shorten_email("Example (alex@example.com)"), "Example (alex)")

    def test_fix_repairs_to_unique_balanced_short_names(self):
        items = [login("one", "https://a.example.com", "alex@example.com", iid="1"),
                 login("two", "https://b.example.com", "sam@example.com", iid="2"),
                 login("three", "https://b.example.com:8443", "sam@example.com", iid="3")]
        final = fix.repair(items, {"1": "Example (alex@example.com) (2", "2": "Example (2)",
                                   "3": "Example (2)"})
        names = list(final.values())
        self.assertEqual(len(names), len({n.lower() for n in names}))
        for n in names:
            self.assertLessEqual(len(n), fix.MAXLEN)
            self.assertEqual(n.count("("), n.count(")"))
            self.assertNotIn("@", n)


class PrivateFiles(unittest.TestCase):
    def setUp(self):
        self.old_cwd, self.old_umask = os.getcwd(), os.umask(0)
        self.dir = tempfile.mkdtemp(prefix="bwtidy-unit-")
        os.chdir(self.dir)

    def tearDown(self):
        os.chdir(self.old_cwd)
        os.umask(self.old_umask)
        for root, dirs, files in os.walk(self.dir, topdown=False):
            for f in files:
                os.unlink(os.path.join(root, f))
            for d in dirs:
                os.rmdir(os.path.join(root, d))
        os.rmdir(self.dir)

    def test_write_private_is_0600_whatever_the_umask(self):
        store.write_private("plan.json", "{}")
        self.assertEqual(stat.S_IMODE(os.stat("plan.json").st_mode), 0o600)
        store.write_private("plan.json", "[]")            # replacing keeps it private
        self.assertEqual(stat.S_IMODE(os.stat("plan.json").st_mode), 0o600)
        self.assertEqual(os.listdir("."), ["plan.json"])  # no temporary file left behind

    def test_backup_goes_to_a_0700_folder_and_never_overwrites_another(self):
        item = login("a")
        first = store.write_backup("merge", [item], {})
        second = store.write_backup("merge", [item], {})
        self.assertNotEqual(first, second)
        self.assertEqual(stat.S_IMODE(os.stat("backups").st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(first).st_mode), 0o600)
        self.assertEqual(store.read_backup()[1], {"a": item})

    def test_change_token_depends_on_the_whole_item_and_the_salt(self):
        item = login("a")
        salt = store.new_salt()
        self.assertEqual(store.token(salt, item), store.token(salt, dict(item)))
        self.assertNotEqual(store.token(salt, item), store.token(store.new_salt(), item))
        self.assertNotEqual(store.token(salt, item), store.token(salt, {**item, "notes": "x"}))

    def test_read_json_refuses_what_is_not_a_plain_file_of_yours(self):
        os.mkdir("folder.json")
        with self.assertRaises(SystemExit) as stop:
            store.read_json("folder.json", "missing")
        self.assertIn("not a regular file", str(stop.exception))
        with self.assertRaises(SystemExit) as stop:
            store.read_json("nothing.json", "nothing here")
        self.assertEqual(str(stop.exception), "nothing here")
        with open("bad.json", "w") as f:
            f.write("{")
        os.chmod("bad.json", 0o600)
        with self.assertRaises(SystemExit) as stop:
            store.read_json("bad.json", "missing")
        self.assertIn("not valid JSON", str(stop.exception))


if __name__ == "__main__":
    unittest.main()
