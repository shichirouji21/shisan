import copy
import json
import os
import shutil
import tempfile
import unittest

import collect
import compare
import package
import test_collect
import verify
from common import TARGETS, Refused, sha256_file


class Compare(unittest.TestCase):
    """The bundle of one run against the records of tested runs, with small archives in the form of real ones."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.bundle, self.collection = self.run_of("first")
        self.said = []

    def run_of(self, name, program=None, notice=None, more=None):
        base = os.path.join(self.dir, name)
        test_collect.make_input(base + "/in", program=program, notice=notice, more=more)
        return base + "/bundle", collect.collect(base + "/in", base + "/bundle", base + "/evidence", test_collect.EXPECTED, test_collect.examine)

    def compare(self, bundle, *collections, tag="v1.0.0"):
        compare.compare(bundle, tag, list(collections), self.said.append)

    def refused(self, says, *arguments, **more):
        with self.assertRaises(Refused) as e:
            self.compare(*arguments, **more)
        self.assertIn(says, str(e.exception))

    def test_accepts_the_tested_files_and_another_record_of_the_build(self):
        self.compare(self.bundle, self.collection)
        self.assertEqual([l.split()[0] for l in self.said], list(TARGETS))
        other = copy.deepcopy(self.collection)
        for t in TARGETS:
            other["receipts"][t]["members"][package.RECORD] = "0" * 64
        self.compare(self.bundle, other)

    def test_refuses_a_program_that_nobody_tested_until_a_run_has_tested_it(self):
        bundle, collection = self.run_of("second", program=b"another build")
        self.refused("%s is a program that was not tested" % verify.PROGRAM, bundle, self.collection)
        self.compare(bundle, self.collection, collection)

    def test_refuses_another_file_even_if_one_run_had_it(self):
        bundle, collection = self.run_of("second", notice=b"another notice")
        self.refused("licenses/NOTICE.md is ", bundle, self.collection)
        self.refused("licenses/NOTICE.md is ", bundle, self.collection, collection)

    def test_refuses_a_file_more_or_less(self):
        bundle, collection = self.run_of("second", more=b"x")
        self.refused("licenses/MORE is ", bundle, self.collection)
        self.refused("licenses/MORE is missing", self.bundle, collection)

    def test_refuses_runs_of_something_else(self):
        for key, value in (("tag", "v1.0.1"), ("source_sha", "c" * 40)):
            with self.subTest(key):
                self.refused("a tested run is of", self.bundle, dict(self.collection, **{key: value}))
        self.refused("no tested run", self.bundle)
        self.refused("is no receipt", self.bundle, {k: v for k, v in self.collection.items() if k != "receipts"})
        incomplete = copy.deepcopy(self.collection)
        incomplete["receipts"]["linux-x64"]["checks"]["live"] = None
        self.refused("does not show all checks", self.bundle, incomplete)

    def test_refuses_a_bundle_that_is_not_what_its_manifest_says(self):
        name = package.asset_name("v1.0.0", "linux-x64")
        shutil.copy(os.path.join(self.bundle, package.asset_name("v1.0.0", "linux-arm64")), os.path.join(self.bundle, name))
        self.refused("%s is not what SHA256SUMS says" % name, self.bundle, self.collection)


if __name__ == "__main__":
    unittest.main()
