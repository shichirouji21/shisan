"""Faults planted in copies of a real, good archive tree. Each must be refused, and for its own reason: a check
that is not seen to refuse shows nothing when it is silent."""

import concurrent.futures
import io
import json
import os
import re
import shutil
import struct
import tarfile
import tempfile

import archive
import inventory
import lock
import package
import pins
import verify
from common import Refused, read_text, require, sha256_file, write_text


def patch(path, change):
    with open(path, "rb") as f:
        data = bytearray(f.read())
    change(data)
    with open(path, "wb") as f:
        f.write(data)


def other_cpu(data):
    if data[:4] == b"\x7fELF":
        data[18:20] = struct.pack("<H", {183: 62, 62: 183}[struct.unpack_from("<H", data, 18)[0]])
    else:
        data[4:8] = struct.pack("<I", {0x0100000C: 0x01000007, 0x01000007: 0x0100000C}[struct.unpack_from("<I", data, 4)[0]])


def with_loader(data):
    start, = struct.unpack_from("<Q", data, 32)
    size, number = struct.unpack_from("<2H", data, 54)
    spare = [i for i in range(number) if struct.unpack_from("<I", data, start + i * size)[0] != 1][0]
    data[start + spare * size:start + spare * size + 4] = struct.pack("<I", 3)


def load_commands(data):
    at, number = 32, struct.unpack_from("<I", data, 16)[0]
    for _ in range(number):
        command, size = struct.unpack_from("<2I", data, at)
        yield command, at, size
        at += size


def other_library(data):
    at, size = next((a, s) for c, a, s in load_commands(data) if c == 0xC)
    name = at + struct.unpack_from("<I", data, at + 8)[0]
    data[name:at + size] = b"/opt/x.dylib".ljust(at + size - name, b"\0")


def newer_macos(data):
    at = next(a for c, a, _s in load_commands(data) if c == 0x32)
    data[at + 12:at + 16] = struct.pack("<I", 26 << 16)


def deferred_symbol(data):
    """One symbol that a system library provides becomes one that is looked for in use, as a library left out of the link does."""
    at = next(a for c, a, _s in load_commands(data) if c == 0x2)
    symbols, number = struct.unpack_from("<2I", data, at + 8)
    entry = next(symbols + 16 * i for i in range(number) if data[symbols + 16 * i + 4] & 0xEE == 0)
    data[entry + 7] = 0xFE


def append(text):
    return lambda data: data.extend(text)


def planted(target):
    """(name, change of a tree, what the refusal says)"""
    program = verify.PROGRAM
    at = lambda place, change: lambda tree: patch(os.path.join(tree, place), change)
    remove = lambda place: lambda tree: os.remove(os.path.join(tree, place))
    lic, sources = "licenses/", "licenses/sources/"

    def row(change):
        def apply(tree):
            path = os.path.join(tree, lic + "COMPONENTS.tsv")
            write_text(path, "\n".join(change(read_text(path).splitlines())) + "\n")
        return apply

    def info(key, value, **tools):
        def apply(tree):
            path = os.path.join(tree, package.RECORD)
            held = json.loads(read_text(path))
            held[key] = dict(held[key], **tools) if tools else value
            write_text(path, json.dumps(held))
        return apply

    def unsigned_change(tree):
        patch(os.path.join(tree, program), append(b"\0"))
        info("program_sha256", sha256_file(os.path.join(tree, program)))(tree)

    def link(tree):
        os.rename(os.path.join(tree, program), os.path.join(tree, "bin/real"))
        os.symlink("real", os.path.join(tree, program))

    def swap(one, other):
        return lambda tree: shutil.copy(os.path.join(tree, sources + one), os.path.join(tree, sources + other))

    tls = sources + "packages/tls-2.1.8.tar.gz"
    altered = "not what the verified sources give: " + lic
    faults = [
        ("no program", remove(program), "missing from the archive: " + program),
        ("a link in place of the program", link, program + " is neither a file nor a directory"),
        ("a file nobody expects", lambda t: write_text(os.path.join(t, "bin/helper"), "x"), "not expected in the archive: bin/helper"),
        ("a program that cannot be started", lambda t: os.chmod(os.path.join(t, program), 0o644), "wrong permissions: " + program),
        ("a program for the other CPU", at(program, other_cpu), program + " is for "),
        ("a cut program", at(program, lambda d: d.__delitem__(slice(40, None))), "is cut short or broken"),
        ("a script in place of the program", lambda t: write_text(os.path.join(t, program), "#!/bin/sh\n"), "is no executable for"),
        ("a path of a package manager", at(program, append(b"-I/nix/store/abc")), program + " names a place of a build machine: /nix"),
        ("a path of a home directory", at(program, append(b"-L/Users/someone")), program + " names a place of a build machine: /Users"),
        ("a temporary directory of a compiler on macOS", at(program, append(b"\0/var/folders/ab/c0d/T/ghc123_0/ghc_1.o\0")), program + " names a place of a build machine: /var/folders"),
        ("a temporary directory of a compiler on Linux", at(program, append(b"\0/tmp/ccAbCdEf.o\0/tmp/ghc123_0/ghc_1.s\0")), program + " names a place of a build machine: /tmp/"),
        ("a path that is on no list", at(program, append(b"\0/srv/ci/agent7/x.o\0")), program + " has a path that nobody has read: /srv/ci/agent7/x.o"),
        ("a path of a machine in the record of the build", info("macos_minimum", "x:/mnt/disk/build"), package.RECORD + " names a place of a build machine: /mnt"),
        ("a path of the build in a text", at(lic + "NOTICE.md", append(b"/private/tmp/x")), altered + "NOTICE.md"),
        ("a directory that nobody expects", lambda t: os.makedirs(os.path.join(t, "lib/x86_64-linux-gnu")), "not expected in the archive: lib/, lib/x86_64-linux-gnu/"),
        ("a hidden directory", lambda t: os.mkdir(os.path.join(t, "bin/.cache")), "not expected in the archive: bin/.cache/"),
        ("no licence text of a package", lambda t: shutil.rmtree(os.path.join(t, lic + "haskell/tls-2.1.8")), "missing from the archive: licenses/haskell/tls-2.1.8/LICENSE"),
        ("no licence text of one of GHC's libraries", remove(lic + "ghc/text-2.1.3/LICENSE"), "missing from the archive: licenses/ghc/text-2.1.3/LICENSE"),
        ("the compiler's licence in the place of a library's", lambda t: shutil.copy(os.path.join(t, lic + "ghc/rts-1.0.2/LICENSE"), os.path.join(t, lic + "ghc/text-2.1.3/LICENSE")), altered + "ghc/text-2.1.3/LICENSE"),
        ("an empty licence text", at(lic + "works/xxHash/LICENSE", lambda d: d.clear()), altered + "works/xxHash/LICENSE"),
        ("another licence text", at(lic + "works/xxHash/LICENSE", append(b"x")), altered + "works/xxHash/LICENSE"),
        ("one licence text of GMP less", remove(lic + "gmp/COPYING.LESSERv3"), "missing from the archive: licenses/gmp/COPYING.LESSERv3"),
        ("one generator's licence less", remove(lic + "haskell/toml-parser-templates/LICENSE-alex"), "missing from the archive: licenses/haskell/toml-parser-templates/LICENSE-alex"),
        ("no notices from a source", remove(lic + "haskell/crypton-1.0.6/NOTICES-IN-SOURCE.txt"), "missing from the archive: licenses/haskell/crypton-1.0.6/NOTICES-IN-SOURCE.txt"),
        ("an empty notice", at(lic + "NOTICE.md", lambda d: d.clear()), altered + "NOTICE.md"),
        ("a text that nobody expects", lambda t: write_text(os.path.join(t, lic + "works/xxHash/MORE"), "x"), "not expected in the archive: licenses/works/xxHash/MORE"),
        ("a component not listed", row(lambda l: [x for x in l if not x.startswith("gmp\t")]), altered + "COMPONENTS.tsv"),
        ("a component listed that is not there", row(lambda l: l + ["openssl\t3.0\tApache-2.0\tinvented\tlicenses/works/openssl"]), altered + "COMPONENTS.tsv"),
        ("another licence listed", row(lambda l: [re.sub(r"LGPL-3\.0\S*", "MIT", x) for x in l]), altered + "COMPONENTS.tsv"),
        ("another version listed", row(lambda l: [x.replace("tls\t2.1.8", "tls\t2.1.7") for x in l]), altered + "COMPONENTS.tsv"),
        ("no source of GMP", remove(sources + pins.GMP_SOURCE), "missing from the archive: " + sources + pins.GMP_SOURCE),
        ("another source of GMP", at(sources + pins.GMP_SOURCE, append(b"x")), "the source of GMP is not the pinned one"),
        ("no source of the suffix list", remove(sources + inventory.SUFFIX_LIST), "missing from the archive: " + sources + inventory.SUFFIX_LIST),
        ("another suffix list", at(sources + inventory.SUFFIX_LIST, append(b"x")), "the Public Suffix List is not the one"),
        ("no relinking instructions", remove(lic + "RELINKING.md"), "missing from the archive: licenses/RELINKING.md"),
        ("no source of a package", remove(tls), "missing from the archive: " + tls),
        ("another source of a package", at(tls, append(b"x")), "the source tls-2.1.8.tar.gz is not the locked one"),
        ("another source of Shisan", swap(package.TOOLING, package.SOURCE), "the source of Shisan is not that of"),
        ("release scripts of something else", swap(package.SOURCE, package.TOOLING), "the release scripts are not those of"),
        ("another version", info("version", "1.0.1"), "BUILD-INFO.json is about another build: version is '1.0.1'"),
        ("another commit", info("source_sha", "0" * 40), "BUILD-INFO.json is about another build: source_sha is"),
        ("nothing about what built it", info("tools", {}), "the record of the tools is not whole"),
        ("another compiler", info("tools", None, ghc="GHC, version 9.10.2"), "another GHC: GHC, version 9.10.2"),
        ("a program changed after the build", at(program, append(b"\0")), program + " is not the file that was built"),
    ]
    if target.startswith("linux-"):
        faults.append(("a program that needs a loader", at(program, with_loader), program + " needs a loader or shared libraries"))
    else:
        faults += [("a library that is not of macOS", at(program, other_library), program + " needs a library that is not among those of macOS: /opt/x.dylib"),
                   ("a program for a newer macOS", at(program, newer_macos), program + " is built for macOS 26.0"),
                   ("code left out of the link", at(program, deferred_symbol), program + " lacks code that it needs"),
                   ("a change after signing", unsigned_change, "the signature of %s does not fit it" % program)]
    return faults


# ------------------------------------------------------------------ faults in the archive, the inventory and its inputs

def rewritten(good, path, change=None, extra=None):
    """The real archive once more, with a member changed or added."""
    with tarfile.open(good, "r:gz") as given, tarfile.open(path, "w:gz", compresslevel=1, format=tarfile.USTAR_FORMAT) as made:
        for m in given:
            made.addfile(change(m) if change else m, given.extractfile(m) if m.isreg() else None)
        if extra:
            made.addfile(*extra)


def member(name, kind=tarfile.REGTYPE, to=""):
    m = tarfile.TarInfo(name)
    m.type, m.linkname, m.mode = kind, to, 0o644
    return m, io.BytesIO(b"")


# (name, how the archive at `good` becomes the file `path`, what the refusal says)
ARCHIVES = (
    ("a member that leaves the directory", lambda good, path: rewritten(good, path, extra=member("bin/../../outside")), "unsafe member name 'bin/../../outside'"),
    ("a member with an absolute path", lambda good, path: rewritten(good, path, extra=member("/etc/outside")), "unsafe member name '/etc/outside'"),
    ("a symbolic link as a member", lambda good, path: rewritten(good, path, extra=member("bin/link", tarfile.SYMTYPE, "/etc/passwd")), "'bin/link' is neither a file nor a directory"),
    ("a member twice", lambda good, path: rewritten(good, path, extra=member("bin/SHISAN")), "'bin/SHISAN' is there twice"),
    ("an archive that ends too early", lambda good, path: shutil.copy(good, path) and os.truncate(path, os.path.getsize(good) - 4096), "cannot be unpacked"),
    ("one changed byte", lambda good, path: shutil.copy(good, path) and patch(path, lambda d: d.__setitem__(len(d) // 2, d[len(d) // 2] ^ 1)), "cannot be unpacked"),
)


def linked(change):
    """The real map of the linker, changed, against the real plan."""
    def look(target, map_text, work, plan, hackage):
        macos = target.startswith("macos-")
        text, known, libraries = change(map_text, macos, hackage, tuple(pins.GHC_LIBRARIES))
        inventory.check_observed(inventory.observe(text, macos, work, plan), target, known, libraries)
    return look


def with_file(text, macos, file):
    """A map in which something of this library was linked. GNU ld also lists libraries of which nothing was taken; those
    are not inside, so naming the file alone would plant no fault."""
    return text.replace("# Sections:", "[9999] %s(strange.o)\n# Sections:" % file, 1) if macos else text + "\nLOAD %s\n%s(strange.o)\n" % (file, file)


def without_works(target, _map_text, _work, _plan, _hackage):
    """The table of the works of others is emptied: what is required without it is missed at once."""
    held, inventory.WORKS = inventory.WORKS, ()
    try:
        files = inventory.components(target, (), ())
    finally:
        inventory.WORKS = held
    required = {p.split("/")[1] for p in dict(verify.REQUIRED, **(verify.REQUIRED_ON_LINUX if target.startswith("linux-") else {})) if p.startswith("works/")}
    missing = sorted(required - {c.place.split("/")[1] for c in files if c.place.startswith("works/")} - {"gcc-runtime"})
    require(not missing, "required, and not in the inventory: %s" % ", ".join(missing))


INPUTS = (
    ("a linked file that nobody owns", linked(lambda text, macos, h, g: (with_file(text, macos, "/opt/lib/libstrange.a"), h, g)), "nothing owns the linked file /opt/lib/libstrange.a"),
    ("a linked package that the inventory leaves out", linked(lambda text, macos, h, g: (text, [p for p in h if not p.startswith("tls-")], g)), "linked, but not a dependency of the program in the plan: tls-2.1.8"),
    ("an inventory without packages", linked(lambda text, macos, h, g: (text, (), ())), "linked, but not a dependency of the program in the plan: "),
    ("a map that shows no GMP", linked(lambda text, macos, h, g: ("\n".join(l for l in text.split("\n") if "/gmp/lib/libgmp.a" not in l), h, g)), "the map shows nothing of: gmp"),
    ("a package that the lock names and the program does not have", lambda target, _m, _w, plan, _h: lock.check_program(plan, [p._replace(use="program") for p in lock.read_lock()], pins.GHC_LIBRARIES), "the program's packages are not those of the lock"),
    ("a library of GHC that is not in the pins", lambda target, _m, _w, plan, _h: lock.check_program(plan, lock.read_lock(), [l for l in pins.GHC_LIBRARIES if not l.startswith("text-")]), "GHC's libraries in the program are not those of pins.py: text-2.1.3"),
    ("an emptied table of the works of others", without_works, "required, and not in the inventory: "),
)


# Where these archives are really built, and where a maintainer may build them: written down from the runners, the
# container and a Mac, and not computed from the search that they test. Each root of that search is needed by one of them.
BUILT_AT = {
    "macos": ("/private/tmp/shisan-release-build/gmp/lib", "/private/tmp/shisan-release-build/cabal/store", "/Users/runner/work/_temp/downloads", "/Users/runner/work/shisan/shisan/source", "/Users/runner/hostedtoolcache",
              "/var/folders/q1/abc0d/T/ghc1234_0", "/private/var/folders/q1/abc0d/T/cc-1a2b", "/Applications/Xcode_16.4.app/Contents/Developer/Toolchains", "/Library/Developer/CommandLineTools/SDKs/MacOSX26.5.sdk",
              "/opt/homebrew/Cellar/gmp/6.3.0/lib", "/usr/local/Cellar/gmp/6.3.0/lib", "/usr/local/opt/gmp/include", "/opt/local/lib", "/Users/someone/src/shisan/cbits", "/private/work/shisan/cbits", "/Volumes/work/shisan/cbits", "/nix/store/abc-zlib-1.3.2/lib", "/usr/local/lib/pkgconfig", "/usr/local/bin/ghc", "/usr/bin/clang"),
    "linux": ("/shisan-release-build/gmp/lib", "/shisan-release-build/tmp/ghc1234_0", "/root/.ghcup/bin", "/root/.cabal/packages", "/root/src/shisan", "/home/someone/src/shisan", "/tmp/ghc1234_0/include", "/tmp/ccAbCdEf.o", "/home/runner/work/_temp/build/out", "/home/runner/work/shisan/shisan/source",
              "/opt/hostedtoolcache/Python/3.12.1", "/usr/libexec/gcc/x86_64-alpine-linux-musl/15.2.0", "/usr/lib/gcc/aarch64-alpine-linux-musl/15.2.0", "/usr/x86_64-alpine-linux-musl/bin", "/usr/bin/gcc", "/usr/include/gmp.h",
              "/usr/local/lib/python3.12", "/usr/local/bin/cabal", "/nix/store/abc-zlib-1.3.2/lib", "/mnt/work/shisan", "/__w/shisan/shisan/cbits", "/github/workspace/src",
              "/runner/_work/shisan/shisan", "/data/hostedtoolcache/Python/3.12.1", "/srv/.ghcup/bin/ghc", "/srv/.cabal/packages", "/usr/lib/gcc/x86_64-linux-gnu/13", "/usr/libexec/gcc/x86_64-redhat-linux/14"),
}
# How a path can stand in a program: glued to a flag, after a colon, in an address, and by itself.
FORMS = ("-I%s/x", "PATH=a:%s/x", "file://%s/x.c", "%s/x")
NEIGHBOURS = (b"\0file:///usr/share/zoneinfo/\0", b"\0a:/etc/ssl/cert.pem\0", b"\0-I/dev/null\0", b"\0dist/build/Toml/Syntax/Parser.hs\0", b"\0/shisan/etc\0", b"\0TMPDIR\0/tmp\0")


def places(target):
    """One control for each written place of a build, in every form."""
    return [("a place of a build, in every form: " + place, [form % place for form in FORMS]) for place in BUILT_AT[target.split("-")[0]]]


def run_places(good, target):
    """Each form of each place is refused at the end of the real program, and paths that belong there are not. The search
    goes by bytes and not by position, so the last part of the program is enough to stand before them."""
    with open(os.path.join(good, verify.PROGRAM), "rb") as f:
        f.seek(-min(os.path.getsize(f.name), 1 << 18), os.SEEK_END)
        end = f.read()
    system, done = target.split("-")[0], []
    for neighbour in (b"",) + NEIGHBOURS:
        verify.check_bytes(end + neighbour, verify.PROGRAM, system)
    for name, planted_paths in places(target):
        for path in planted_paths:
            refused(name, "names a place of a build machine: ", lambda: verify.check_bytes(end + b"\0" + path.encode() + b"\0", verify.PROGRAM, system))
        done.append(name)
    return done


def forgotten(target):
    """Obligations that the producer of the notices forgets: it neither writes nor expects them. (name, path)"""
    return [("forgotten by the producer: " + p, p) for p in sorted(dict(verify.REQUIRED, **(verify.REQUIRED_ON_LINUX if target.startswith("linux-") else {})))]


def names(target):
    return [n for n, _c, _r in planted(target)] + [n for n, _c, _r in ARCHIVES] + [n for n, _c, _r in INPUTS] + [n for n, _p in places(target)] + [n for n, _p in forgotten(target)]


def refused(name, reason, act):
    try:
        act()
    except Refused as e:
        require(reason in str(e), "control %r was refused for another reason: %s" % (name, e))
        return name
    raise Refused("control %r was accepted" % name)


def in_a_copy(good, scratch, check, name, change, reason):
    with tempfile.TemporaryDirectory(dir=scratch) as d:
        tree = os.path.join(d, "tree")
        shutil.copytree(good, tree, symlinks=True)
        change(tree)
        return refused(name, reason, lambda: check(tree))


def in_an_archive(good, scratch, name, change, reason):
    with tempfile.TemporaryDirectory(dir=scratch) as d:
        path = os.path.join(d, "changed.tar.gz")
        change(good, path)
        into = os.path.join(d, "out")
        done = refused(name, reason, lambda: archive.unpack(path, into))
        require(not os.path.exists(os.path.join(d, "outside")) and not os.path.lexists("/etc/outside"), "control %r wrote outside its directory" % name)
        return done


def run_forgotten(good, scratch, target):
    """The notices are made and compared by a producer that has lost one of them; verify.check_required still finds it."""
    done = []
    with tempfile.TemporaryDirectory(dir=scratch) as d:
        tree = os.path.join(d, "tree")
        shutil.copytree(good, tree, ignore=lambda directory, _names: ["sources"] if directory.endswith("licenses") else [])
        verify.check_required(tree, target)
        for name, path in forgotten(target):
            file = os.path.join(tree, "licenses", path)
            os.rename(file, os.path.join(d, "held"))
            done.append(refused(name, "required, and not there: licenses/" + path, lambda: verify.check_required(tree, target)))
            os.rename(os.path.join(d, "held"), file)
        verify.check_required(tree, target)
    return done


def run_controls(good, packed, out, work, scratch, target, check):
    """`check` accepts the good tree and refuses every planted fault with its reason; so do the unpacking of the good
    archive and the inventory of the real build in OUT. Returns the names."""
    check(good)
    plan, packages = json.loads(read_text(os.path.join(out, "plan.json"))), lock.read_lock()
    with open(os.path.join(out, "shisan.map"), encoding="utf-8", errors="replace") as f:
        map_text = f.read()
    hackage = ["%s-%s" % (p.name, p.version) for p in packages if p.use == "program"]
    linked(lambda text, _macos, h, g: (text, h, g))(target, map_text, work, plan, hackage)
    lock.check_program(plan, packages, pins.GHC_LIBRARIES)
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        trees = [pool.submit(in_a_copy, good, scratch, check, *fault) for fault in planted(target)]
        archives = [pool.submit(in_an_archive, packed, scratch, *fault) for fault in ARCHIVES]
        done = [f.result() for f in trees + archives]
    done += [refused(name, reason, lambda: look(target, map_text, work, plan, hackage)) for name, look, reason in INPUTS]
    done += run_places(good, target)
    done += run_forgotten(good, scratch, target)
    require(len(done) == len(set(done)) and done == names(target), "the controls did not run")
    return done
