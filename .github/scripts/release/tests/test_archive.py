import gzip
import io
import os
import tarfile
import tempfile
import unittest

import archive
from common import Refused, sha256_file


def member(name, data=b"x", **more):
    info = tarfile.TarInfo(name)
    info.size, info.mode = len(data), 0o644
    if more.pop("directory", False):
        info.type, info.size, info.mode, data = tarfile.DIRTYPE, 0, 0o755, b""
    for k, v in more.items():
        setattr(info, k, v)
    return info, data


GOOD = [member("bin", directory=True), member("bin/shisan", mode=0o755), member("licenses", directory=True), member("licenses/NOTICE.md")]


class Archive(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = os.path.realpath(d.name)

    def written(self, members, name="a.tar.gz"):
        path = os.path.join(self.dir, name)
        with tarfile.open(path, "w:gz") as t:
            for info, data in members:
                t.addfile(info, io.BytesIO(data) if info.isreg() else None)
        return path

    def unpack(self, path):
        into = os.path.join(self.dir, "out")
        archive.unpack(path, into)
        return into

    def test_unpacks_plain_trees(self):
        into = self.unpack(self.written(GOOD))
        self.assertEqual(os.stat(into + "/bin/shisan").st_mode & 0o777, 0o755)
        self.assertEqual(os.stat(into + "/licenses/NOTICE.md").st_mode & 0o777, 0o644)

    def test_refuses_unsafe_members_and_writes_nothing(self):
        link = lambda name, kind, to: member(name, b"", type=kind, linkname=to)
        bad = {
            "absolute": member("/etc/x"), "parent": member("bin/../../x"), "parent first": member("../x"), "dot": member("./x"),
            "double slash": member("bin//x"), "backslash": member("bin\\x"), "line break": member("bin/a\nb"),
            "symbolic link": link("bin/l", tarfile.SYMTYPE, "shisan"), "hard link": link("bin/l", tarfile.LNKTYPE, "bin/shisan"),
            "fifo": link("bin/f", tarfile.FIFOTYPE, ""), "device": link("bin/d", tarfile.CHRTYPE, ""),
            "setuid": member("bin/s", mode=0o4755), "others may write": member("bin/w", mode=0o666), "owner": member("bin/o", uid=501),
            "owner's name": member("bin/o", uname="someone"), "twice": member("bin/shisan"), "other case": member("BIN/x"),
            "same but for case": member("bin/SHISAN"), "same after normalization": member("licenses/notice.MD"),
            "below a file": member("bin/shisan/x"), "below nothing": member("lib/x"), "added by macOS": member("bin/._shisan"),
        }
        for name, one in bad.items():
            with self.subTest(name):
                with self.assertRaises(Refused):
                    self.unpack(self.written(GOOD + [one]))
                self.assertFalse(os.path.exists(os.path.join(self.dir, "out")))

    def test_composed_and_decomposed_names_are_one(self):
        with self.assertRaises(Refused):
            self.unpack(self.written(GOOD + [member("bin/caf\u00e9"), member("bin/cafe\u0301")]))

    def test_refuses_what_is_no_whole_archive(self):
        good = open(self.written(GOOD), "rb").read()
        for name, data in {"empty file": b"", "no gzip": b"hello", "cut": good[:-20], "one other byte": good[:60] + bytes([good[60] ^ 255]) + good[61:], "no tar": gzip.compress(b"hello" * 200), "no members": gzip.compress(b"\0" * 10240)}.items():
            path = os.path.join(self.dir, "b.tar.gz")
            with open(path, "wb") as f:
                f.write(data)
            with self.subTest(name), self.assertRaises(Refused):
                self.unpack(path)

    def test_refuses_to_unpack_over_something(self):
        path = self.written(GOOD)
        os.mkdir(os.path.join(self.dir, "out"))
        with self.assertRaises(Refused):
            self.unpack(path)

    def test_equal_trees_give_equal_archives_that_pass(self):
        into = self.unpack(self.written(GOOD))
        os.utime(into + "/bin/shisan", (1, 1))
        first, second = os.path.join(self.dir, "1"), os.path.join(self.dir, "2")
        archive.pack(into, first)
        os.utime(into + "/bin/shisan", (2, 2))
        archive.pack(into, second)
        self.assertEqual(sha256_file(first), sha256_file(second))
        archive.unpack(first, os.path.join(self.dir, "again"))

    def test_packs_no_links(self):
        into = self.unpack(self.written(GOOD))
        os.symlink("shisan", into + "/bin/l")
        with self.assertRaises(Refused):
            archive.pack(into, os.path.join(self.dir, "1"))


if __name__ == "__main__":
    unittest.main()
