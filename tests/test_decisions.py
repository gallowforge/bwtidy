"""
Exact results of the functions that decide something: what counts as weak,
stale, dead or a duplicate, which entry survives a merge, and what a name
becomes. Every expected value was worked out by hand.
"""
import datetime as dt
import io
import json
import os
import unittest
from unittest import mock

import fake_lmstudio
from test_units import login

from bwtidy import audit, config, dead, dupes, final, fix, folders, merge, model, polish, rename
from bwtidy.text import parse_date

NOW = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)


def days_ago(n):
    return (NOW - dt.timedelta(days=n)).isoformat()


def names(items):
    return [i["name"] for i in items]


class Audit(unittest.TestCase):
    def find(self, items, folder_names=None, critical=()):
        return audit.findings(items, folder_names or {}, set(critical), NOW)

    def test_weak_is_under_twelve_characters_or_two_classes(self):
        items = [login("11 long, 4 classes", password="Abcdefgh1!x"),
                 login("12 long, 3 classes", password="Abcdefghij12"),
                 login("12 long, 2 classes", password="abcdefghij12"),
                 login("3 long", password="aB1")]
        self.assertEqual([(n, c, it["name"]) for n, c, it in self.find(items)["weak"]],
                         [(3, 3, "3 long"), (11, 4, "11 long, 4 classes"),
                          (12, 2, "12 long, 2 classes")])

    def test_equally_weak_passwords_keep_the_order_of_the_vault(self):
        items = [login("b", password="same"), login("a", password="else")]
        self.assertEqual([it["name"] for _, _, it in self.find(items)["weak"]], ["b", "a"])

    def test_stale_starts_at_three_years(self):
        items = [login("1095 days", revisionDate=days_ago(1095)),
                 login("1096 days", revisionDate=days_ago(1096)),
                 login("2000 days", revisionDate=days_ago(2000)),
                 login("no date")]
        self.assertEqual([it["name"] for _, it in self.find(items)["stale"]],
                         ["2000 days", "1096 days"])

    def test_reused_passwords_are_grouped_largest_first(self):
        items = [login("a", password="one"), login("b", password="one"),
                 login("c", password="two"), login("d", password="two"),
                 login("e", password="two"), login("f", password="alone")]
        self.assertEqual([names(g) for g in self.find(items)["reused"]],
                         [["c", "d", "e"], ["a", "b"]])

    def test_a_missing_second_factor_counts_only_in_a_critical_folder(self):
        with_totp = login("has one", folderId="m")
        with_totp["login"]["totp"] = "seed"
        items = [login("money", folderId="m"), login("bank", folderId="b"), with_totp,
                 login("game", folderId="g"), login("nowhere")]
        found = self.find(items, {"m": "Money", "b": "Bank", "g": "Games"}, {"Money", "Bank"})
        self.assertEqual(names(found["no_2fa"]), ["bank", "money"])
        self.assertEqual(found["folder"](items[0]), "Money")
        self.assertEqual(found["folder"](items[4]), "")

    def test_an_app_identifier_is_not_a_website(self):
        items = [login("site", "https://example.com"), login("app", "androidapp://com.example"),
                 login("none")]
        self.assertEqual(names(self.find(items)["no_url"]), ["app", "none"])


class Dupes(unittest.TestCase):
    def test_a_name_is_compared_without_its_copy_marks(self):
        for raw, want in {"Steam (copy)": "steam", "Steam (2)": "steam", "OLD Steam": "steam",
                          "Steam - backup": "steam", "Steam dup": "steam", "Golden": "golden",
                          "My  Shop.example": "my shop example", None: "", "(new)": ""}.items():
            self.assertEqual(dupes.norm_name(raw), want, raw)

    def test_google_ignores_dots_in_both_of_its_domains(self):
        self.assertEqual(dupes.norm_user("a.b@googlemail.com"), "ab@googlemail.com")
        self.assertEqual(dupes.norm_user("a+b+c@example.com"), "a@example.com")
        self.assertEqual(dupes.norm_user("a+b"), "a+b")       # not an email: kept whole

    def test_tiers(self):
        a = login("a", "https://example.com", password="same")
        b = login("b", "https://www.example.com", password="same")
        c = login("c", "https://shop.example", password="one")
        d = login("d", "https://shop.example", password="two")
        e = login("Forum", "https://forum.example", user="x")
        f = login("forum (old)", user="y")
        found = dupes.tiers([a, b, c, d, e, f, {"id": "n", "type": 2, "name": "Forum"}])
        self.assertEqual(found, {"exact": [("example.com", "alex", [a, b])],
                                 "same_site": [("shop.example", "alex", [c, d])],
                                 "same_name": [("forum", "", [e, f])]})

    def test_without_a_user_name_a_match_is_never_exact(self):
        a, b = (login(n, "https://example.com", user=None) for n in "ab")
        self.assertEqual(dupes.tiers([a, b]), {
            "exact": [], "same_site": [("example.com", "(no username)", [a, b])],
            "same_name": []})

    def test_without_a_site_the_user_name_still_groups(self):
        a, b = login("a"), login("b")
        self.assertEqual(dupes.tiers([a, b])["exact"], [("(no url)", "alex", [a, b])])
        c, d = login("c", user=""), login("d", user="")
        self.assertEqual(dupes.tiers([c, d]), {"exact": [], "same_site": [], "same_name": []})

    def test_a_pair_that_shares_two_sites_is_listed_once(self):
        both = ["https://example.com", "https://shop.example"]
        a, b = login("Same", both), login("Same", both)
        b["id"] = "other"
        found = dupes.tiers([a, b])
        self.assertEqual([len(found[t]) for t in ("exact", "same_site", "same_name")], [1, 0, 0])


class Dead(unittest.TestCase):
    def setUp(self):
        self.cfg = {"decommissioned": {}, "private_host": {}, "dns_false_positives": []}

    def evidence(self, items, alive=None):
        tier, reasons = dead.evidence(items, self.cfg, NOW, alive)
        return {i: (t, reasons[i]) for i, t in tier.items()}

    def test_an_exact_duplicate_needs_host_port_user_and_password(self):
        first = login("first", "https://example.com", user="Alex")
        items = [first, login("copy", "https://example.com/other"),
                 login("third", "https://example.com"),
                 login("port", "https://example.com:8443"),
                 login("user", "https://example.com", user="sam"),
                 login("password", "https://example.com", password="other"),
                 login("host", "https://shop.example"),
                 login("empty", "https://example.com", password=""),
                 {"id": "note", "type": 2, "name": "note", "login": None}]
        why = ("A", ['exact duplicate of "first"'])
        self.assertEqual(self.evidence(items), {"copy": why, "third": why})

    def test_a_password_alone_is_not_enough_to_call_a_duplicate(self):
        self.assertEqual(self.evidence([login("a", user=None), login("b", user=None)]), {})
        self.assertEqual(self.evidence([login("a"), login("b")]),
                         {"b": ("A", ['exact duplicate of "a"'])})

    def test_a_service_moved_off_is_found_in_the_name_or_the_host(self):
        self.cfg["decommissioned"] = {"oldhost": "moved", "old": "second match"}
        items = [login("OldHost panel"), login("panel", "https://oldhost.example", user="b"),
                 login("other", "https://example.com/oldhost", user="c")]
        self.assertEqual(self.evidence(items), {"OldHost panel": ("C", ["moved"]),
                                                "panel": ("C", ["moved"])})

    def test_a_port_that_is_no_longer_served(self):
        self.cfg["private_host"] = {"suffix": ".Home.example", "live_ports": [443]}
        items = [login("closed", "https://nas.home.example:8447", user="a"),
                 login("bare", "https://home.example:8447", user="b"),
                 login("open", "https://nas.home.example:443", user="c"),
                 login("no port", "https://nas.home.example", user="d"),
                 login("lookalike", "https://nothome.example:8447", user="e")]
        why = ("C", ["port 8447 is no longer served on home.example"])
        self.assertEqual(self.evidence(items), {"closed": why, "bare": why})
        self.cfg["private_host"] = {"suffix": None, "live_ports": None}
        self.assertEqual(self.evidence(items), {})

    def test_untouched_for_three_years(self):
        items = [login("1095", user="a", revisionDate=days_ago(1095)),
                 login("1096", user="b", revisionDate=days_ago(1096))]
        self.assertEqual(self.evidence(items), {"1096": ("D", ["not changed since 2023-01-01"])})

    def test_the_strongest_reason_sets_the_tier_and_every_reason_is_kept(self):
        self.cfg["decommissioned"] = {"router": "replaced"}
        router = login("router", "http://192.168.1.1", revisionDate=days_ago(2000))
        self.assertEqual(self.evidence([router], {"192.168.1.1": False}), {"router": ("B", [
            "replaced", f"not changed since {NOW - dt.timedelta(days=2000):%Y-%m-%d}",
            "local address, only valid on that network", "192.168.1.1 does not resolve"])})

    def test_only_a_failed_lookup_counts_as_dead(self):
        items = [login("gone", "https://gone.example"), login("here", "https://here.example"),
                 login("not asked", "https://other.example")]
        alive = {"gone.example": False, "here.example": True}
        self.assertEqual(self.evidence(items, alive),
                         {"gone": ("B", ["gone.example does not resolve"])})
        self.assertEqual(self.evidence(items), {})
        # A domain known to fail its lookup while the service is alive says nothing.
        self.cfg["dns_false_positives"] = ["Gone.example"]
        self.assertEqual(self.evidence(items, alive), {})

    def test_a_service_moved_off_counts_in_any_letter_case_and_never_when_blank(self):
        gone = {"": "blank", " ": "blank", " Old Host ": "moved"}
        self.assertEqual(dead.moved_off(login("My OLD HOST panel"), gone), "moved")
        self.assertIsNone(dead.moved_off(login("Bank", "https://bank.example"), gone))
        # The name and each host are looked at one by one, never run together.
        self.assertIsNone(dead.moved_off(login("My old", "https://host.example"), gone))
        self.assertEqual(dead.moved_off(login("x", ["https://a.example", "https://b.example"]),
                                        {"b.ex": "second host"}), "second host")

    def test_lookup(self):
        def answer(host, port):
            self.assertIsNone(port)
            if host != "here.example":
                raise (OSError if host == "gone.example" else UnicodeError)("no such host")
        with mock.patch("socket.getaddrinfo", answer):
            self.assertEqual(dead.resolves({"here.example", "gone.example", "bad..example"}),
                             {"here.example": True, "gone.example": False, "bad..example": False})

    def test_the_checklist_word_for_word(self):
        items = [login("b site", "https://b.example:81/x", folderId="f"), login("A site"),
                 login("kept")]
        text, grouped = dead.checklist(items, {"f": "Work"}, {"b site": "D", "A site": "D"},
                                       {"b site": ["one", "two"], "A site": ["three"]}, NOW)
        self.assertEqual(dict(grouped), {"D": ["b site", "A site"]})
        self.assertEqual(text, "\n".join([
            "# Vault cleanup checklist", "",
            "3 items scanned, 2 flagged. Generated 2026-01-01 00:00 UTC.", "",
            "Nothing has been deleted. Work from the top: tier A is the most certain.", "",
            "## D. Untouched for 3+ years (2)", "",
            "*Age alone proves nothing. Skim for accounts you have really abandoned.*", "",
            "- [ ] **A site**: three  ", "      `no url`, no folder",
            "- [ ] **b site**: one; two  ", "      `b.example:81`, Work", "",
            "## Not flagged", "",
            "1 entries showed no evidence of being dead. "
            "That does not mean you want them, only that no tool can tell.", ""]))


class Merge(unittest.TestCase):
    def test_what_makes_an_entry_richer_in_order(self):
        self.assertEqual(merge.richness({}), (0, 0, 0, 0, 0, ""))
        full = login("a", ["https://a.example", "https://b.example"], notes=" x ",
                     fields=[{}, {}, {}], folderId="f", revisionDate="2025")
        full["login"]["totp"] = "seed"
        self.assertEqual(merge.richness(full), (2, 1, 1, 3, 1, "2025"))
        self.assertEqual(merge.richness(login("b", notes="  ")), (0, 0, 0, 0, 0, ""))

    def test_the_newest_of_two_equal_entries_survives(self):
        old, new = (login(n, "https://example.com", revisionDate=n) for n in ("2024", "2025"))
        self.assertEqual(merge.mergeable([old, new]), [("example.com", new, [old])])

    def test_one_shared_port_does_not_stop_a_merge(self):
        a, b = (login(n, "https://example.com:8443") for n in "ab")
        self.assertEqual(merge.mergeable([a, b]), [("example.com", a, [b])])
        c = login("c", "https://example.com")
        self.assertEqual(merge.mergeable([a, c]), [])         # a port against none

    def test_spaces_around_a_user_name_do_not_matter_and_localhost_never_merges(self):
        a, b = login("a", "https://example.com", user=" Alex "), login("b", "https://example.com")
        self.assertEqual(merge.mergeable([a, b]), [("example.com", a, [b])])
        self.assertEqual(merge.mergeable([login(n, "http://localhost") for n in "ab"]), [])
        self.assertEqual(merge.mergeable([login(n, "https://example.com", password="")
                                          for n in "ab"]), [])
        self.assertEqual(merge.mergeable([login(n) for n in "ab"]), [])

    def test_one_entry_that_cannot_merge_does_not_stop_the_next(self):
        note = dict(login("note", "https://example.com"), type=2)
        ports = [login(n, f"https://ports.example:{p}") for n, p in (("x", 1), ("y", 2))]
        a, b = (login(n, "https://example.com") for n in "ab")
        single = login("s", "https://single.example")
        self.assertEqual(merge.mergeable([note, *ports, single, a, b]), [("example.com", a, [b])])

    def test_the_same_data_on_both_sides_is_not_lost(self):
        def entry(name):
            it = login(name, notes=f" note{' ' if name == 'b' else ''}",
                       fields=[{"name": "pin", "value": "1"}])
            it["login"]["totp"] = "seed"
            return it
        self.assertEqual(merge.lost_in_merge(entry("a"), [entry("b")]), [])

    def test_urls_are_joined_without_repeats(self):
        a = login("a", ["https://example.com/A", "https://b.example"])
        b = login("b", ["https://EXAMPLE.com/a", "https://c.example", "https://C.example"])
        self.assertEqual(merge.merged_uris(a, [b]),
                         ["https://example.com/A", "https://b.example", "https://c.example"])

    def test_only_what_the_configuration_names_is_dead(self):
        cfg = {"decommissioned": {"oldhost": "moved"}, "dead_domains": ["gone.example",
               "fine.example"], "dns_false_positives": ["fine.example"]}
        items = [login("OldHost"), login("by host", "https://oldhost.example"),
                 login("gone", ["https://gone.example/a", "https://GONE.example/b"]),
                 login("fine", "https://fine.example"), login("other", "https://example.com"),
                 login("oldhost too", "https://gone.example"), login("no website")]
        listed = "gone.example is listed in dead_domains"
        self.assertEqual(merge.confirmed_dead(items, cfg), {
            "OldHost": "moved", "by host": "moved", "gone": listed, "oldhost too": "moved"})
        # With a DNS result, a listed domain must also fail to resolve now.
        gone = [login("gone", "https://gone.example")]
        self.assertEqual(merge.confirmed_dead(gone, cfg, {"gone.example": False}),
                         {"gone": listed})
        self.assertEqual(merge.confirmed_dead(gone, cfg, {"gone.example": True}), {})
        self.assertEqual(merge.confirmed_dead(gone, cfg, {}), {})

    def test_an_entry_that_is_still_in_use_somewhere_is_not_trashed(self):
        cfg = {"decommissioned": {"oldhost": "moved"}, "dead_domains": ["Gone.example",
               "also-gone.example"], "dns_false_positives": []}
        self.assertEqual(merge.confirmed_dead([
            login("two sites", ["https://gone.example", "https://bank.example"]),
            login("path", "https://bank.example/oldhost?from=oldhost")], cfg), {})
        both = [login("both", ["https://gone.example", "https://also-gone.example"])]
        self.assertEqual(merge.confirmed_dead(both, cfg),
                         {"both": "gone.example is listed in dead_domains"})
        self.assertEqual(merge.confirmed_dead(both, cfg, {"gone.example": False,
                                                          "also-gone.example": True}), {})


class Rename(unittest.TestCase):
    def test_groups_are_largest_first_then_by_name(self):
        items = [login("z", "https://z.example"), login("one", "https://m.example"),
                 login("two", "https://www.m.example"), login(" A Name Longer Than Twenty "),
                 login("a name longer than twenty letters")]
        self.assertEqual([(b, names(m)) for b, m in rename.brand_groups(items)], [
            ("m.example", ["one", "two"]),
            ("~a name longer than t", [" A Name Longer Than Twenty ",
                                       "a name longer than twenty letters"]),
            ("z.example", ["z"])])

    def test_subdomain(self):
        self.assertEqual(rename.subdomain("a.b.example.com", "example.com"), "a.b")
        self.assertEqual(rename.subdomain("example.com", "example.com"), "")
        self.assertEqual(rename.subdomain("shop.example", "example.com"), "")

    def test_the_hint_the_model_gets(self):
        long_path, long_user = "p" * 30, "u" * 40
        self.assertEqual(rename.hint(login("a", f"https://id.example.com:81/{long_path}",
                                           f" {long_user} "), "example.com"),
                         f"subdomain=id, port=81, path={'p' * 25}, user={'u' * 35}")
        self.assertEqual(rename.hint(login("a", "https://www.example.com", None), "example.com"),
                         "no extra detail")

    def test_a_name_may_be_forty_characters_and_no_more(self):
        self.assertEqual(rename.sane("x" * 40), "x" * 40)
        self.assertIsNone(rename.sane("x" * 41))
        self.assertEqual(rename.sane(" My \t  Shop "), "My Shop")
        self.assertEqual(rename.sane("Login page"), "Login page")
        self.assertIsNone(rename.sane("HTTPS example"))
        self.assertIsNone(rename.sane("ftp://example"))

    def test_tidy_drops_copy_marks_at_the_end_only(self):
        for raw, want in {"Shop (copy)": "Shop", "Shop [OLD]": "Shop", "Shop 2": "Shop",
                          "Old Shop": "Old Shop", "A   b new": "A b", "copy": "copy"}.items():
            self.assertEqual(rename.tidy(raw), want, raw)

    def test_the_order_in_which_details_tell_entries_apart(self):
        item = login("a", "https://id.example.com:81/a-path-of-more-than-18", "sam@example.com")
        found, used = [], set()
        for _ in range(6):
            found.append(rename.disambiguator(item, "example.com", used))
            used.add(found[-1].lower())
        self.assertEqual(found, ["id", "sam", "port 81", "a-path-of-more-tha",
                                 "id.example.com", ""])
        found, used = [], set()
        for _ in range(4):
            found.append(rename.disambiguator(item, "example.com", used, port_first=True))
            used.add(found[-1].lower())
        self.assertEqual(found, ["port 81", "id", "sam", "a-path-of-more-tha"])
        self.assertEqual(rename.disambiguator(login("a", user=None), "~a", set()), "")

    def plan(self, items, proposed):
        return [(r["id"], r["from"], r["to"], r["brand"])
                for r in rename.build_plan(items, proposed)]

    def test_the_plan_leaves_out_names_that_stay(self):
        items = [login("Shop", "https://shop.example"), login("x (old)", "https://x.example")]
        self.assertEqual(self.plan(items, {"Shop": "Shop"}),
                         [("x (old)", "x (old)", "x", "x.example")])

    def test_numbers_are_the_last_resort_and_never_repeat(self):
        items = [login(n, user=None) for n in ("same", "same ", " same", "SAME")]
        for n, it in enumerate(items):
            it["id"] = str(n)
        self.assertEqual([r[2] for r in self.plan(items, {})], ["same (2)", "same (3)", "SAME (4)"])

    def test_the_same_number_is_not_given_twice(self):
        # The second entry would become "S (2)", which the first already is.
        items = [login(n, user=None, iid=str(k)) for k, n in enumerate(("s", "s ", " s"))]
        self.assertEqual([r[2] for r in self.plan(items, {"0": "S (3)", "1": "S", "2": "S"})],
                         ["S (3)", "S", "S (2)"])

    def test_a_long_name_is_cut_to_forty_with_its_number_or_detail(self):
        items = [login("a", "https://example.com", "sam", iid="1"),
                 login("b", "https://example.com", "kim", iid="2")]
        base = "x" * 34
        self.assertEqual([r[2] for r in self.plan(items, {"1": base, "2": base})],
                         [base, base + " (kim)"])

    def test_ports_come_first_only_when_one_host_has_several(self):
        one_host = [login("a", "https://example.com:81", "kim", iid="1"),
                    login("b", "https://example.com:82", "sam", iid="2")]
        self.assertEqual(self.plan(one_host, {"1": "E", "2": "E"})[1][2], "E (port 82)")
        same_port = [login("a", "https://example.com:81", "kim", iid="1"),
                     login("b", "https://example.com:81", "sam", iid="2")]
        self.assertEqual(self.plan(same_port, {"1": "E", "2": "E"})[1][2], "E (sam)")
        two_hosts = [login("a", "https://example.com:81", "kim", iid="1"),
                     login("b", "https://id.example.com:82", "sam", iid="2")]
        self.assertEqual(self.plan(two_hosts, {"1": "E", "2": "E"})[1][2], "E (id)")


class Fix(unittest.TestCase):
    def test_the_details_of_an_entry(self):
        self.assertEqual(fix.attrs(login("a", "https://id.example.com:81/a-long-path-here",
                                         "sam@example.com"), "example.com"),
                         {"sub": "id", "user": "sam", "port": "81", "host": "id.example.com",
                          "path": "a-long-path-her"})
        self.assertEqual(fix.attrs(login("a", "https://www.example.com", None), "example.com"),
                         {"sub": "", "user": "", "port": "", "host": "www.example.com",
                          "path": ""})

    def test_what_counts_as_malformed(self):
        for name in ("x" * 40, "a (b", "a) b", "a (b) (c)", "a (2)", "sam@example.com"):
            self.assertIs(fix.malformed(name), True, name)
        for name in ("x" * 39, "Example", "Example (UK)", "Example (2) shop", "Example 2"):
            self.assertIs(fix.malformed(name), False, name)

    def test_strip_keeps_a_name_that_is_only_a_bracket(self):
        a = {"sub": "id", "user": "sam", "port": "", "host": "example.com", "path": ""}
        self.assertEqual(fix.strip_mine("(sam)", a), "(sam)")
        self.assertEqual(fix.strip_mine("Shop (ID) (sam) (sam@example.com)", a), "Shop")
        self.assertEqual(fix.strip_mine("Shop (kim@example.com)", a), "Shop (kim@example.com)")
        self.assertEqual(fix.strip_mine("My  Shop (port 9)", a), "My Shop")
        self.assertEqual(fix.strip_mine("Shop (port x)", a), "Shop (port x)")

    def repair(self, *rows):
        items = [login(name, uri, user, iid=str(n)) for n, (name, uri, user, _) in enumerate(rows)]
        proposed = {str(n): row[3] for n, row in enumerate(rows) if row[3] is not None}
        return list(fix.repair(items, proposed).values())

    def test_only_details_that_differ_are_added(self):
        site = "https://example.com"
        self.assertEqual(self.repair(("a", site, "sam", "E"), ("b", site, "kim", "E")),
                         ["E (sam)", "E (kim)"])
        self.assertEqual(self.repair(("a", site + ":81", "sam", "E"),
                                     ("b", site + ":82", "sam", "E")),
                         ["E (port 81)", "E (port 82)"])
        self.assertEqual(self.repair(("a", "https://id.example.com:81", "sam", "E"),
                                     ("b", "https://my.example.com:82", "kim", "E")),
                         ["E (id, sam, port 81)", "E (my, kim, port 82)"])

    def test_a_name_that_is_already_right_is_left_alone(self):
        site = "https://example.com"
        self.assertEqual(self.repair(("a", site, "sam", "E"), ("b", site, "kim", "F (UK)")),
                         ["E", "F (UK)"])
        self.assertEqual(self.repair(("a", site, "sam", None)), ["a"])

    def test_whole_details_are_dropped_until_the_name_fits(self):
        base = "x" * 27
        self.assertEqual(self.repair(("a", "https://id.example.com", "samantha", base),
                                     ("b", "https://my.example.com", "kimberly", base)),
                         [base + " (id)", base + " (my)"])
        # Exactly forty characters still fits.
        base = "x" * 25
        self.assertEqual(self.repair(("a", "https://id.example.com", "samantha", base),
                                     ("b", "https://my.example.com", "kimberly", base)),
                         [base + " (id, samantha)", base + " (my, kimberly)"])

    def test_the_host_the_path_and_a_number_when_nothing_differs(self):
        site = "https://example.com"
        self.assertEqual(self.repair(("a", site + "/x", "sam", "E"), ("b", site + "/y", "sam", "E"),
                                     ("c", site + "/y", "sam", "E")),
                         ["E (example.com)", "E (y)", "E"])
        self.assertEqual(self.repair(("a", site, "sam", "E"), ("b", site, "sam", "E"),
                                     ("c", site, "sam", "E"), ("d", site, "sam", "E")),
                         ["E (example.com)", "E", "E (2)", "E (3)"])


class Final(unittest.TestCase):
    def test_the_age_of_a_password(self):
        item = login("a", creationDate=days_ago(500))
        self.assertEqual(final.password_age(item, NOW), "500 days ago")
        item["login"]["passwordRevisionDate"] = days_ago(3)
        self.assertEqual(final.password_age(item, NOW), "3 days ago")
        self.assertEqual(final.password_age({"login": None}, NOW), "at an unknown time")

    def ask(self, items, replies):
        """Run reclassify with the model's replies given. Returns (moves, batches, prompts)."""
        batches, prompts, replies = [], [], iter(replies)

        def classify(batch, allowed, system):
            batches.append([e["id"] for e in batch])
            prompts.append(system)
            reply = next(replies)
            if isinstance(reply, Exception):
                raise reply
            return reply
        with mock.patch.object(folders, "classify", classify), mock.patch("builtins.print"), \
                mock.patch.dict(os.environ, {"BWTIDY_CONFIG": "/nonexistent/bwtidy.json"}):
            return final.reclassify(items), batches, prompts

    def test_only_a_known_folder_for_a_known_entry_moves_it(self):
        moves, batches, prompts = self.ask([login(n) for n in "abcd"], [[
            {"id": "a", "folder": "Work"}, {"id": "b", "folder": "Uncategorized"},
            {"id": "c", "folder": "Invented"}, {"id": "z", "folder": "Work"},
            {"id": "d", "folder": "Email"}]])
        self.assertEqual(moves, {"a": "Work", "d": "Email"})
        self.assertEqual(batches, [["a", "b", "c", "d"]])
        self.assertEqual(prompts, [final.SYSTEM_PROMPT])

    def test_thirty_at_a_time_and_a_failed_batch_does_not_stop_the_next(self):
        items = [login(str(n)) for n in range(61)]
        moves, batches, _ = self.ask(items, [
            ValueError("bad"), [{"id": "30", "folder": "Work"}, {"id": "0", "folder": "Work"}],
            [{"id": "60", "folder": "Email"}]])
        self.assertEqual([len(b) for b in batches], [30, 30, 1])
        self.assertEqual(moves, {"30": "Work", "60": "Email"})


class Folders(unittest.TestCase):
    ALLOWED = ["Work", "Email", "Uncategorized"]

    def test_the_four_fields_the_model_sees_and_their_limits(self):
        item = login(" " + "n" * 90, ["https://www.example.com", "https://example.com",
                                      "https://b.example"], " " + "u" * 70, iid="1")
        self.assertEqual(folders.slim(item), {
            "id": "1", "name": "n" * 80, "username": "u" * 60,
            "hostname": "example.com, b.example"})
        many = login("a", [f"https://{'h' * 50}{n}.example" for n in range(4)])
        self.assertEqual(len(folders.slim(many)["hostname"]), 120)
        self.assertEqual(folders.slim({"id": "1"}),
                         {"id": "1", "name": "", "username": "", "hostname": ""})

    def ask(self, batch, replies, **options):
        sizes, replies = [], iter(replies)

        def classify(entries, allowed):
            self.assertEqual(allowed, self.ALLOWED)
            sizes.append([e["id"] for e in entries])
            reply = next(replies)
            if isinstance(reply, Exception):
                raise reply
            return [{"id": i, "folder": f} for i, f in reply.items()]
        with mock.patch.object(folders, "classify", classify), mock.patch("builtins.print"):
            got = folders.classify_validated([{"id": i} for i in batch], self.ALLOWED, **options)
        return got, sizes

    def test_a_complete_reply_is_taken_at_once(self):
        self.assertEqual(self.ask("ab", [{"a": "Work", "b": "Email", "z": "Work"}]),
                         ({"a": "Work", "b": "Email"}, [["a", "b"]]))

    def test_an_incomplete_or_failed_reply_is_asked_for_again(self):
        self.assertEqual(self.ask("ab", [{"a": "Work"}, OSError("down"),
                                         {"a": "Work", "b": "Work"}]),
                         ({"a": "Work", "b": "Work"}, [["a", "b"]] * 3))

    def test_after_three_tries_the_batch_is_halved(self):
        bad = {"a": "Invented", "b": "Work", "c": "Work"}
        got, sizes = self.ask("abc", [bad] * 3 + [{}] * 3 + [{"b": "Work", "c": "Email"}])
        self.assertEqual(got, {"a": "Uncategorized", "b": "Work", "c": "Email"})
        self.assertEqual(sizes, [["a", "b", "c"]] * 3 + [["a"]] * 3 + [["b", "c"]])

    def test_the_fingerprint_covers_every_credential_and_nothing_else(self):
        base = {"id": "1", "name": "a", "folderId": "f", "login": {"password": "x"}}
        before = folders.secret_fingerprint("salt", [base])
        self.assertEqual(before, folders.secret_fingerprint(
            "salt", [{**base, "name": "b", "folderId": None}]))
        self.assertNotEqual(before, folders.secret_fingerprint("other", [base]))
        for key in ("login", "notes", "fields", "card", "identity", "passwordHistory",
                    "attachments", "sshKey"):
            self.assertNotEqual(before, folders.secret_fingerprint("salt", [{**base, key: "new"}]),
                                key)


class Model(unittest.TestCase):
    CLEAR = dict.fromkeys(("BWTIDY_MODEL_URL", "LMSTUDIO_URL", "BWTIDY_MODEL", "LMSTUDIO_MODEL",
                           "BWTIDY_ALLOW_REMOTE_LLM"))

    def env(self, **values):
        kept = {k: v for k, v in os.environ.items() if k not in self.CLEAR}
        return mock.patch.dict(os.environ, {**kept, **values}, clear=True)

    def test_the_address_and_what_counts_as_this_machine(self):
        with self.env():
            self.assertEqual(model.endpoint(), "http://localhost:1234/v1")
        for url in ("http://127.0.0.1:1/v1", "http://127.8.8.8/v1", "http://[::1]:1/v1",
                    "http://LOCALHOST:1/v1"):
            with self.env(BWTIDY_MODEL_URL=url + "/", LMSTUDIO_URL="http://ignored.example"):
                self.assertEqual(model.endpoint(), url)
        for url in ("http://192.168.1.2/v1", "http://localhost.example/v1", "not a url"):
            with self.env(LMSTUDIO_URL=url), self.assertRaises(SystemExit) as stop:
                model.endpoint()
            self.assertIn(f"Refusing to send vault metadata to {url}: not a loopback address.",
                          str(stop.exception))
        with self.env(LMSTUDIO_URL="http://192.168.1.2/v1", BWTIDY_ALLOW_REMOTE_LLM="1"):
            self.assertEqual(model.endpoint(), "http://192.168.1.2/v1")
        with self.env(LMSTUDIO_URL="http://192.168.1.2/v1", BWTIDY_ALLOW_REMOTE_LLM="yes"), \
                self.assertRaises(SystemExit):
            model.endpoint()

    def test_the_model_is_the_one_named_first(self):
        with mock.patch.object(model, "_chosen", "only one"):
            with self.env(BWTIDY_MODEL="new", LMSTUDIO_MODEL="old"):
                self.assertEqual(model.model_id(), "new")
            with self.env(LMSTUDIO_MODEL="old"):
                self.assertEqual(model.model_id(), "old")
            with self.env():
                self.assertEqual(model.model_id(), "only one")
        with self.env(), mock.patch.object(model, "_chosen", None):
            self.assertEqual(model.model_id(), "")

    def test_the_request_word_for_word(self):
        server, url = fake_lmstudio.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        fake_lmstudio.REQUESTS.clear()
        shape = folders.schema(["Work"])
        line = "1. id=1 | name='GitHub' | user='sam' | host='github.com'"
        entry = {"id": "1", "name": "GitHub", "username": "sam", "hostname": "github.com"}
        with self.env(BWTIDY_MODEL_URL=url, BWTIDY_MODEL="m"):
            self.assertEqual(folders.classify([entry], ["Work"]),
                             [{"id": "1", "folder": "Development"}])
        self.assertEqual(fake_lmstudio.REQUESTS, [{
            "model": "m", "temperature": 0, "top_p": 1, "max_tokens": 4096,
            "response_format": {"type": "json_schema", "json_schema": {
                "name": "assignments", "strict": True, "schema": shape}},
            "messages": [{"role": "system", "content": folders.SYSTEM_PROMPT},
                         {"role": "user", "content": folders.USER_TEMPLATE.format(
                             folders="- Work", n=1, entries=line)}]}])

    def test_a_reply_inside_a_code_fence_is_read_too(self):
        for reply in ('{"a": 1}', '```json\n{"a": 1}\n```', ' ```\n{"a": 1}\n```\n'):
            body = json.dumps({"choices": [{"message": {"content": reply}}]}).encode()
            with self.env(), mock.patch.object(model, "_OPENER") as opener:
                opener.open.return_value = io.BytesIO(body)
                self.assertEqual(model.ask("x", {}, "s", "u", timeout=5), {"a": 1}, reply)
            (request,), options = opener.open.call_args
            self.assertEqual(options, {"timeout": 5})
            self.assertEqual(request.full_url, "http://localhost:1234/v1/chat/completions")
            self.assertEqual(request.headers, {"Content-type": "application/json"})


class Polish(unittest.TestCase):
    def test_everything_the_backup_held_must_still_be_somewhere(self):
        old = login("old", ["https://Example.com/a?token=x", "https://b.example"], notes=" keep ")
        old["login"]["totp"] = "seed"
        self.assertEqual(polish.lost({"1": old}, []), [
            ("URL", "old", "example.com/a"), ("URL", "old", "b.example"),
            ("TOTP seed", "old", ""), ("note", "old", "")])
        elsewhere = login("new", ["https://example.com/A?TOKEN=x", "https://b.example"],
                          notes="keep")
        elsewhere["login"]["totp"] = "seed"
        self.assertEqual(polish.lost({"1": old}, [{"id": "n", "name": "note"}, elsewhere]), [])


class Dates(unittest.TestCase):
    def test_fractions_and_offsets(self):
        self.assertEqual(parse_date("2024-05-01T12:00:00.12345678+03:00").isoformat(),
                         "2024-05-01T12:00:00.123456+03:00")
        self.assertEqual(parse_date(" 2024-05-01T12:00:00.12345Z ").microsecond, 123450)
        self.assertEqual(parse_date("2024-05-01T12:00:00.5-01:00").isoformat(),
                         "2024-05-01T12:00:00.500000-01:00")


class Config(unittest.TestCase):
    def test_reading_the_settings_never_changes_the_defaults(self):
        with mock.patch.dict(os.environ, {"BWTIDY_CONFIG": "/nonexistent/bwtidy.json"}):
            config.load()["dead_domains"].append("example.com")
            self.assertEqual(config.load(), config.DEFAULTS)
        self.assertEqual(config.DEFAULTS["dead_domains"], [])


if __name__ == "__main__":
    unittest.main()
