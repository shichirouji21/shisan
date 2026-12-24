import contextlib
import io
import os
import signal
import sys
import tempfile
import unittest
from unittest import mock

import collect
import github
import package
from common import TARGETS, Refused, sha256_bytes
from fake_github import FakeGitHub

COMMIT, OTHER, TAG = "a" * 40, "b" * 40, "v1.0.0"
NAMES = sorted([package.asset_name(TAG, t) for t in TARGETS] + ["SHA256SUMS"])


class Case(unittest.TestCase):
    def setUp(self):
        self.hub = FakeGitHub()
        self.addCleanup(self.hub.close)
        self.api = github.GitHub("o/r", "made-up-token", self.hub.url, self.hub.url)
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.bundle = d.name
        held = {package.asset_name(TAG, t): ("archive for " + t).encode() for t in TARGETS}
        for name, data in held.items():
            self.write(name, data)
        self.write("SHA256SUMS", collect.manifest({n: sha256_bytes(d) for n, d in held.items()}).encode())

    def write(self, name, data):
        with open(os.path.join(self.bundle, name), "wb") as f:
            f.write(data)

    def bytes_of(self, name):
        with open(os.path.join(self.bundle, name), "rb") as f:
            return f.read()

    def posts(self):
        return [p for m, p, _t in self.hub.log if m == "POST"]

    def refused(self, says, action, *args, **kwargs):
        with self.assertRaises(Refused) as e:
            action(*args, **kwargs)
        self.assertIn(says, str(e.exception))
        return str(e.exception)


class Tag(Case):
    def test_an_annotated_tag_is_peeled(self):
        self.hub.tag(TAG, COMMIT)
        self.assertEqual(self.api.commit(TAG), COMMIT)

    def test_a_tag_of_a_tag_is_peeled(self):
        self.hub.tag(TAG, COMMIT)
        self.hub.tags["c" * 40] = self.hub.refs[TAG]
        self.hub.refs[TAG] = {"type": "tag", "sha": "c" * 40}
        self.assertEqual(self.api.commit(TAG), COMMIT)

    def test_only_the_digits_of_a_version_are_digits(self):
        """The stand-in has such a tag, so only the form of the name can refuse it; and no question is asked."""
        for tag in ("v\u0661.0.0", "v1.\u0660.0", "v1.0.\u0967", "v1.0.0\n", "v1.0", "v1.0.0-rc1", "1.0.0"):
            with self.subTest(tag), mock.patch.object(self.api, "peel", lambda _tag: COMMIT):
                self.refused("not a release tag", self.api.commit, tag)
        with mock.patch.object(self.api, "peel", lambda _tag: COMMIT):
            self.assertEqual(self.api.commit("v10.20.30"), COMMIT)

    def test_only_a_plain_number_is_the_id_of_a_release(self):
        for bad in ("\u0661", "1\u0660", "0", "01", "1\n", "", "1/assets", None):
            with self.subTest(bad), mock.patch.object(self.api, "get", lambda _path: {}):
                self.refused("not the id of a release", self.api.release, bad)

    def test_refusals(self):
        self.refused("answers 404", self.api.commit, TAG)
        self.hub.tag(TAG, COMMIT, annotated=False)
        self.refused("not an annotated tag", self.api.commit, TAG)
        self.hub.tags["d" * 40] = {"type": "tree", "sha": COMMIT}
        self.hub.refs[TAG] = {"type": "tag", "sha": "d" * 40}
        self.refused("names a tree", self.api.commit, TAG)
        for tag in ("1.0.0", "v1.0", "v1.0.0-rc1", "v1.0.0/../v2", "", "v1.0.0\n"):
            with self.subTest(tag):
                self.refused("not a release tag", self.api.commit, tag)


class Draft(Case):
    def setUp(self):
        super().setUp()
        self.hub.tag(TAG, COMMIT)

    def test_finds_the_empty_draft_on_a_later_page(self):
        for n in range(230):
            self.hub.release("v0.%d.0" % n, draft=False)
        wanted = self.hub.release(TAG)
        self.assertEqual(self.api.draft(TAG, COMMIT), wanted["id"])

    def test_refuses_two_even_when_the_second_is_far_behind(self):
        self.hub.release(TAG)
        for n in range(230):
            self.hub.release("v0.%d.0" % n, draft=False)
        self.hub.release(TAG)
        self.refused("2 releases for v1.0.0", self.api.draft, TAG, COMMIT)

    def test_refuses_none(self):
        self.refused("0 releases for v1.0.0", self.api.draft, TAG, COMMIT)

    def test_a_failed_page_is_not_the_end_of_the_list(self):
        self.hub.release(TAG)
        for status, body in ((500, b"{}"), (403, b"rate limit"), (200, b"<html>"), (200, b"{}")):
            with self.subTest(status=status, body=body):
                self.hub.fault = {("GET", r"releases\?.*page=2"): lambda h, n: h.answer(status, body) or True}
                with self.assertRaises(Refused):
                    self.api.draft(TAG, COMMIT)

    def test_refuses_what_is_no_empty_draft(self):
        cases = {"published": dict(draft=False), "immutable": dict(immutable=True), "prerelease": dict(prerelease=True)}
        for name, state in cases.items():
            with self.subTest(name):
                self.hub.releases = []
                self.hub.release(TAG, **state)
                with self.assertRaises(Refused):
                    self.api.draft(TAG, COMMIT)
        self.hub.releases = []
        self.hub.asset(self.hub.release(TAG), "x", b"x", state="starter")
        self.refused("holds x; expected: nothing", self.api.draft, TAG, COMMIT)

    def test_refuses_another_commit(self):
        self.hub.release(TAG)
        self.refused("names the commit " + COMMIT, self.api.draft, TAG, OTHER)


class Attach(Case):
    def setUp(self):
        super().setUp()
        self.hub.tag(TAG, COMMIT)
        self.release = self.hub.release(TAG)
        self.id = self.release["id"]

    def attach(self):
        self.api.attach(TAG, COMMIT, self.id, self.bundle, say=lambda _: None)

    def test_sends_every_file_once_and_reads_them_back(self):
        self.attach()
        self.assertEqual(sorted(a["name"] for a in self.release["assets"]), NAMES)
        self.assertEqual(len(self.posts()), 4)
        self.assertEqual(sum(1 for m, p, _t in self.hub.log if p.startswith("/storage/")), 4)
        self.assertTrue(self.release["draft"])

    def test_the_token_does_not_follow_a_redirect(self):
        self.attach()
        self.assertEqual({t for _m, p, t in self.hub.log if p.startswith("/storage/")}, {False})
        self.assertEqual({t for _m, p, t in self.hub.log if not p.startswith("/storage/")}, {True})

    def test_writes_nothing_when_something_is_wrong_before(self):
        def published(): self.release["draft"] = False
        def moved(): self.hub.tag(TAG, OTHER)
        def filled(): self.hub.asset(self.release, "SHA256SUMS", b"x")
        def renamed(): self.release["tag_name"] = "v1.0.1"
        def changed(): self.write(NAMES[1], b"other")
        def extra(): self.write("more", b"")
        def fewer(): os.remove(os.path.join(self.bundle, NAMES[2]))
        for change in (published, moved, filled, renamed, changed, extra, fewer):
            with self.subTest(change.__name__):
                self.setUp()
                change()
                with self.assertRaises(Refused):
                    self.attach()
                self.assertEqual(self.posts(), [])

    def test_a_file_that_changes_after_its_checksum_was_read_is_not_sent(self):
        real = github.files_of

        def then_changed(*a):
            digests = real(*a)
            self.write(NAMES[1], b"other bytes")
            return digests
        with mock.patch.object(github, "files_of", then_changed):
            self.assertIn("No file was sent.", self.refused(NAMES[1] + " changed", self.attach))
        self.assertEqual(self.posts(), [])

    def assert_inventory(self, text, names, state="draft"):
        """The refusal lists every file that the release holds, with size, state and digest."""
        self.assertIn("The %s %d of %s holds %d files:" % (state, self.id, self.release["tag_name"], len(names)), text)
        for a in self.release["assets"]:
            self.assertIn("  %s, %s bytes, %s, %s" % (a["name"], a["size"], a["state"], a["digest"]), text)
        self.assertEqual([a["name"] for a in self.release["assets"]], list(names))

    def at_the_third_write(self, change):
        """Something happens after two files were sent, before the checks for the third."""
        done = []

        def before(method, path):
            if len(self.posts()) == 2 and method == "GET" and "git/ref" in path and not done:
                done.append(1)
                change()
        self.hub.before = before

    def test_a_moved_tag_and_a_foreign_file_end_it_with_an_inventory(self):
        for change, says, more in ((lambda: self.hub.tag(TAG, OTHER), "names the commit " + OTHER, []), (lambda: self.release.update(tag_name="v1.0.1"), "release %d is for v1.0.1", []), (lambda: self.hub.asset(self.release, "foreign", b"xyz"), "holds SHA256SUMS, foreign, ", ["foreign"])):
            with self.subTest(says):
                self.setUp()
                self.at_the_third_write(change)
                text = self.refused(says % self.id if "%d" in says else says, self.attach)
                self.assertIn("Writes begun: %s; confirmed: %s. Nothing was tried again, and nothing was removed." % ((", ".join(NAMES[:2]),) * 2), text)
                self.assert_inventory(text, NAMES[:2] + more)
                self.assertEqual(len(self.posts()), 2)

    def test_an_answer_in_another_form_is_a_refusal_with_what_is_known(self):
        for body in ({"id": 1}, [], {"assets": [{"id": 1}]}, {"assets": [None]}, {"assets": 3}, None):
            with self.subTest(body):
                self.setUp()
                broken = lambda h, _n: len(self.posts()) == 2 and (h.answer(200, dict(self.release, **body) if isinstance(body, dict) else body) or True)
                self.hub.fault = {("GET", r"releases/\d+$"): broken}
                text = self.refused("Nothing was tried again", self.attach)
                self.assertEqual(len(self.posts()), 2)
                self.assertRegex(text, r"What the draft holds is not known|holds \d files")
                self.assertNotRegex(text, r"^[A-Za-z]*Error", "a sentence and not the name of an error of Python")

    def test_a_release_that_is_published_while_the_files_are_read_back_is_not_called_a_draft(self):
        def before(_method, path):
            if path.startswith("/storage/"):
                self.release["draft"] = False
        self.hub.before = before
        text = self.refused("the release of v1.0.0 is published; its files are final", self.attach)
        self.assert_inventory(text, NAMES, state="PUBLISHED release")

    def test_a_second_release_of_the_tag_ends_it_before_the_first_write(self):
        for draft in (True, False):
            with self.subTest(draft):
                self.setUp()
                self.hub.release(TAG, draft=draft)
                self.assertIn("No file was sent.", self.refused("2 releases for v1.0.0", self.attach))
                self.assertEqual(self.posts(), [])

    def test_another_draft_than_the_one_that_was_found_is_refused(self):
        self.id += 1
        self.refused("the empty draft of v1.0.0 is not ", self.attach)
        self.assertEqual(self.posts(), [])

    def test_stops_when_somebody_else_changes_something_between_two_files(self):
        def published(): self.release["draft"] = False
        def moved(): self.hub.tag(TAG, OTHER)
        def added(): self.hub.asset(self.release, "foreign", b"x")
        def removed(): self.release["assets"].clear()
        def replaced(): self.release["assets"][0]["digest"] = "sha256:" + "0" * 64
        for change in (published, moved, added, removed, replaced):
            with self.subTest(change.__name__):
                self.setUp()
                done = []

                def before(method, _path):
                    if len(self.posts()) == 2 and method == "GET" and not done:
                        done.append(1)
                        change()
                self.hub.before = before
                with self.assertRaises(Refused):
                    self.attach()
                self.assertEqual(len(self.posts()), 2)

    def test_an_unclear_answer_to_a_write_ends_it_and_shows_what_is_there(self):
        def cut(h, _n):
            h.connection.close()
            return True
        answers = {"server error": lambda h, n: n == 3 and (h.answer(502, b"") or True), "no answer": lambda h, n: n == 3 and cut(h, n),
                   "exists already": lambda h, n: n == 3 and (h.answer(422, b"{}") or True), "accepted, not created": lambda h, n: n == 3 and (h.answer(202, b"{}") or True)}
        for name, fault in answers.items():
            with self.subTest(name):
                self.setUp()
                self.hub.fault = {("POST", "assets"): fault}
                text = self.refused("Writes begun: %s; confirmed: %s. Nothing was tried again" % (", ".join(NAMES[:3]), ", ".join(NAMES[:2])), self.attach)
                self.assert_inventory(text, NAMES[:2])
                self.assertEqual(len(self.posts()), 3)
                self.assertEqual(len(self.release["assets"]), 2)

    def test_a_file_that_GitHub_stored_differently_is_refused(self):
        for more in ({"digest": "sha256:" + "0" * 64}, {"digest": None}, {"state": "starter"}):
            with self.subTest(more):
                self.setUp()

                def stored(h, _n):
                    self.hub.asset(self.release, NAMES[0], b"x", **more)
                    return h.answer(201, b"{}") or True
                self.hub.fault = {("POST", "assets"): stored}
                self.refused("not sha256:", self.attach)
                self.assertEqual(len(self.posts()), 1)

    def test_a_download_that_differs_is_refused_although_the_digest_is_right(self):
        self.hub.fault = {("GET", "/storage/"): lambda h, n: n == 3 and (h.answer(200, b"other") or True)}
        self.refused("downloads with the checksum", self.attach)


    def ends(self, reached, act):
        """`attach` ends by what `act` does, once `reached(method, path)` says so. Returns the refusal, or what an
        interrupted one left on stderr."""
        done, said = [], io.StringIO()

        def before(method, path):
            if not done and reached(method, path):
                done.append(1)
                act()
        self.hub.before = before
        with contextlib.redirect_stderr(said):
            try:
                self.attach()
            except Refused as e:
                return str(e)
            except (KeyboardInterrupt, SystemExit) as e:
                return "%s\n%s" % (type(e).__name__, said.getvalue())
        self.fail("attach did not end")

    # Where a run can end once it has begun to write: before the third file, while the third is sent, and after the last.
    MOMENTS = {"between two files": (2, 2, lambda s: lambda m, p: len(s.posts()) == 2 and m == "GET"),
               "after the last file": (4, 4, lambda s: lambda m, p: len(s.posts()) == 4 and m == "GET"),
               "while they are read back": (4, 4, lambda s: lambda m, p: p.startswith("/storage/"))}

    def test_however_it_ends_after_a_write_it_says_what_the_draft_holds(self):
        """Every class of end: the client's own request fails with it, whatever it is."""
        class Odd(Exception):
            pass
        ends = (FileNotFoundError(2, "gone"), PermissionError(13, "no"), KeyError("id"), ValueError("x"), RuntimeError("x"), MemoryError(), RecursionError("x"), AssertionError("x"), Odd("x"), KeyboardInterrupt(), SystemExit("ended by signal 15"))
        for moment, (begun, held, when) in self.MOMENTS.items():
            for end in ends:
                with self.subTest(moment=moment, end=type(end).__name__):
                    self.setUp()
                    real, pending = self.api.request, []
                    reached = when(self)

                    def request(method, url, **more):
                        if pending and pending.pop():
                            raise end
                        return real(method, url, **more)
                    # The stand-in answers one more question and the next one fails, so the moment is one the server saw.
                    with mock.patch.object(self.api, "request", request):
                        text = self.ends(reached, lambda: pending.append(True))
                    self.assertIn(type(end).__name__, text)
                    self.assertIn("Writes begun: %s; confirmed: %s. Nothing was tried again, and nothing was removed." % ((", ".join(NAMES[:begun]),) * 2), text)
                    self.assert_inventory(text, NAMES[:held])
                    self.assertEqual(len(self.posts()), begun)

    def test_a_bundle_that_can_no_longer_be_read_ends_it_with_an_inventory(self):
        gone = lambda: os.remove(os.path.join(self.bundle, NAMES[2]))
        text = self.ends(self.MOMENTS["between two files"][2](self), gone)
        # The bytes were read before the first write, so all four are sent, and the comparison finds the file gone.
        self.assertIn("Writes begun: " + ", ".join(NAMES), text)
        self.assert_inventory(text, NAMES)

    def test_a_printer_that_is_gone_ends_it_with_an_inventory(self):
        def say(_text):
            raise BrokenPipeError(32, "Broken pipe")
        text = self.refused("BrokenPipeError", self.api.attach, TAG, COMMIT, self.id, self.bundle, say)
        self.assertIn("Writes begun: %s; confirmed: %s." % ((NAMES[0],) * 2), text)
        self.assert_inventory(text, NAMES[:1])

    def main(self, act, at=None, then=None):
        """The command itself, ended by `act` between the second and the third file, or by `then` once `at` says so."""
        said = io.StringIO()
        for number in (signal.SIGINT, signal.SIGTERM):
            self.addCleanup(signal.signal, number, signal.getsignal(number))
        done = []

        def before(method, _path):
            if at and at(method) and not done:
                done.append(1)
                then()
            elif not at and len(self.posts()) == 2 and method == "GET" and len(done) < 2:
                act(done)
        self.hub.before = before
        argv = ["github.py", "attach", "--repo", "o/r", "--tag", TAG, "--commit", COMMIT, "--id", str(self.id), "--bundle", self.bundle]
        with mock.patch.object(github, "GitHub", lambda *_a: self.api), mock.patch.object(sys, "argv", argv), contextlib.redirect_stderr(said), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as e:
                github.main()
        return e.exception, said.getvalue()

    def test_a_signal_to_the_command_leaves_an_inventory(self):
        for number in (signal.SIGTERM, signal.SIGINT):
            with self.subTest(number):
                self.setUp()

                def act(done):
                    if not done:
                        done.append(1)
                        os.kill(os.getpid(), number)
                end, text = self.main(act)
                self.assertEqual(end.code, "ended by signal %d" % number)
                self.assertIn("Writes begun: %s; confirmed: %s." % ((", ".join(NAMES[:2]),) * 2), text)
                self.assert_inventory(text, NAMES[:2])
                self.assertEqual(len(self.posts()), 2)

    def test_a_signal_during_the_inventory_of_a_refusal_does_not_silence_it(self):
        """The third write is refused, and the signal comes while GitHub is asked what the draft holds."""
        for number in (signal.SIGTERM, signal.SIGINT):
            with self.subTest(number):
                self.setUp()
                self.hub.fault = {("POST", "assets"): lambda h, n: n == 3 and (h.answer(502, b"bad gateway") or True)}
                end, text = self.main(lambda _done: None, at=lambda method: len(self.posts()) == 3 and method == "GET", then=lambda: os.kill(os.getpid(), number))
                self.assertEqual(end.code, "ended by signal %d" % number)
                self.assertIn("was answered with 502", text)
                self.assertIn("Writes begun: %s; confirmed: %s. Nothing was tried again" % (", ".join(NAMES[:3]), ", ".join(NAMES[:2])), text)
                self.assertEqual(len(self.posts()), 3)

    def test_a_second_signal_does_not_take_back_what_was_written(self):
        """A runner that cancels sends SIGINT and then SIGTERM. The second may come while GitHub is asked."""
        def act(done):
            done.append(1)
            os.kill(os.getpid(), signal.SIGINT if len(done) == 1 else signal.SIGTERM)
        end, text = self.main(act)
        self.assertEqual(end.code, "ended by signal %d" % signal.SIGTERM)
        self.assertIn("Writes begun: %s; confirmed: %s." % ((", ".join(NAMES[:2]),) * 2), text)
        self.assertEqual(len(self.posts()), 2)


class AnotherForm(Case):
    """An answer that is no answer of GitHub's is a refusal wherever it is read, and not a crash."""

    def setUp(self):
        super().setUp()
        self.hub.tag(TAG, COMMIT)
        self.release = self.hub.release(TAG)

    def broken(self, pattern, *bodies):
        for body in bodies:
            with self.subTest(pattern=pattern, body=body):
                self.hub.fault = {("GET", pattern): lambda h, _n: h.answer(200, body) or True}
                yield

    def test_commit(self):
        for pattern, bodies in ((r"git/ref/", ({"ref": "refs/tags/" + TAG}, {"ref": "refs/tags/" + TAG, "object": None}, {"ref": "refs/tags/" + TAG, "object": {"type": "tag"}}, {"ref": "refs/tags/" + TAG, "object": []})),
                                (r"git/tags/", ({}, [], None, {"object": {"type": "commit"}}, {"object": {"type": "commit", "sha": 7}}))):
            for _ in self.broken(pattern, *bodies):
                self.refused("in a form that is not known here", self.api.commit, TAG)

    def test_draft(self):
        for _ in self.broken(r"releases\?.*&page=1$", [None], [{}], [3], [{"tag_name": TAG}]):
            self.refused("", self.api.draft, TAG, COMMIT)
        for _ in self.broken(r"releases\?.*&page=1$", [None], [{}], [3]):
            self.refused("in a form that is not known here", self.api.draft, TAG, COMMIT)

    def test_compare(self):
        whole = [{"id": 1, "name": n, "state": "uploaded", "digest": "sha256:" + sha256_bytes(self.bytes_of(n))} for n in NAMES]
        good = {"id": self.release["id"], "tag_name": TAG, "draft": True, "prerelease": False}
        for _ in self.broken(r"releases/\d+$", dict(good, assets=[None]), dict(good, assets=[{}]), dict(good, assets=[dict(a, id="x") for a in whole])):
            self.refused("in a form that is not known here", self.api.compare, TAG, COMMIT, self.release["id"], self.bundle, True, lambda _: None)


class Compare(Case):
    def setUp(self):
        super().setUp()
        self.hub.tag(TAG, COMMIT)
        self.release = self.hub.release(TAG)
        for name in NAMES:
            self.hub.asset(self.release, name, self.bytes_of(name))

    def compare(self, draft):
        self.api.compare(TAG, COMMIT, self.release["id"], self.bundle, draft, say=lambda _: None)

    def test_knows_a_draft_from_a_public_release(self):
        self.compare(draft=True)
        self.refused("still a draft", self.compare, draft=False)
        self.release["draft"] = False
        self.compare(draft=False)
        self.refused("published; its files are final", self.compare, draft=True)
        self.assertEqual(self.posts(), [])

    def test_a_release_that_agrees_with_itself_is_not_enough(self):
        # Another archive and a SHA256SUMS that fits it: only the kept bundle shows the difference.
        other = b"another archive"
        digests = {n: sha256_bytes(self.bytes_of(n)) for n in NAMES if n != "SHA256SUMS"}
        digests[NAMES[1]] = sha256_bytes(other)
        self.release["assets"].clear()
        for name in NAMES:
            self.hub.asset(self.release, name, other if name == NAMES[1] else collect.manifest(digests).encode() if name == "SHA256SUMS" else self.bytes_of(name))
        with self.assertRaises(Refused):
            self.compare(draft=True)


if __name__ == "__main__":
    unittest.main()
