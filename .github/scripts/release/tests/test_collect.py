import copy
import io
import json
import os
import tarfile
import tempfile
import unittest

import collect
import controls
import live
import package
import pins
import runtime
import verify
from common import TARGETS, Refused, sha256_bytes, sha256_file

SOURCE, TOOLING = "a" * 40, "b" * 40
RUN = {"repository": "o/r", "run": 7, "attempt": 1, "mode": "build"}
SUITE = ["shisan.executable.%d" % n for n in range(7)] + ["shisan.other.%d" % n for n in range(268)]
TOOLS = {"macos": {"ghc": "The Glorious Glasgow Haskell Compilation System, version 9.10.3", "cabal": "cabal-install version 3.16.1.0", "c": "cc 1", "macos": "15.0", "sdk": "15.0"},
         "linux": {"ghc": "The Glorious Glasgow Haskell Compilation System, version 9.10.3", "cabal": "cabal-install version 3.16.1.0", "c": "cc 1", "alpine": "3.23.8",
                   "alpine-packages": dict({p: "1-r0" for p in pins.ALPINE_PACKAGES}, musl="1.2.5-r24", gcc="15.2.0-r2")}}
LIVE = {"runs": list(live.RUNS), "hosts": {h: live.FIGURE for h in live.HOSTS}}


def checks(target):
    """Everything that belongs to a target, as check.py lists it."""
    place = {"commands": list(runtime.COMMANDS), "trust": list(runtime.TRUST), "suite": SUITE[:7], "stand-in": list(runtime.STAND_IN)}
    places = sorted(verify.RECORDED["all"] | verify.RECORDED[target.split("-")[0]] | {"runner RUNNER_TEMP"})
    return copy.deepcopy({"files": "passed", "places": places, "controls": controls.names(target), "suite": SUITE, "relinked": list(runtime.RELINKED), "live": LIVE,
                          "runtime": {name: place for name, _image in runtime.places(target)}})


def examine(path, target):
    """In the place of the static checks, which need a real archive: what these archives say of themselves."""
    with tarfile.open(path, "r:gz") as t:
        held = {m.name: t.extractfile(m).read() for m in t if m.isreg()}
    return {n: sha256_bytes(d) for n, d in held.items()}, json.loads(held[package.RECORD])["tools"]


EXPECTED = {"tag": "v1.0.0", "state": "candidate", "source_sha": SOURCE, "tooling_sha": TOOLING, "run": RUN}


def make_archive(path, target, program=None, notice=None, more=None, tooling=TOOLING, build=1):
    files = {verify.PROGRAM: (program or b"p") + target.encode(), "licenses/NOTICE.md": notice or b"n", "licenses/sources/" + package.TOOLING: ("the scripts of " + tooling).encode(),
             package.RECORD: json.dumps({"target": target, "build": build, "source_sha": SOURCE, "tooling_sha": tooling, "tools": TOOLS[target.split("-")[0]]}).encode()}
    files.update({"licenses/MORE": more} if more else {})
    with tarfile.open(path, "w:gz", format=tarfile.USTAR_FORMAT) as t:
        for name in ("bin", "licenses", "licenses/sources"):
            info = tarfile.TarInfo(name)
            info.type, info.mode = tarfile.DIRTYPE, 0o755
            t.addfile(info)
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o755 if name == verify.PROGRAM else 0o644
            t.addfile(info, io.BytesIO(data))
    return {n: sha256_bytes(d) for n, d in files.items()}


def make_input(directory, run=RUN, **how):
    """What good jobs of every target leave."""
    for target in TARGETS:
        os.makedirs(os.path.join(directory, target))
        name = package.asset_name("v1.0.0", target)
        path = os.path.join(directory, target, name)
        members = make_archive(path, target, **how)
        receipt = dict(copy.deepcopy(EXPECTED), tooling_sha=how.get("tooling", TOOLING), run=run, product="shisan", target=target, archive=name, sha256=sha256_file(path), members=members,
                       tools=TOOLS[target.split("-")[0]], checks=checks(target))
        with open(path + ".receipt.json", "w") as f:
            json.dump(receipt, f)


class Collect(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.input, self.bundle = os.path.join(d.name, "in"), os.path.join(d.name, "bundle")
        make_input(self.input)

    def collect(self, **other):
        return collect.collect(self.input, self.bundle, os.path.join(self.dir, "evidence"), dict(EXPECTED, **other), examine)

    def file(self, target, end=""):
        return os.path.join(self.input, target, package.asset_name("v1.0.0", target) + end)

    def receipt(self, target, change):
        path = self.file(target, ".receipt.json")
        with open(path) as f:
            held = json.load(f)
        change(held)
        with open(path, "w") as f:
            json.dump(held, f)

    def refused(self, says, **other):
        with self.assertRaises(Refused) as e:
            self.collect(**other)
        self.assertIn(says, str(e.exception))
        self.assertFalse(os.path.exists(self.bundle))

    def test_makes_an_archive_of_each_target_and_the_manifest(self):
        summary = self.collect()
        self.assertEqual(sorted(os.listdir(self.bundle)), sorted(["SHA256SUMS"] + ["shisan-v1.0.0-%s.tar.gz" % t for t in ("macos-arm64", "linux-arm64", "linux-x64")]))
        with open(os.path.join(self.bundle, "SHA256SUMS")) as f:
            lines = f.read().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertEqual(lines[0], "%s  shisan-v1.0.0-linux-arm64.tar.gz" % sha256_file(self.file("linux-arm64")))
        self.assertEqual(summary["manifest_sha256"], sha256_file(os.path.join(self.bundle, "SHA256SUMS")))

    def test_refuses_a_missing_target(self):
        for f in os.listdir(os.path.join(self.input, "linux-arm64")):
            os.remove(os.path.join(self.input, "linux-arm64", f))
        self.refused("linux-arm64 left nothing")
        os.rmdir(os.path.join(self.input, "linux-arm64"))
        self.refused("exactly")

    def test_refuses_more_than_was_asked_for(self):
        os.mkdir(os.path.join(self.input, "windows-x64"))
        self.refused("windows-x64")
        os.rmdir(os.path.join(self.input, "windows-x64"))
        open(os.path.join(self.input, "linux-x64", "more"), "w").close()
        self.refused("linux-x64 left")

    def test_refuses_an_archive_without_a_receipt(self):
        os.remove(self.file("linux-x64", ".receipt.json"))
        self.refused("linux-x64 left")

    def test_refuses_receipts_of_something_else(self):
        changes = {"attempt": lambda r: r["run"].update(attempt=2), "run": lambda r: r["run"].update(run=6), "repository": lambda r: r["run"].update(repository="o/fork"),
                   "mode": lambda r: r["run"].update(mode="build-and-attach"), "source_sha": lambda r: r.update(source_sha="c" * 40), "tooling_sha": lambda r: r.update(tooling_sha="c" * 40),
                   "state": lambda r: r.update(state="tagged"), "tag": lambda r: r.update(tag="v1.0.1"), "target": lambda r: r.update(target="linux-x64"),
                   "product": lambda r: r.update(product="other"), "no run": lambda r: r.pop("run")}
        for name, change in changes.items():
            with self.subTest(name):
                held = open(self.file("linux-arm64", ".receipt.json")).read()
                self.receipt("linux-arm64", change)
                self.refused("about something else")
                with open(self.file("linux-arm64", ".receipt.json"), "w") as f:
                    f.write(held)

    def refuses_each(self, target, says, changes):
        path = self.file(target, ".receipt.json")
        with open(path) as f:
            held = f.read()
        for name, change in changes.items():
            with self.subTest(name):
                self.receipt(target, change)
                self.refused(says)
                with open(path, "w") as f:
                    f.write(held)

    def test_refuses_a_receipt_without_every_check(self):
        c = lambda change: lambda r: change(r["checks"])
        ran = lambda change: lambda r: change(r["checks"]["runtime"])
        self.refuses_each("linux-arm64", "does not show all checks", {
            "none": lambda r: r.pop("checks"), "numbers in the place of names": c(lambda k: k.update(controls=92, suite=275, relinked=True)), "the files not checked": c(lambda k: k.update(files="skipped")),
            "no places": c(lambda k: k.pop("places")), "places that are a number": c(lambda k: k.update(places=22)), "no compiler among the places": c(lambda k: k["places"].remove("compiler gcc")),
            "the places of another system": c(lambda k: k.update(places=checks("macos-arm64")["places"])), "nothing of where it was started": c(lambda k: k.update(places=[p for p in k["places"] if not p.startswith("host ")])),
            "a place of an unknown kind": c(lambda k: k["places"].append("build cellar")),
            "a planted fault less": c(lambda k: k["controls"].pop()), "no planted fault": c(lambda k: k.update(controls=[])),
            "not relinked": c(lambda k: k.update(relinked=[])), "half a suite": c(lambda k: k.update(suite=k["suite"][:130])), "a test twice": c(lambda k: k["suite"].append(k["suite"][0])),
            "more than is known": c(lambda k: k.update(more=[])), "a system less": ran(lambda r: r.pop("debian-10")), "another system": ran(lambda r: r.update({"debian-11": r.pop("debian-10")})),
            "no trust": ran(lambda r: r["debian-10"].pop("trust")), "a trust case less": ran(lambda r: r["debian-10"]["trust"].pop()), "commands in another order": ran(lambda r: r["alpine-3.23"]["commands"].reverse()),
            "no stand-in": ran(lambda r: r["ubuntu-16.04"].update({"stand-in": []})), "a test of the program less": ran(lambda r: r["ubuntu-16.04"]["suite"].pop()), "a system that is a number": ran(lambda r: r.update({"debian-10": 60})),
            "no live checks": c(lambda k: k.pop("live")), "live checks left out": c(lambda k: k.update(live=None)), "a host less": c(lambda k: k["live"]["hosts"].pop("api.koios.rest")),
            "a host that timed out": c(lambda k: k["live"]["hosts"].update({"api.koios.rest": live.TIMED_OUT})), "a live run less": c(lambda k: k["live"]["runs"].pop())})

    def test_refuses_a_receipt_without_every_file(self):
        self.refuses_each("linux-x64", "does not name the files", {"none": lambda r: r.pop("members"), "no program": lambda r: r["members"].pop(verify.PROGRAM), "no record": lambda r: r["members"].pop(package.RECORD),
                                                                  "no checksum": lambda r: r["members"].update({"licenses/NOTICE.md": "x"}), "a number": lambda r: r.update(members=300)})
        self.refuses_each("linux-x64", "are not those of its receipt", {"a file less": lambda r: r["members"].pop("licenses/NOTICE.md"), "another file": lambda r: r["members"].update({"licenses/NOTICE.md": "0" * 64}),
                                                                        "a file more": lambda r: r["members"].update({"bin/more": "0" * 64})})

    def test_refuses_a_receipt_without_its_tools(self):
        t = lambda change: lambda r: change(r["tools"])
        self.refuses_each("linux-x64", "", {"none": lambda r: r.pop("tools"), "empty": lambda r: r.update(tools={}), "no compiler": t(lambda k: k.pop("ghc")), "another compiler": t(lambda k: k.update(ghc="GHC, version 9.10.2")),
                                            "an empty one": t(lambda k: k.update(c="")), "macOS on Linux": lambda r: r.update(tools=TOOLS["macos"]), "no packages": t(lambda k: k.update({"alpine-packages": {}})),
                                            "a C library that was not read": t(lambda k: k["alpine-packages"].update(musl="1.2.6-r0"))})

    def test_refuses_an_archive_that_was_built_or_annotated_otherwise(self):
        for what, says in ((lambda m, t: (m, dict(t, c="cc 2")), "other tools"), (lambda m, t: (dict(m, **{verify.PROGRAM: "0" * 64}), t), "not those of its receipt")):
            with self.subTest(says), self.assertRaises(Refused) as e:
                collect.collect(self.input, self.bundle, os.path.join(self.dir, "evidence"), EXPECTED, lambda path, target: what(*examine(path, target)))
            self.assertIn(says, str(e.exception))

    def test_refuses_targets_that_ran_other_tests(self):
        def other(r):
            r["checks"]["suite"][-1] = "shisan.other.renamed"
        self.receipt("linux-arm64", other)
        self.refused("the test suites of the targets are not the same: shisan.other.")

    def test_refuses_changed_bytes(self):
        with open(self.file("macos-arm64"), "ab") as f:
            f.write(b"x")
        self.refused("not the one that was checked")

    def test_refuses_other_programs_than_the_receipt_names(self):
        self.receipt("macos-arm64", lambda r: r["members"].update({verify.PROGRAM: "0" * 64}))
        self.refused("not those of its receipt")

    def test_refuses_a_receipt_that_is_no_json(self):
        for text in ("", "{", "[]", "null", "NaN"):
            with self.subTest(text):
                with open(self.file("linux-x64", ".receipt.json"), "w") as f:
                    f.write(text)
                with self.assertRaises(Refused):
                    self.collect()

    def test_refuses_to_replace_a_bundle(self):
        self.collect()
        with self.assertRaises(FileExistsError):
            self.collect()


class Manifest(unittest.TestCase):
    GOOD = collect.manifest({package.asset_name("v1.0.0", t): sha256_bytes(t.encode()) for t in TARGETS})

    def test_reads_its_own_form(self):
        self.assertEqual(len(collect.read_manifest(self.GOOD, "v1.0.0")), 3)

    def test_refuses_every_other_form(self):
        first = self.GOOD.splitlines(True)[0]
        for name, text in {"nothing": "", "a line less": self.GOOD.replace(first, ""), "a line twice": self.GOOD + first, "itself": self.GOOD + "%s  SHA256SUMS\n" % ("0" * 64),
                           "one space": self.GOOD.replace("  ", " "), "binary mark": self.GOOD.replace("  ", " *"), "upper case": self.GOOD.upper(), "a path": self.GOOD.replace("  shisan", "  ./shisan"),
                           "other order": "".join(reversed(self.GOOD.splitlines(True))), "no last line end": self.GOOD[:-1], "CRLF": self.GOOD.replace("\n", "\r\n"), "other tag": self.GOOD.replace("v1.0.0", "v1.0.1")}.items():
            with self.subTest(name), self.assertRaises(Refused):
                collect.read_manifest(text, "v1.0.0")


if __name__ == "__main__":
    unittest.main()
