"""check.py and package.py with their heavy parts taken as done: what is left are the calls that hold a build and its
receipt together. A call that is gone shows here and not only in a hosted run."""

import argparse
import gzip
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import archive
import build
import check
import collect
import controls
import inventory
import live
import package
import pins
import runtime
import test_collect
import test_verify
import verify
from common import TARGETS, Refused, host_target, read_text, sha256_file, write_json, write_text


class Case(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir, self.target = os.path.realpath(d.name), host_target()
        self.record = test_verify.Paths("record").record(self.target)

    def stubs(self, *several):
        for patch in several:
            patch.start()
            self.addCleanup(patch.stop)


class Ready(Case):
    """An archive and the directory of its build, with the heavy parts taken as done."""

    def setUp(self):
        super().setUp()
        self.file = os.path.join(self.dir, package.asset_name("v1.0.0", self.target))
        write_text(self.file, "an archive")
        good = test_collect.checks(self.target)
        self.members = members = {verify.PROGRAM: "0" * 64, package.RECORD: "1" * 64, "licenses/sources/" + package.SOURCE: "2" * 64}
        for name in check.USED:
            write_text(os.path.join(self.dir, "out", name), "the build's " + name)
        self.built = {"target": self.target, "network_denied": True, "gmp_source_sha256": pins.GMP_SHA256, "source_archive_sha256": "2" * 64,
                      "sha256": dict({name: sha256_file(os.path.join(self.dir, "out", name)) for name in check.USED}, shisan="0" * 64)}
        tools = test_collect.TOOLS[self.target.split("-")[0]]
        self.stubs(mock.patch.object(package, "check_source"), mock.patch.object(archive, "unpack", lambda _f, into: os.mkdir(into)), mock.patch.object(verify, "check_tree", lambda *_a: {"tools": tools}),
                   mock.patch.object(verify, "members", lambda _t: members), mock.patch.object(controls, "run_controls", lambda *_a: good["controls"]), mock.patch.object(runtime, "fetch_images"),
                   mock.patch.object(runtime, "check_all", lambda *_a: good["runtime"]), mock.patch.object(check, "suite_and_relinked", lambda *_a: (good["suite"], good["relinked"])), mock.patch.object(live, "check", lambda *_a: good["live"]))
        self.a = argparse.Namespace(archive=self.file, source=self.dir, source_sha="a" * 40, tooling_sha="b" * 40, tag="v1.0.0", state="candidate", build=self.dir, run=json.dumps(test_collect.RUN), no_live=False)

    def check(self, record, **changed):
        write_json(os.path.join(self.dir, "out/build-info.json"), dict(self.built, places=record, **changed))
        return check.check(self.a, self.dir, lambda _what: None)


class Check(Ready):
    def test_a_whole_check_gives_a_receipt_with_the_places(self):
        receipt = self.check(self.record)
        self.assertEqual(receipt["checks"]["places"], sorted(self.record))
        collect.check_receipt(receipt, self.target, test_collect.EXPECTED)

    def test_the_places_of_the_real_build_are_held_against_the_search(self):
        for change, says in (({"host build": ["/srv/agent", "/srv/agent"]}, "the build used places that the search for places does not know: /srv/agent"), ({"build work": ["/build", "/build"]}, "the build did not run in ")):
            with self.subTest(change), self.assertRaises(Refused) as e:
                self.check(dict(self.record, **change))
            self.assertIn(says, str(e.exception))
        for name in ("host checkout", "build work"):
            with self.subTest(name), self.assertRaises(Refused):
                self.check({n: p for n, p in self.record.items() if n != name})
        with self.assertRaises(Refused):
            self.check(None)

    def refused(self, says, act):
        with self.assertRaises(Refused) as e:
            act()
        self.assertIn(says, str(e.exception))

    def test_the_record_of_the_build_is_of_this_archive(self):
        for key, values in {"target": ("plan9-mips", None), "network_denied": (False, None, 1, "yes"), "gmp_source_sha256": ("e" * 64, None), "source_archive_sha256": ("e" * 64, None)}.items():
            for value in values:
                with self.subTest(key=key, value=value):
                    self.refused("the record of the build is of something else", lambda: self.check(self.record, **{key: value}))
        self.refused("by its program: %s, not %s" % ("f" * 64, "0" * 64), lambda: self.check(self.record, sha256=dict(self.built["sha256"], shisan="f" * 64)))
        for nothing in (None, [], "x"):
            self.refused("has no checksums", lambda: self.check(self.record, sha256=nothing))

    def test_every_file_that_is_used_is_the_one_that_the_build_left(self):
        for name in check.USED:
            with self.subTest(name):
                self.setUp()
                self.refused("the build left other files than its record says: " + name, lambda: self.check(self.record, sha256={k: v for k, v in self.built["sha256"].items() if k != name}))
                write_text(os.path.join(self.dir, "out", name), "left by an earlier run")
                self.refused("the build left other files than its record says: " + name, lambda: self.check(self.record))
                os.remove(os.path.join(self.dir, "out", name))
                self.refused("the build left other files than its record says: " + name, lambda: self.check(self.record))

    def test_nothing_changes_while_it_is_checked(self):
        """The live checks are the last of the checks; whatever changes until then is noticed."""
        reached = test_collect.checks(self.target)["live"]

        def meanwhile(change):
            return mock.patch.object(live, "check", lambda *_a: change() or reached)
        with meanwhile(lambda: write_text(self.file, "another archive")):
            self.refused("the archive changed while it was checked", lambda: self.check(self.record))
        self.setUp()
        with meanwhile(lambda: self.members.update(more="3" * 64)), mock.patch.object(verify, "members", lambda _t: dict(self.members)):
            self.refused("the unpacked files changed while they were checked", lambda: self.check(self.record))
        self.setUp()
        with meanwhile(lambda: write_text(os.path.join(self.dir, "out/shisan-test"), "another")):
            self.refused("the build left other files than its record says: shisan-test", lambda: self.check(self.record))

    def test_the_archive_has_the_name_of_this_target(self):
        other = next(package.asset_name("v1.0.0", t) for t in TARGETS if t != self.target)
        for name in (other, package.asset_name("v1.0.1", self.target), "shisan.tar.gz"):
            with self.subTest(name):
                self.a.archive = os.path.join(self.dir, name)
                write_text(self.a.archive, "an archive")
                self.refused("%s is not the archive for %s" % (name, self.target), lambda: self.check(self.record))

    def test_without_the_live_checks_there_is_no_receipt(self):
        self.a.no_live = True
        self.assertIsNone(self.check(self.record))


class Failure(Case):
    def test_every_failure_of_the_command_is_written_down(self):
        for error in (Refused("made to fail"), KeyError("x"), subprocess.TimeoutExpired(["suite"], 600)):
            def fails(*_a):
                raise error
            evidence = os.path.join(self.dir, "evidence " + type(error).__name__)
            argv = ["check.py"] + ["--%s=x" % n for n in ("archive", "source", "source-sha", "tooling-sha", "tag", "build", "run")] + ["--state=candidate", "--evidence=" + evidence]
            with self.subTest(error), mock.patch.object(check, "check", fails), mock.patch.object(sys, "argv", argv), self.assertRaises((SystemExit, KeyError, subprocess.TimeoutExpired)):
                check.main()
            text = read_text(os.path.join(evidence, "failure.txt"))
            self.assertIn("made to fail" if isinstance(error, Refused) else type(error).__name__ + ": ", text)


class Earlier(Ready):
    """What an earlier run left is never taken for a result."""

    def command(self, evidence="evidence"):
        write_json(os.path.join(self.dir, "out/build-info.json"), dict(self.built, places=self.record))
        argv = ["check.py", "--archive", self.file, "--source", self.dir, "--source-sha", "a" * 40, "--tooling-sha", "b" * 40, "--tag", "v1.0.0", "--state", "candidate", "--build", self.dir, "--evidence", os.path.join(self.dir, evidence), "--run", self.a.run]
        with mock.patch.object(sys, "argv", argv), mock.patch("builtins.print"):
            check.main()

    def test_a_receipt_that_is_there_ends_it(self):
        self.command()
        first = read_text(self.file + ".receipt.json")
        self.assertEqual(json.loads(first)["sha256"], sha256_file(self.file))
        with gzip.open(os.path.join(self.dir, "evidence/shisan.map.gz"), "rt") as f:
            self.assertEqual(f.read(), "the build's shisan.map")
        with self.assertRaises(SystemExit) as e:
            self.command("another")
        self.assertIn("there is a receipt beside the archive already", str(e.exception.code))
        os.remove(self.file + ".receipt.json")
        with self.assertRaises(SystemExit):
            self.command()
        self.assertFalse(os.path.exists(self.file + ".receipt.json"))
        self.command("another")

    def test_a_failed_check_leaves_no_receipt(self):
        with mock.patch.object(live, "check", side_effect=Refused("the live checks failed")), self.assertRaises(SystemExit):
            self.command()
        self.assertFalse(os.path.exists(self.file + ".receipt.json"))


class Package(Case):
    """package.py writes the places of both sides of a build before it puts the archive together."""

    def test_the_record_of_a_build_is_whole_when_the_archive_is_made(self):
        inside = {n: p for n, p in self.record.items() if not n.startswith(("host ", "runner "))}
        seen = []
        out = os.path.join(self.dir, "build/out")
        assembled = lambda *_a: seen.append(json.loads(read_text(os.path.join(out, "build-info.json"))))
        packed = lambda _tree, file: write_text(file, "x")
        self.stubs(mock.patch.object(package, "check_source"), mock.patch.object(package, "declared_version", lambda _c: "1.0.0"), mock.patch.object(inventory, "reviewed"), mock.patch.object(package, "export"), mock.patch.object(build, "acquire"),
                   mock.patch.object(package, "marked_gmp"), mock.patch.object(package, "compile_offline", lambda *_a: write_json(os.path.join(out, "build-info.json"), {"target": self.target, "places": inside})),
                   mock.patch.object(package, "assemble", assembled), mock.patch.object(archive, "pack", packed), mock.patch("builtins.print"),
                   mock.patch.object(sys, "argv", ["package.py", "--source", self.dir, "--source-sha", "a" * 40, "--tooling-sha", "b" * 40, "--tag", "v1.0.0", "--state", "candidate",
                                                    "--downloads", self.dir + "/downloads", "--build", self.dir + "/build", "--dist", self.dir + "/dist"]))
        package.main()
        written, = seen
        verify.check_place_names(written["places"], self.target)
        self.assertEqual((written["target"], written["places"]["host checkout"][1], written["places"]["build work"]), (self.target, self.dir, inside["build work"]))
        self.assertTrue(sha256_file(os.path.join(self.dir, "dist", package.asset_name("v1.0.0", self.target))))


if __name__ == "__main__":
    unittest.main()
