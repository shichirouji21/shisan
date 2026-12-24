import datetime
import unittest

import collect
import documented
import github
import package
import published
from common import TARGETS, Refused, sha256_bytes
from fake_github import FakeGitHub

COMMIT, TAG, REPO = "a" * 40, "v1.0.0", "o/rehearsal"
PUBLISHED = "2026-12-23T10:00:00Z"
HELD = ("mise by @jdx \u2013 installing 1 tool\nmise ERROR Failed to install github:o/rehearsal@latest: no versions found for github:o/rehearsal matching minimum_release_age (24h): it hid 1 release, "
        "the newest being 1.0.0 (released 2026-12-23, eligible 2026-12-24 10:00 UTC). Install that one now with `github:o/rehearsal@1.0.0`, or lower ...")


def at(text):
    return datetime.datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=datetime.timezone.utc)


class Age(unittest.TestCase):
    def ask(self, status=1, output=HELD, published_at=PUBLISHED, now="2026-12-23 12:00", version="1.0.0"):
        return published.too_young(status, output, REPO, version, published_at, at(now))

    def test_held_back_until_the_limit_ends(self):
        self.assertEqual(self.ask(), at("2026-12-24 10:00"))
        self.assertEqual(self.ask(now="2026-12-24 09:59"), at("2026-12-24 10:00"))

    def test_the_limit_is_the_one_the_client_names(self):
        self.assertEqual(self.ask(output=HELD.replace("24h", "72h")), at("2026-12-26 10:00"))

    def test_a_command_that_works_is_never_pending(self):
        for now in ("2026-12-23 12:00", "2026-12-25 12:00"):
            self.assertIsNone(self.ask(status=0, output="", now=now))

    def test_after_the_limit_a_refusal_is_a_failure(self):
        for now in ("2026-12-24 10:00", "2027-01-05 00:00"):
            with self.subTest(now), self.assertRaises(Refused):
                self.ask(now=now)

    def test_no_other_failure_becomes_pending(self):
        for output in ("", "mise ERROR HTTP status client error (403 rate limit exceeded)", "mise ERROR cannot verify shisan-v1.0.0-macos-arm64.tar.gz", "no versions found for github:o/rehearsal",
                       HELD.replace("github:o/rehearsal matching", "github:o/other matching"), HELD.replace("being 1.0.0", "being 0.9.0"), HELD.replace("being 1.0.0", "being 1.0.0-rc1")):
            with self.subTest(output), self.assertRaises(Refused):
                self.ask(output=output)

    def test_a_release_without_a_usable_time_is_refused(self):
        for when in (None, "", 0, "2026-12-23", "2026-13-01T00:00:00Z", "2026-12-23T10:00:00+01:00", "NaN", "2026-12-23T10:00:00Z\n", "2027-12-23T10:00:00Z"):
            for status in (0, 1):
                with self.subTest(when=when, status=status), self.assertRaises(Refused):
                    self.ask(status=status, published_at=when)


class Verdict(unittest.TestCase):
    WANTED = {"selected": "shisan-v1.0.0-linux-x64.tar.gz", "for": "linux-x64", "program": "1" * 64}

    def of(self, hand="passed", pinned="passed", unpinned="passed"):
        return published.verdict({name: {"state": state, "installed": self.WANTED} for name, state in zip(published.ROUTES, (hand, pinned, unpinned))}, self.WANTED)

    def test_a_pass_shows_that_the_program_of_the_archive_was_installed(self):
        good = {"state": "passed", "installed": self.WANTED}
        routes = {name: good for name in published.ROUTES}
        self.assertEqual(published.verdict(routes, dict(self.WANTED)), "passed")
        other = [dict(self.WANTED, **{key: value}) for key, value in (("selected", "shisan-v9.9.9-windows-x64.tar.gz"), ("for", "linux-arm64"), ("program", "2" * 64), ("program", None), ("more", 1))]
        for name in routes:
            for state in ("passed", "passed, not as written"):
                for shown in [None, {}, "x", list(self.WANTED), {"selected": None, "for": "", "program": 0}, {"selected": self.WANTED["selected"]}] + other:
                    with self.subTest(name=name, state=state, shown=shown), self.assertRaises(Refused) as e:
                        published.verdict(dict(routes, **{name: {"state": state, "installed": shown}}), self.WANTED)
                    self.assertIn("nothing shows that the program of the archive was installed: " + name, str(e.exception))
            with self.subTest(name), self.assertRaises(Refused):
                published.verdict(dict(routes, **{name: {"state": "passed"}}), self.WANTED)
        self.assertEqual(published.verdict(dict(routes, **{"mise, no version": {"state": "pending"}}), self.WANTED), "incomplete")

    def test_without_a_trusted_archive_nothing_passes(self):
        for nothing in (None, {}):
            with self.subTest(nothing), self.assertRaises(Refused):
                published.verdict({name: {"state": "passed", "installed": nothing} for name in published.ROUTES}, nothing)

    def test_only_three_passes_are_a_pass(self):
        self.assertEqual(self.of(), "passed")
        self.assertEqual(self.of(unpinned="pending"), "incomplete")
        self.assertEqual(self.of(unpinned="passed, not as written"), "incomplete")

    def test_nothing_else_can_be_pending_or_missing(self):
        for states in (dict(hand="pending"), dict(pinned="pending"), dict(pinned="passed, not as written"), dict(unpinned="failed"), dict(unpinned="not run"), dict(unpinned=""), dict(unpinned="passed by")):
            with self.subTest(states), self.assertRaises(Refused):
                self.of(**states)
        with self.assertRaises(Refused):
            published.verdict({name: {"state": "passed", "installed": self.WANTED} for name in published.ROUTES[:2]}, self.WANTED)


class Look(unittest.TestCase):
    def setUp(self):
        self.hub = FakeGitHub(REPO)
        self.addCleanup(self.hub.close)
        self.api = github.GitHub(REPO, None, self.hub.url, self.hub.url)
        self.hub.tag(TAG, COMMIT)
        self.release = self.hub.release(TAG, draft=False)
        self.hub.fault = {("GET", "releases/latest"): lambda h, _n: h.answer(200, self.release) or True}
        self.files = {package.asset_name(TAG, t): t.encode() for t in TARGETS}
        self.files["SHA256SUMS"] = collect.manifest({n: sha256_bytes(d) for n, d in self.files.items()}).encode()
        for name, data in self.files.items():
            self.hub.asset(self.release, name, data)
        self.kept = sha256_bytes(self.files["SHA256SUMS"])

    def look(self, manifest=None):
        return published.look(self.api, TAG, COMMIT, manifest or self.kept)

    def test_a_good_release(self):
        found = self.look()
        self.assertEqual((found["tag"], found["latest"], found["digests"]["SHA256SUMS"]), (TAG, TAG, self.kept))
        self.assertEqual([m for m, _p, _t in self.hub.log if m != "GET"], [])

    def test_files_that_agree_with_each_other_do_not_pass_for_the_kept_ones(self):
        with self.assertRaises(Refused) as e:
            self.look("0" * 64)
        self.assertIn("not the kept one", str(e.exception))

    def test_refusals(self):
        def draft(): self.release["draft"] = True
        def prerelease(): self.release["prerelease"] = True
        def fewer(): self.release["assets"].pop()
        def more(): self.hub.asset(self.release, "more", b"x")
        def no_digest(): self.release["assets"][0]["digest"] = None
        def half(): self.release["assets"][0]["state"] = "starter"
        def moved(): self.hub.tag(TAG, "b" * 40)
        def no_time(): self.release["published_at"] = None
        reasons = {draft: "still a draft", prerelease: "is a prerelease", fewer: "the release holds", more: "the release holds", no_digest: "with None, not sha256:", half: "is starter", moved: "names the commit", no_time: "no time of publication"}
        for change, reason in reasons.items():
            with self.subTest(change.__name__):
                self.setUp()
                # A server that hands out whatever has the tag, a draft too.
                self.hub.fault[("GET", "releases/tags/")] = lambda h, _n: h.answer(200, self.release) or True
                change()
                with self.assertRaises(Refused) as e:
                    self.look()
                self.assertIn(reason, str(e.exception))


class Documented(unittest.TestCase):
    TEXT = "# T\n\n### Install\n\nwords\n\n```sh\na shichirouji21/shisan\n# no heading\n```\n\n```nix\nx\n```\n\n```sh\nb\n```\n\n#### Below\n\n```sh\nc\n```\n\n### Next\n\n```sh\nd\n```\n"

    def test_takes_the_blocks_of_the_section(self):
        self.assertEqual(documented.commands(self.TEXT, "### Install"), ["a shichirouji21/shisan\n# no heading\n", "b\n", "c\n"])

    def test_refuses_a_section_that_is_missing_empty_or_there_twice(self):
        for text, heading in ((self.TEXT, "### Gone"), (self.TEXT, "## Install"), (self.TEXT + "### Install\n", "### Install"), ("### Install\n\nwords\n", "### Install"),
                              ("### Install\n\n```sh\n\n```\n", "### Install"), ("### Install\n\n```text\nx\n```\n", "### Install"), ("### Install\n## Up\n```sh\nx\n```\n", "### Install")):
            with self.subTest(text[:30]), self.assertRaises(Refused):
                documented.commands(text, heading)

    def test_puts_a_rehearsal_repository_in_the_place_of_the_real_one(self):
        self.assertEqual(documented.for_repository("get shichirouji21/shisan/x", "o/rehearsal"), "get o/rehearsal/x")
        with self.assertRaises(Refused):
            documented.for_repository("get somebody/else", "o/rehearsal")


if __name__ == "__main__":
    unittest.main()
