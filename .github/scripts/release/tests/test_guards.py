"""Guards that a run on GitHub only shows when something is wrong: the judge of the controls, what a run may see, what the
test program has to say, and what a build and the inventory start from. Each is given what it has to refuse."""

import os
import shutil
import socket
import subprocess
import tempfile
import unittest
from unittest import mock

import build
import controls
import inventory
import lock
import package
import pins
import preflight
import runtime
import test_forms
import verify
from common import Refused, host_target, sha256_file, write_text


class Case(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = os.path.realpath(d.name)

    def refused(self, says, act, *a):
        with self.assertRaises(Refused) as e:
            act(*a)
        self.assertIn(says, str(e.exception))


class Judge(Case):
    """Who judges the controls: without this, a control that is accepted would look like one that is refused."""

    def test_a_control_has_to_be_refused_and_for_its_own_reason(self):
        def refuses(why):
            raise Refused(why)
        self.assertEqual(controls.refused("a fault", "because of it", lambda: refuses("refused because of it, here")), "a fault")
        self.refused("control 'a fault' was accepted", controls.refused, "a fault", "because of it", lambda: None)
        self.refused("control 'a fault' was refused for another reason: something else", controls.refused, "a fault", "because of it", lambda: refuses("something else"))
        with self.assertRaises(KeyError):
            controls.refused("a fault", "x", lambda: {}["x"])

    def controls(self, faults, expected):
        for name in (verify.PROGRAM, "plan.json", "shisan.map"):
            write_text(os.path.join(self.dir, name), "{}")
        good = os.path.join(self.dir, "good")
        write_text(os.path.join(good, "file"), "good")

        def check(tree):
            if os.path.exists(os.path.join(tree, "bad")):
                raise Refused("there is something bad")
        nothing = dict(planted=lambda _t: faults, ARCHIVES=(), INPUTS=(), linked=lambda _c: lambda *_a: None, run_forgotten=lambda *_a: [], run_places=lambda *_a: [], names=lambda _t: expected)
        with mock.patch.multiple(controls, **nothing), mock.patch.object(controls.lock, "check_program"):
            return controls.run_controls(good, "", self.dir, self.dir, self.dir, "linux-x64", check)

    def test_every_control_has_to_have_run(self):
        bad = lambda tree: write_text(os.path.join(tree, "bad"), "x")
        faults = [("one", bad, "something bad"), ("two", bad, "something bad")]
        self.assertEqual(self.controls(faults, ["one", "two"]), ["one", "two"])
        for ran, expected in ((faults[:1], ["one", "two"]), ([], ["one"]), (faults, ["one"]), (faults, ["two", "one"]), (faults[:1] * 2, ["one", "one"])):
            with self.subTest(ran=len(ran), expected=expected):
                self.refused("the controls did not run", self.controls, ran, expected)
        self.refused("control 'none' was accepted", self.controls, [("none", lambda _tree: None, "x")], ["none"])


class Place(Case):
    """A place that answers what a test tells it to."""

    def __init__(self, *a):
        super().__init__(*a)
        self.answers, self.asked, self.name, self.image = [], [], "here", None

    def run(self, *a, **how):
        if not a or not isinstance(a[0], dict):
            return super().run(*a, **how)
        self.asked.append(a)
        return self.answers.pop(0)

    def says(self, *answers):
        self.answers = list(answers)
        return self


class Runs(Place):
    def test_a_run_sees_only_what_it_is_given(self):
        for image in (None, "an image"):
            place = runtime.Place("x", image, self.dir)
            place.container, place.rule = "c", "(version 1)"
            argv = place.command({"B": "2", "A": "1"}, ["/usr/bin/env"], "/")
            whole = argv[argv.index("/usr/bin/env"):]
            with mock.patch.dict(os.environ, {"SHISAN_TEST_LEAK": "x"}):
                said = subprocess.run(whole, stdout=subprocess.PIPE, check=True).stdout.decode().split()
            self.assertEqual(sorted(said), ["A=1", "B=2"], image)

    def test_a_place_with_a_network_is_refused(self):
        ask = lambda image: runtime.Place.no_network(self)
        for image, good, bad in (("an image", (0, "lo\n", ""), ((0, "lo\neth0\n", ""), (0, "", ""), (1, "lo\n", ""), (0, "eth0\n", ""))), (None, (0, "denied\n", ""), ((0, "timed out\n", ""), (0, "", ""), (1, "denied\n", ""), (0, "[Errno 61] Connection refused\n", "")))):
            self.image = image
            self.says(good)
            ask(image)
            for answer in bad:
                with self.subTest(image=image, answer=answer):
                    self.says(answer)
                    self.assertRaises(Refused, ask, image)

    LISTED = (0, "shisan.executable.a\nshisan.executable.b\nshisan.other.c\n", "")

    def suite(self, answer, listed=LISTED, pattern=None):
        self.says(listed, answer)
        d = tempfile.mkdtemp(dir=self.dir)
        return runtime.check_suite(self, d, d, "suite", d, pattern)

    def test_the_whole_suite_has_to_pass(self):
        self.assertEqual(len(self.suite((0, "x: OK\nAll 3 tests passed (0.01s)\n", ""))), 3)
        for answer in ((1, "1 out of 3 tests failed\n", ""), (1, "All 3 tests passed (0.01s)\n", ""), (0, "All 2 tests passed (0.01s)\n", ""), (0, "All 30 tests passed\n", ""), (0, "", ""), (0, "not: All 3 tests passed\n", "")):
            with self.subTest(answer):
                self.refused("the test suite failed", self.suite, answer)
        good = (0, "x: SKIP\nAll 3 tests passed (0.01s)\n", "")
        self.refused("skipped a test", self.suite, good)
        good = (0, "All 3 tests passed (0.01s)\n", "")
        self.refused("lists no tests", self.suite, good, (0, "", ""))
        self.refused("lists no tests", self.suite, good, (1, self.LISTED[1], ""))
        self.refused("lists other tests", self.suite, good, (0, "a\na\nb\n", ""))
        self.refused("lists other tests", self.suite, good, self.LISTED, "/executable/")

    def test_a_stand_in_must_not_pass_for_the_program(self):
        def stand_in(answer):
            self.says(answer)
            return runtime.check_stand_in(self, tempfile.mkdtemp(dir=self.dir), "suite", self.dir, "1.0.0")
        fails = "  --version: FAIL (0.01s)\n    expected: shisan 1.0.0\n but got: shisan 0.0.0\n"
        self.assertEqual(stand_in((1, fails, "")), list(runtime.STAND_IN))
        for answer in ((0, "All 1 tests passed\n", ""), (0, fails, ""), (1, "", ""), (1, fails.replace("0.0.0", "?"), ""), (1, fails.replace("1.0.0", "?"), ""), (1, fails.replace("--version: FAIL", "other: FAIL"), "")):
            with self.subTest(answer):
                self.refused("a stand-in passes for the program", stand_in, answer)


class Start(Case):
    """What a build starts from."""

    def build(self, no_network=False):
        out = os.path.join(self.dir, "out")
        os.makedirs(out, exist_ok=True)
        build.build(host_target(), os.path.join(self.dir, "downloads"), "", out, os.path.join(self.dir, "work"), None, no_network, None, "x", 1)

    def test_nothing_is_built_from_inputs_that_were_not_checked(self):
        with mock.patch.object(build, "check_inputs", side_effect=Refused("another input")) as checked, mock.patch.object(build, "steps") as steps:
            self.refused("another input", self.build)
            self.assertEqual((checked.call_args[0][:2], steps.called, os.path.exists(os.path.join(self.dir, "work"))), ((host_target(), os.path.join(self.dir, "downloads")), False, False))
        self.assertRaises((Refused, OSError), self.build)

    def test_a_build_without_a_network_does_not_begin_with_one(self):
        with mock.patch.object(build, "check_inputs"), mock.patch.object(build, "steps") as steps:
            with mock.patch.object(build, "network_is_denied", lambda: False):
                self.refused("the network can be reached", self.build, True)
                self.assertFalse(steps.called)
            with mock.patch.object(build, "network_is_denied", lambda: True):
                self.build(True)
            self.assertTrue(steps.called)

    def test_a_network_that_is_only_slow_is_not_denied(self):
        def answers(*by_place):
            left = list(by_place)

            def connect(*_a, **_k):
                error = left.pop(0)
                if error:
                    raise error
                return mock.Mock()
            return mock.patch.object(socket, "create_connection", connect)
        unreachable, no_name, denied, slow = OSError(51, "Network is unreachable"), socket.gaierror(8, "no such name"), PermissionError(1, "Operation not permitted"), socket.timeout("timed out")
        for errors, expected in (((unreachable, no_name), True), ((denied, no_name), True), ((denied, denied), True), ((slow,), False), ((unreachable, slow), False), ((None,), False), ((unreachable, None), False)):
            with self.subTest(errors=errors), answers(*errors):
                self.assertIs(build.network_is_denied(), expected)


class Read(test_forms.Producer):
    """What was read, and is not to be taken for something else."""

    def test_another_lock_was_not_read(self):
        inventory.reviewed(lock.LOCK)
        other = os.path.join(self.dir, "lock")
        shutil.copy(lock.LOCK, other)
        with open(other, "a") as f:
            f.write("# one line more\n")
        self.assertNotEqual(sha256_file(other), inventory.REVIEWED)
        self.assertRaises(Refused, inventory.reviewed, other)

    def test_both_who_begin_with_the_lock_ask(self):
        argv = ["package.py", "--source", self.dir, "--source-sha", "a" * 40, "--tooling-sha", "b" * 40, "--tag", "v1.0.0", "--state", "candidate"] + ["--%s=%s" % (n, os.path.join(self.dir, n)) for n in ("downloads", "build", "dist")]
        with mock.patch.object(inventory, "reviewed", side_effect=Refused("nobody read this lock")) as asked:
            with mock.patch.object(package, "check_source"), mock.patch.object(package, "declared_version", lambda _c: "1.0.0"), mock.patch.object(package, "compile_offline") as compiled, mock.patch("sys.argv", argv), self.assertRaises(SystemExit) as e:
                package.main()
            self.assertIn("nobody read this lock", str(e.exception.code))
            self.assertFalse(compiled.called)
            root = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(preflight.__file__)), "../../.."))
            with self.assertRaises(Refused) as e:
                preflight.check_source(root, "v1.0.0")
            self.assertIn("nobody read this lock", str(e.exception))
            self.assertEqual([c[0] for c in asked.call_args_list], [(lock.LOCK,)] * 2)

    def test_the_text_of_one_library_does_not_pass_for_that_of_another(self):
        texts = os.path.join(self.dir, "texts")
        shutil.copytree(inventory.TEXTS, texts)
        make = lambda: inventory.licence_files("linux-x64", "1.0.0", self.dir, b"x" * 60, "n" * 60, "r" * 60)
        with mock.patch.object(inventory, "TEXTS", texts):
            make()
            shutil.copy(os.path.join(texts, "ghc/binary-0.8.9.3.txt"), os.path.join(texts, "ghc/array-0.5.8.0.txt"))
            with self.assertRaises(Refused) as e:
                make()
        self.assertIn("the licence text of GHC's library array-0.5.8.0 is another one", str(e.exception))
        self.assertIn("array-0.5.8.0", pins.GHC_LIBRARIES)

    test_every_name_that_it_writes_fits_its_text = None


if __name__ == "__main__":
    unittest.main()
