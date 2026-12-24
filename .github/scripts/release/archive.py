"""Packs a release tree and unpacks an archive after looking at every member of it.

  python3 archive.py pack TREE ARCHIVE
  python3 archive.py unpack ARCHIVE NEW_DIRECTORY

An archive holds regular files and directories, nothing else, with the modes 0755 and 0644, no owner and one
time. Equal trees give equal archives. macOS's tar is not used: it adds files of its own to an archive."""

import gzip
import os
import stat
import sys
import tarfile
import unicodedata
import zlib

from common import Refused, require

MEMBERS = 5000
UNPACKED = 400 * 1024 * 1024
TIME = 1577836800  # 2020-01-01T00:00:00Z


def pack(tree, archive):
    names = []
    for directory, below, files in os.walk(tree):
        below.sort()
        names += [os.path.join(directory, n) for n in sorted(below) + sorted(files)]
    require(names, "%s is empty" % tree)
    with open(archive, "xb") as raw, gzip.GzipFile("", "wb", 9, raw, 0) as z, tarfile.open(fileobj=z, mode="w", format=tarfile.USTAR_FORMAT) as t:
        for path in sorted(names, key=lambda p: os.path.relpath(p, tree)):
            mode = os.lstat(path).st_mode
            require(stat.S_ISREG(mode) or stat.S_ISDIR(mode), "%s is neither a file nor a directory" % path)
            info = tarfile.TarInfo(os.path.relpath(path, tree))
            info.mtime = TIME
            info.mode = 0o755 if stat.S_ISDIR(mode) or mode & 0o100 else 0o644
            if stat.S_ISDIR(mode):
                info.type = tarfile.DIRTYPE
                t.addfile(info)
            else:
                info.size = os.path.getsize(path)
                with open(path, "rb") as f:
                    t.addfile(info, f)


def inspect(members):
    """Refuses a list of members that could write outside its directory, over itself, or anything but plain
    files and directories. Two names that one file system may take for the same are one name here."""
    require(members, "the archive is empty")
    require(len(members) <= MEMBERS, "the archive has %d members" % len(members))
    require(sum(m.size for m in members) <= UNPACKED, "the archive unpacks to more than %d bytes" % UNPACKED)
    seen, directories = set(), set()
    for m in members:
        name = m.name
        parts = name.split("/")
        require(name and not name.startswith("/") and all(p not in ("", ".", "..") for p in parts) and name.isprintable() and "\\" not in name,
                "unsafe member name %r" % name)
        require(not any(p.startswith("._") or p in (".DS_Store", "__MACOSX") for p in parts), "%r is a file that macOS adds" % name)
        require(m.type in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE), "%r is neither a file nor a directory" % name)
        require(m.mode in ((0o755,) if m.isdir() else (0o755, 0o644)), "%r has the mode %o" % (name, m.mode))
        require(m.uid == m.gid == 0 and m.uname in ("", "root") and m.gname in ("", "root"), "%r names an owner" % name)
        key = unicodedata.normalize("NFC", name).casefold()
        require(key not in seen, "%r is there twice" % name)
        seen.add(key)
        above = name.rpartition("/")[0]
        require(not above or above in directories, "%r is not below a directory of the archive" % name)
        if m.isdir():
            directories.add(name)


def read_to_the_end(archive):
    """The whole stream, before anything of it is believed: gzip's own checksum is at its end, and a reader of members
    never gets there. Without this a changed byte would show as whatever it makes of the members."""
    size = 0
    with gzip.open(archive, "rb") as z:
        while True:
            block = z.read(1 << 20)
            if not block:
                return
            size += len(block)
            require(size <= UNPACKED, "the archive unpacks to more than %d bytes" % UNPACKED)


def check_end(archive, end):
    """After the last member there are two empty blocks and nothing else. Another reader might go on and find more."""
    with gzip.open(archive, "rb") as z:
        z.seek(end)
        size = 0
        while True:
            block = z.read(1 << 20)
            if not block:
                break
            require(not block.strip(b"\0"), "the archive has something behind its end")
            size += len(block)
    require(size >= 1024, "the archive does not end as a tar file does")


def unpack(archive, into):
    require(not os.path.lexists(into), "%s exists" % into)
    try:
        read_to_the_end(archive)
        with tarfile.open(archive, "r:gz") as t:
            members = t.getmembers()
            inspect(members)
            check_end(archive, t.offset)
            os.mkdir(into, 0o755)
            for m in members:
                path = os.path.join(into, m.name)
                if m.isdir():
                    os.mkdir(path, 0o755)
                    continue
                with open(path, "xb") as f, t.extractfile(m) as data:
                    while True:
                        block = data.read(1 << 20)
                        if not block:
                            break
                        f.write(block)
                    require(f.tell() == m.size, "%r is cut short" % m.name)
                os.chmod(path, m.mode)
    except (tarfile.TarError, EOFError, OSError, zlib.error) as e:
        raise Refused("%s cannot be unpacked: %s" % (os.path.basename(archive), e))


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] not in ("pack", "unpack"):
        sys.exit(__doc__)
    try:
        {"pack": pack, "unpack": unpack}[sys.argv[1]](sys.argv[2], sys.argv[3])
    except Refused as e:
        sys.exit("archive: %s" % e)
