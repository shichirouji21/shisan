import copy
import os
import shutil
import tempfile
import unittest

import collect
import compare
import package
import test_collect
import verify
from common import TARGETS, Refused


class Compare(unittest.TestCase):
    """The bundle of one run against the records of tested runs, with small archives in the form of real ones."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir, self.records = d.name, {}
        # The candidate, and the run that builds the same again and attaches it.
        _bundle, self.collection = self.run_of("candidate")
        self.bundle, _record = self.run_of("first", build=2)
        self.said = []

    def run_of(self, name, tooling=test_collect.TOOLING, **how):
        base = os.path.join(self.dir, name)
        self.number = getattr(self, "number", 100) + 1
        run = dict(test_collect.RUN, run=self.number)
        test_collect.make_input(base + "/in", run=run, tooling=tooling, **how)
        self.records[base + "/bundle"] = record = collect.collect(base + "/in", base + "/bundle", base + "/evidence", dict(test_collect.EXPECTED, tooling_sha=tooling, run=run), test_collect.examine)
        return base + "/bundle", record

    def compare(self, bundle, *collections, tag="v1.0.0", attached=None):
        """`attached` is the record of the run that built the bundle, unless a test gives another one."""
        compare.compare(bundle, tag, attached or self.records[bundle], list(collections), self.said.append)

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

    def test_no_run_vouches_for_itself(self):
        own = self.records[self.bundle]
        self.refused("the run %d built these archives" % own["run"]["run"], self.bundle, own)
        self.refused("the run %d built these archives" % own["run"]["run"], self.bundle, self.collection, own)
        # Another attempt of that run neither, even with a program that nobody else tested.
        bundle, record = self.run_of("second", program=b"another build")
        first = copy.deepcopy(record)
        for held in (first, *first["receipts"].values()):
            held["run"] = dict(held["run"], attempt=2)
        self.refused("the run %d built these archives" % record["run"]["run"], bundle, first)
        # The same number in another repository is another run.
        elsewhere = copy.deepcopy(self.collection)
        for held in (elsewhere, *elsewhere["receipts"].values()):
            held["run"] = dict(held["run"], repository="somebody/else", run=own["run"]["run"])
        self.compare(self.bundle, elsewhere)

    def test_two_runs_that_gave_the_same_bytes_are_two_runs(self):
        bundle, record = self.run_of("again", build=2)
        self.assertEqual(record["manifest_sha256"], self.records[self.bundle]["manifest_sha256"])
        self.compare(self.bundle, record)

    def test_refuses_a_record_that_is_not_of_this_bundle(self):
        self.refused("is not the record of the run that built this bundle", self.bundle, self.collection, attached=self.collection)
        for bad in ({}, dict(self.records[self.bundle], run=None), dict(self.records[self.bundle], run={"run": 1}), dict(self.records[self.bundle], manifest_sha256=None)):
            with self.subTest(sorted(bad)), self.assertRaises(Refused):
                self.compare(self.bundle, self.collection, attached=bad or {"x": 1})

    def test_refuses_a_program_that_nobody_tested_until_a_run_has_tested_it(self):
        bundle, _own = self.run_of("second", program=b"another build", build=2)
        _bundle, collection = self.run_of("tested", program=b"another build")
        self.refused("%s is a program that was not tested" % verify.PROGRAM, bundle, self.collection)
        self.compare(bundle, self.collection, collection)

    def test_refuses_another_file_even_if_one_run_had_it(self):
        bundle, _own = self.run_of("second", notice=b"another notice", build=2)
        _bundle, collection = self.run_of("tested", notice=b"another notice")
        self.refused("licenses/NOTICE.md is ", bundle, self.collection)
        self.refused("licenses/NOTICE.md is ", bundle, self.collection, collection)

    def test_after_a_correction_of_the_scripts_only_a_record_with_the_new_ones_counts(self):
        """One tag, first with the scripts that had a defect, then with the corrected ones. An archive holds its scripts, so
        the record from before does not fit any more, and docs/releasing.md has a new one made."""
        corrected = "e" * 40
        _bundle, new = self.run_of("tested again", tooling=corrected, build=2)
        attached, _record = self.run_of("attached", tooling=corrected, build=3)
        for records in ((self.collection,), (self.collection, new)):
            with self.assertRaises(Refused) as e:
                self.compare(attached, *records)
            reasons = str(e.exception).splitlines()[1:]
            self.assertEqual([r.split(" is ")[0] for r in reasons], ["%s: licenses/sources/%s" % (t, package.TOOLING) for t in TARGETS])
        self.compare(attached, new)
        self.refused("is a program that was not tested", self.run_of("another", tooling=corrected, program=b"another build")[0], new)

    def test_refuses_a_file_more_or_less(self):
        bundle, _own = self.run_of("second", more=b"x", build=2)
        _bundle, collection = self.run_of("tested", more=b"x")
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
