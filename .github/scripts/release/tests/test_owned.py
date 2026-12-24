import functools
import os
import tempfile
import unittest
from unittest import mock

import common
import package
import runtime
from common import Refused, write_text
from fake_docker import FakeDocker

THEIRS, THEIR_IMAGE = "a" * 64, "sha256:" + "b" * 64


class Case(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = os.path.realpath(d.name)
        for patch in (mock.patch.dict(os.environ, {"PATH": self.dir + ":/usr/bin:/bin"}), mock.patch.object(package, "acquire_by", functools.partial(common.acquire_by, sleep=lambda _s: None))):
            patch.start()
            self.addCleanup(patch.stop)

    def docker(self, **how):
        return FakeDocker(self.dir, containers=[THEIRS], images=[THEIR_IMAGE], **how)

    def nothing_of_ours_is_left(self, docker):
        self.assertEqual((docker.containers, docker.images), ([THEIRS], [THEIR_IMAGE]))
        removed = [l[-1] for l in docker.log if l[0] in ("rm", "rmi")]
        self.assertFalse({THEIRS, THEIR_IMAGE} & set(removed))
        self.assertTrue(all(len(r.replace("sha256:", "")) == 64 for r in removed), "something was removed by a name")


class Build(Case):
    def build(self):
        package.compile_offline("linux-x64", self.dir, self.dir + "/source", self.dir + "/out", self.dir + "/gmp", 2)

    def test_makes_and_removes_its_own(self):
        docker = self.docker()
        self.build()
        self.nothing_of_ours_is_left(docker)
        self.assertEqual([l[0] for l in docker.log], ["pull", "create", "start", "exec", "commit", "create", "start", "rm", "rmi", "rm"])
        self.assertFalse([l for l in docker.log if "--name" in l])
        self.assertIn("none", next(l for l in docker.log if l[0] == "create" and "--network" in l))

    def test_whatever_fails_is_reported_and_its_own_things_are_removed(self):
        for fault, calls in ((["pull"], 3), (["create"], 1), (["exec"], 3), (["commit"], 1), (["create", "--network"], 1), (["start", "--attach"], 1)):
            with self.subTest(fault):
                docker = self.docker(faults=[fault])
                with self.assertRaises(Refused) as e:
                    self.build()
                self.assertIn("made to fail", str(e.exception))
                self.assertEqual(sum(1 for l in docker.log if l[:len(fault)] == fault), calls)
                self.nothing_of_ours_is_left(docker)

    def test_something_left_behind_is_a_failure(self):
        docker = self.docker(faults=[["rmi"]])
        with self.assertRaises(Refused) as e:
            self.build()
        self.assertIn("left something behind: image sha256:", str(e.exception))
        self.assertEqual(docker.containers, [THEIRS])

    def test_it_does_not_hide_the_first_failure(self):
        self.docker(faults=[["start", "--attach"], ["rm"]])
        with self.assertRaises(Refused) as e:
            self.build()
        self.assertIn("docker start --attach", str(e.exception))


class Directory(Case):
    def test_only_the_directory_with_this_builds_mark_is_removed(self):
        ours, theirs, unmarked, link = (os.path.join(self.dir, n) for n in ("ours", "theirs", "unmarked", "link"))
        write_text(ours + "/owner", "token")
        write_text(theirs + "/owner", "other")
        os.mkdir(unmarked)
        os.symlink(ours, link)
        for path in (theirs, unmarked, link, self.dir + "/none"):
            with self.subTest(path), self.assertRaises(Refused):
                package.remove_owned(path, "token")
        self.assertTrue(os.path.isdir(theirs) and os.path.isdir(unmarked) and os.path.isdir(ours))
        package.remove_owned(ours, "token")
        self.assertFalse(os.path.exists(ours))


class Place(Case):
    def place(self, readable=None):
        return runtime.Place("x", "image", self.dir, readable)

    def test_a_container_of_its_own(self):
        docker = self.docker()
        with self.place("/checkout"):
            pass
        self.nothing_of_ours_is_left(docker)
        mounts = [a.split(":") for l in docker.log if l[0] == "create" for i, a in enumerate(l) if l[i - 1] == "-v"]
        self.assertEqual(len({m[1] for m in mounts}), len(mounts), "one place is mounted twice")
        self.assertIn([self.dir, self.dir], mounts)

    def test_entering_that_fails_leaves_nothing(self):
        for how in (dict(faults=[["start"]]), dict(faults=[["exec"]]), dict(network="eth0\nlo"), dict(network="")):
            with self.subTest(how):
                docker = self.docker(**how)
                with self.assertRaises(Refused):
                    with self.place():
                        self.fail("nothing may run here")
                self.nothing_of_ours_is_left(docker)

    def test_a_container_that_stays_is_a_failure(self):
        self.docker(faults=[["rm"]])
        with self.assertRaises(Refused):
            with self.place():
                pass

    def test_it_does_not_hide_the_first_failure(self):
        self.docker(faults=[["rm"]])
        with self.assertRaises(ZeroDivisionError):
            with self.place():
                1 // 0


if __name__ == "__main__":
    unittest.main()
