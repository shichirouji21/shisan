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
        unsafe, kind, mode, owner, twice, below = "unsafe member name", "is neither a file nor a directory", "has the mode", "names an owner", "is there twice", "is not below a directory"
        bad = {
            "absolute": (member("/etc/x"), unsafe), "parent": (member("bin/../../x"), unsafe), "parent first": (member("../x"), unsafe), "dot": (member("./x"), unsafe),
            "double slash": (member("bin//x"), unsafe), "backslash": (member("bin\\x"), unsafe), "line break": (member("bin/a\nb"), unsafe),
            "symbolic link": (link("bin/l", tarfile.SYMTYPE, "shisan"), kind), "hard link": (link("bin/l", tarfile.LNKTYPE, "bin/shisan"), kind),
            "fifo": (link("bin/f", tarfile.FIFOTYPE, ""), kind), "device": (link("bin/d", tarfile.CHRTYPE, ""), kind),
            "setuid": (member("bin/s", mode=0o4755), mode), "others may write": (member("bin/w", mode=0o666), mode), "owner": (member("bin/o", uid=501), owner),
            "owner's name": (member("bin/o", uname="someone"), owner), "twice": (member("bin/shisan"), twice), "other case": (member("BIN/x"), below),
            "same but for case": (member("bin/SHISAN"), twice), "same after normalization": (member("licenses/notice.MD"), twice),
            "below a file": (member("bin/shisan/x"), below), "below nothing": (member("lib/x"), below), "added by macOS": (member("bin/._shisan"), "a file that macOS adds"),
        }
        for name, (one, reason) in bad.items():
            with self.subTest(name):
                with self.assertRaises(Refused) as e:
                    self.unpack(self.written(GOOD + [one]))
                self.assertIn(reason, str(e.exception))
                self.assertFalse(os.path.exists(os.path.join(self.dir, "out")))

    def test_a_changed_byte_is_a_broken_archive_and_not_what_it_makes_of_the_members(self):
        """Stored and not compressed, so that one byte in the stream is one byte of a member's header or data. The archive
        is large, so that a reader of members goes wrong long before it meets the checksum at the end."""
        plain = gzip.decompress(open(self.written(GOOD + [member("licenses/large", b"large" * 800000)]), "rb").read())
        stored = gzip.compress(plain, 0)
        at = stored.index(plain[:100])
        # In the header of bin/shisan: its name, its type, its size and its checksum; and its data.
        for place in (512, 512 + 156, 512 + 134, 512 + 150, 1024):
            data = bytearray(stored)
            data[at + place] ^= 1
            path = os.path.join(self.dir, "c.tar.gz")
            with open(path, "wb") as f:
                f.write(data)
            with self.subTest(place), self.assertRaises(Refused) as e:
                self.unpack(path)
            self.assertIn("cannot be unpacked: CRC check failed", str(e.exception))

    def test_nothing_may_stand_behind_the_end(self):
        first, second = (gzip.decompress(open(self.written(m, n), "rb").read()) for m, n in ((GOOD, "1"), ([member("hidden")], "2")))
        for name, data, reason in (("another archive in the stream", gzip.compress(first + second), "something behind its end"), ("another gzip member", gzip.compress(first) + gzip.compress(second), "something behind its end"),
                                   ("one byte", gzip.compress(first + b"\0" * 512 + b"x"), "something behind its end"), ("no end mark", gzip.compress(first[:4 * 512 + 2 * 512]), "does not end as a tar file does")):
            path = os.path.join(self.dir, "b.tar.gz")
            with open(path, "wb") as f:
                f.write(data)
            with self.subTest(name), self.assertRaises(Refused) as e:
                self.unpack(path)
            self.assertIn(reason, str(e.exception))
            self.assertFalse(os.path.exists(os.path.join(self.dir, "out")))

    def test_composed_and_decomposed_names_are_one(self):
        with self.assertRaises(Refused) as e:
            self.unpack(self.written(GOOD + [member("bin/caf\u00e9"), member("bin/cafe\u0301")]))
        self.assertIn("is there twice", str(e.exception))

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
