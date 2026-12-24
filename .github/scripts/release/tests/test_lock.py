import copy
import json
import os
import unittest

import lock
from common import Refused, read_text

FLAKE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../../../flake.lock")

A, B, C, D = ("%064x" % n for n in (10, 11, 12, 13))
LOCK = "# comment\nalpha\t1.0\t%s\t0\t%s\tprogram\nbeta-two\t2.1.3\t%s\t4\t%s\tbuild\n" % (A, B, C, D)


def unit(name, version, source, metadata, **more):
    return dict({"type": "configured", "id": "%s-%s" % (name, version), "pkg-name": name, "pkg-version": version, "pkg-src-sha256": source,
                 "pkg-cabal-sha256": metadata, "pkg-src": {"type": "repo-tar", "repo": {"type": "local-repo-no-index", "path": "/p"}}}, **more)


PLAN = {"install-plan": [
    {"type": "pre-existing", "id": "base", "pkg-name": "base", "pkg-version": "4.20.2.0", "depends": []},
    unit("alpha", "1.0", A, B, depends=["base"]), unit("beta-two", "2.1.3", C, D, depends=["base"]),
    {"type": "configured", "id": "lib", "pkg-name": "shisan", "pkg-version": "1.0.0", "component-name": "lib", "depends": ["alpha-1.0"]},
    {"type": "configured", "id": "exe", "pkg-name": "shisan", "pkg-version": "1.0.0", "component-name": "exe:shisan", "depends": ["lib", "base"]}]}


class Lock(unittest.TestCase):
    def test_reads_packages(self):
        self.assertEqual([(p.name, p.version, p.revision) for p in lock.parse_lock(LOCK)], [("alpha", "1.0", 0), ("beta-two", "2.1.3", 4)])

    def test_the_tracked_lock_is_readable(self):
        self.assertIn("tls", [p.name for p in lock.read_lock()])

    def test_refuses_lines_that_are_no_package(self):
        good = LOCK.splitlines()[1]
        for bad in ("", "alpha", good + "\tmore", good.replace(A, A[:-1]), good.replace(A, A.upper()), good.replace("\t0\t", "\t-1\t"),
                    good.replace("\t0\t", "\t01\t"), good.replace("alpha", "../alpha"), good.replace("alpha", "al pha"), good.replace("1.0", "1.0 || >0"), good.replace("program", "both"), good.replace("\tprogram", ""), good + "\n" + good):
            with self.subTest(bad), self.assertRaises(Refused):
                lock.parse_lock(bad + "\n" if bad else "")

    def test_project_names_every_package_exactly(self):
        text = lock.project_file(lock.parse_lock(LOCK), "macos-arm64", "/g", "/m", 3)
        self.assertIn("  any.alpha ==1.0,\n  any.beta-two ==2.1.3\n", text)
        self.assertIn("active-repositories: locked\n", text)
        self.assertIn("jobs: 3\n", text)


class Nixpkgs(unittest.TestCase):
    """The lock against the tracked record of what the pinned nixpkgs has."""

    def setUp(self):
        self.there = json.loads(read_text(lock.NIXPKGS))

    def test_every_difference_has_a_reason_and_every_reason_a_difference(self):
        lock.check_differences(lock.differences(lock.read_lock(), self.there), lock.DIFFERENCES)

    @unittest.skipUnless(os.path.exists(FLAKE), "the scripts are here without the flake")
    def test_the_record_is_of_the_nixpkgs_that_the_flake_pins(self):
        self.assertEqual(self.there["rev"], json.loads(read_text(FLAKE))["nodes"]["nixpkgs"]["locked"]["rev"], "write nixpkgs.json again, see README.md")

    def test_a_drift_is_seen_in_every_part(self):
        self.assertIn("happy", self.there["packages"])
        def change(name, **more): self.there["packages"][name].update(more)
        for name, act in {"a library": lambda: change("tls", version="2.1.9"), "a generator": lambda: change("happy", version="2.2"), "a source": lambda: change("aeson", source="0" * 64), "a revision": lambda: change("tls", revision=9),
                          "the C sources of zlib": lambda: self.there.update(zlib="1.4"), "GMP": lambda: self.there.update(gmp="6.4.0"), "GHC": lambda: self.there.update(ghc="9.10.4"), "a package that is gone": lambda: self.there["packages"].pop("tls")}.items():
            with self.subTest(name):
                self.setUp()
                act()
                with self.assertRaises(Refused):
                    lock.check_differences(lock.differences(lock.read_lock(), self.there), lock.DIFFERENCES)

    def test_a_reason_without_a_difference_is_refused(self):
        with self.assertRaises(Refused):
            lock.check_differences({}, {"tls": "x"})


class Plan(unittest.TestCase):
    def check(self, change=lambda units: None):
        plan = copy.deepcopy(PLAN)
        change(plan["install-plan"])
        return lock.check_plan(plan, lock.parse_lock(LOCK))

    def test_accepts_the_lock(self):
        self.check()

    def test_refuses_every_difference(self):
        changes = {
            "other version": lambda u: u[1].update({"pkg-version": "1.1"}),
            "other source": lambda u: u[1].update({"pkg-src-sha256": C}),
            "other metadata": lambda u: u[2].update({"pkg-cabal-sha256": A}),
            "no source checksum": lambda u: u[1].pop("pkg-src-sha256"),
            "a package less": lambda u: u.pop(2),
            "a package more": lambda u: u.append(unit("gamma", "1", A, B)),
            "from an index": lambda u: u[1]["pkg-src"].update({"repo": {"type": "secure-repo", "uri": "https://hackage.haskell.org/"}}),
            "from a directory of its own": lambda u: u[1].update({"pkg-src": {"type": "local", "path": "/x"}}),
            "two forms": lambda u: u.append(unit("alpha", "1.1", A, B)),
        }
        for name, change in changes.items():
            with self.subTest(name), self.assertRaises(Refused):
                self.check(change)

    def test_refuses_what_is_no_plan(self):
        for bad in (None, [], {}, {"install-plan": None}, {"install-plan": []}):
            with self.subTest(bad), self.assertRaises(Refused):
                lock.check_plan(bad, lock.parse_lock(LOCK))

    def test_the_program_depends_on_what_is_tracked_only(self):
        packages = lock.parse_lock(LOCK)
        lock.check_program(PLAN, packages, ("base-4.20.2.0",))
        more = copy.deepcopy(PLAN)
        more["install-plan"][3]["depends"].append("beta-two-2.1.3")
        for plan, libraries in ((more, ("base-4.20.2.0",)), (PLAN, ()), (PLAN, ("base-4.20.2.0", "text-2.1.3")), (PLAN, ("base-4.20.1.0",))):
            with self.subTest(libraries), self.assertRaises(Refused):
                lock.check_program(plan, packages, libraries)

    def test_program_packages_follow_the_library(self):
        self.assertEqual(lock.program_packages(PLAN), ([("alpha", "1.0")], [("base", "4.20.2.0")]))


if __name__ == "__main__":
    unittest.main()
