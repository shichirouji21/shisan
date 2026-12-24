import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.parse
from unittest import mock

import build
import common
import lock
import pins
from common import Refused, read_text, sha256_bytes, write_text


class Acquire(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir, self.ledger, self.pauses = d.name, os.path.join(d.name, "ledger"), []

    def lines(self):
        with open(self.ledger) as f:
            return [json.loads(l) for l in f]

    def test_a_command_is_tried_three_times_and_each_time_is_recorded(self):
        with self.assertRaises(Refused):
            common.acquire_by(["/bin/sh", "-c", "exit 4"], self.ledger, sleep=self.pauses.append)
        self.assertEqual([(l["attempt"], l["status"]) for l in self.lines()], [(1, 4), (2, 4), (3, 4)])
        self.assertEqual(len(self.pauses), 2)

    def test_it_stops_at_the_first_success(self):
        common.acquire_by(["/bin/sh", "-c", "test -e %s/x || { touch %s/x; exit 1; }" % (self.dir, self.dir)], self.ledger, sleep=self.pauses.append)
        self.assertEqual([l["status"] for l in self.lines()], [1, 0])

    def test_a_file_with_other_content_than_its_pin_is_refused_and_not_replaced(self):
        path = os.path.join(self.dir, "file")
        with open(path, "wb") as f:
            f.write(b"x")
        common.fetch(["https://invalid.invalid/x"], sha256_bytes(b"x"), path, self.ledger)
        with self.assertRaises(Refused):
            common.fetch(["https://invalid.invalid/x"], sha256_bytes(b"y"), path, self.ledger)
        self.assertFalse(os.path.exists(self.ledger))

    def test_no_other_protocol_than_https(self):
        with self.assertRaises(Refused):
            common.fetch(["http://127.0.0.1:9/x", "file:///etc/hosts"], "0" * 64, os.path.join(self.dir, "y"), self.ledger, sleep=self.pauses.append)
        self.assertEqual({l["sha256"] for l in self.lines()}, {None})
        self.assertEqual(os.listdir(self.dir), ["ledger"])

    def test_the_exit_status_of_a_command_counts_and_not_its_words(self):
        self.assertEqual(common.run(["/bin/sh", "-c", "echo out; echo err >&2"]), "out\n")
        with self.assertRaises(Refused) as e:
            common.run(["/bin/sh", "-c", "echo All tests passed; exit 3"])
        self.assertIn("status 3", str(e.exception))


class Addresses(unittest.TestCase):
    """GMP comes from the first of several addresses that has the pinned bytes. A stand-in takes the place of curl:
    it answers for each address as the test says, and nothing here reaches a network."""

    CURL = """#!/bin/sh
while [ $# -gt 1 ]; do [ "$1" = -o ] && out=$2; shift; done
answer=$(grep -F "$1 " "$ANSWERS" | cut -d' ' -f2)
case $answer in
good) printf good > "$out";;
other) printf other > "$out";;
cut) printf goo > "$out"; exit 18;;
late) printf good > "$out"; exit 28;;
*) exit 28;;
esac
"""

    @classmethod
    def setUpClass(cls):
        held = tempfile.TemporaryDirectory()
        cls.addClassCleanup(held.cleanup)
        cls.bin = held.name
        write_text(os.path.join(cls.bin, "curl"), cls.CURL)
        os.chmod(os.path.join(cls.bin, "curl"), 0o755)

    def fetch(self, *answers, urls=pins.GMP_URLS):
        """What is at the end, and the ledger: [(address, curl's exit status, whether the bytes were the pinned ones)]."""
        self.assertEqual(len(answers), len(urls))
        with tempfile.TemporaryDirectory() as d:
            write_text(d + "/answers", "".join("%s %s\n" % pair for pair in zip(urls, answers)))
            dest, pin, waits = d + "/downloads/file", sha256_bytes(b"good"), []
            with mock.patch.dict(os.environ, {"PATH": self.bin + ":/usr/bin:/bin", "ANSWERS": d + "/answers"}):
                try:
                    common.fetch(urls, pin, dest, d + "/downloads/ledger", sleep=waits.append)
                    end = read_text(dest)
                except Refused as e:
                    end = str(e)
                    self.assertFalse(os.path.exists(dest), "refused, and a file is there")
            self.assertFalse(os.path.exists(dest + ".part"), "part of a file stayed behind")
            return end, [(l["url"], l["curl"], l["sha256"] == pin) for l in map(json.loads, read_text(d + "/downloads/ledger").splitlines())]

    def test_each_address_can_be_the_one_that_helps(self):
        for n, url in enumerate(pins.GMP_URLS):
            with self.subTest(url):
                end, ledger = self.fetch(*["silent"] * n, "good", *["silent"] * (len(pins.GMP_URLS) - n - 1))
                self.assertEqual((end, ledger), ("good", [(u, 28, False) for u in pins.GMP_URLS[:n] for _three in range(3)] + [(url, 0, True)]))

    def test_other_bytes_are_never_taken_and_not_asked_for_again(self):
        first, second = pins.GMP_URLS[:2]
        self.assertEqual(self.fetch("other", "good", "good", "good"), ("good", [(first, 0, False), (second, 0, True)]))
        end, ledger = self.fetch(*["other"] * 4)
        self.assertIn("no address served file with its pinned checksum", end)
        self.assertEqual(ledger, [(u, 0, False) for u in pins.GMP_URLS])

    def test_an_answer_that_was_cut_or_ended_badly_counts_for_nothing(self):
        for how, status in (("cut", 18), ("late", 28)):
            with self.subTest(how):
                end, ledger = self.fetch(how, "silent", "silent", "silent")
                self.assertIn("no address served", end)
                self.assertEqual(ledger[:3], [(pins.GMP_URLS[0], status, False)] * 3)
                self.assertEqual(self.fetch(how, "good", "silent", "silent")[0], "good")

    def test_when_no_address_answers_it_ends_after_three_attempts_each(self):
        end, ledger = self.fetch(*["silent"] * 4)
        self.assertIn("no address served file with its pinned checksum", end)
        self.assertEqual(ledger, [(u, 28, False) for u in pins.GMP_URLS for _three in range(3)])

    def acquire(self, answers):
        """What a parallel fetch of forty files leaves; the stand-in answers for each as told, "good" otherwise."""
        urls = ["https://host.invalid/file-%d" % n for n in range(40)]
        wanted = [("packages/%d" % n, (url,), sha256_bytes(b"good")) for n, url in enumerate(urls)]
        with tempfile.TemporaryDirectory() as d:
            write_text(d + "/answers", "".join("%s %s\n" % (u, answers.get(n, "good")) for n, u in enumerate(urls)))
            with mock.patch.dict(os.environ, {"PATH": self.bin + ":/usr/bin:/bin", "ANSWERS": d + "/answers"}), mock.patch.object(build, "inputs", lambda *_a: wanted), mock.patch.object(build, "fetch", lambda *a: common.fetch(*a, sleep=lambda _s: None)):
                try:
                    build.acquire("linux-x64", d + "/downloads")
                    end = ""
                except Refused as e:
                    end = str(e)
            held = os.listdir(d + "/downloads/packages")
            return end, held, {read_text(os.path.join(d, "downloads/packages", n)) for n in held}, [json.loads(l) for l in read_text(d + "/downloads/acquisitions.jsonl").splitlines()]

    def test_files_that_are_fetched_side_by_side_are_all_there_and_all_recorded(self):
        end, held, contents, ledger = self.acquire({})
        self.assertEqual((end, len(held), contents, len(ledger)), ("", 40, {"good"}, 40))

    def test_one_file_that_is_not_the_pinned_one_ends_the_fetch_and_leaves_nothing_wrong(self):
        for answer in ("other", "silent", "cut"):
            with self.subTest(answer):
                end, held, contents, _ledger = self.acquire({17: answer})
                self.assertIn("no address served 17 with its pinned checksum", end)
                self.assertNotIn("17", held)
                self.assertEqual((contents, [n for n in held if n.endswith(".part")]), ({"good"}, []))

    def test_two_mirrors_of_different_operators_come_before_the_origins(self):
        hosts = [urllib.parse.urlsplit(u).hostname for u in pins.GMP_URLS]
        self.assertEqual(hosts, ["mirrors.kernel.org", "mirrors.ocf.berkeley.edu", "ftp.gnu.org", "gmplib.org"])
        for url in pins.GMP_URLS:
            self.assertRegex(url, r"^https://[a-z.]+/(gnu|download)/gmp/%s$" % re.escape(pins.GMP_SOURCE))

    def test_every_build_uses_them_and_no_other_input_has_a_new_host(self):
        for target in pins.GHC:
            found = {path: urls for path, urls, _sha in build.inputs(target, lock.read_lock())}
            self.assertEqual(found[pins.GMP_SOURCE], pins.GMP_URLS)
            self.assertEqual({urllib.parse.urlsplit(u).hostname for path, urls in found.items() for u in urls if path != pins.GMP_SOURCE}, {"downloads.haskell.org", "hackage.haskell.org"})
            self.assertEqual({len(urls) for path, urls in found.items() if path != pins.GMP_SOURCE}, {1})


class Driver(unittest.TestCase):
    """selftest.py itself, on a directory of tests of its own."""

    def run_on(self, **files):
        with tempfile.TemporaryDirectory() as d:
            shutil.copy(os.path.join(os.path.dirname(os.path.abspath(common.__file__)), "selftest.py"), d)
            os.mkdir(os.path.join(d, "tests"))
            for name, text in files.items():
                with open(os.path.join(d, "tests", name + ".py"), "w", encoding="utf-8") as f:
                    f.write("import unittest\nclass T(unittest.TestCase):\n" + text)
            p = subprocess.run([sys.executable, "-B", os.path.join(d, "selftest.py")], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            return p.returncode, p.stdout.decode()

    def test_only_tests_that_all_ran_and_passed_are_good(self):
        good = "    def test_a(self): pass\n"
        self.assertEqual(self.run_on(test_a=good)[0], 0)
        for bad, says in ((good + good, "there twice, so one of them never runs: T.test_a"), ("    def test_a(self): self.fail()\n", "1 failures"), ("    def test_a(self): self.skipTest('x')\n", "1 skipped"), ("    pass\n", "NOT GOOD"),
                          ("    def test_a(self): __import__('os')._exit(0)\n", "NOT GOOD")):
            with self.subTest(says):
                status, text = self.run_on(test_a=good, test_b=bad)
                self.assertNotEqual(status, 0)
                self.assertIn(says, text)
        self.assertNotEqual(self.run_on()[0], 0)


if __name__ == "__main__":
    unittest.main()
