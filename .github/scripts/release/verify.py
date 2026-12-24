"""Checks an unpacked archive against what this repository says it must hold. Nothing of it is run here.

What is expected comes from the lock, pins.py, inventory.py and the source checkout, never from the archive."""

import json
import os
import re
import stat
import sys
import tempfile

import binary
import build
import forms
import inventory
import lock
import package
import pins
from common import PRODUCT, Refused, read_text, require, run, sha256_bytes, sha256_file

PROGRAM = "bin/shisan"
# What macOS brings and the program loads. The documentation names them as parts of the system.
SYSTEM = {"/usr/lib/libSystem.B.dylib", "/usr/lib/libiconv.2.dylib", "/usr/lib/libcharset.1.dylib", "/usr/lib/libffi.dylib",
          "/System/Library/Frameworks/Security.framework/Versions/A/Security"}
# The absolute paths that the program may hold: those of the system that it or its libraries use, its configuration, and
# the installation directories that Cabal invents (README.md, "How they are built"). Any other one ends the check, so a
# place of a build machine need not be known to be found. Read in December 2026 in the programs of all three targets.
KNOWN = {
    "all": r"/dev/(null|u?random)|/etc/ssl/cert\.pem|/etc/ssl/certs/ca-certificates\.crt|/etc/pki/tls/certs/ca-bundle\.crt|/etc/xdg|/usr/(local/)?share/|(/\.config)?/shisan/config\.toml"
           r"|/shisan/(bin|etc|(lib|libexec|share)/[a-z0-9_]+-(osx|linux)-ghc-[0-9.]+-[0-9a-f]{4}(/shisan-[0-9.]+(-inplace)?)?)",
    "macos": r"/bin/sh|/usr/lib/(dyld|lib(System\.B|charset\.1|ffi|iconv\.2)\.dylib)|/System/Library/Frameworks/Security\.framework/Versions/A/Security"
             r"|/Library/Keychains/System\.keychain|/System/Library/Keychains/SystemRootCertificates\.keychain",
    "linux": r"/dev/shm|/etc/(group|hosts|localtime|mtab|passwd|resolv\.conf|services|zoneinfo/|ssl/certs/|pki/ca-trust/extracted/pem/tls-ca-bundle\.pem)|/proc/(%d/maps|mounts|se|self/(exe|maps|status|task/%d/comm))"
             r"|(/usr)?/share/zoneinfo/|/usr/local/share/certs/|/system/etc/security/cacerts/|/var/(run/nscd/socket|tmp)",
}
# A path of two parts or more that does not go on from something before it, such as an address or dist/build/.
PATH = re.compile(rb"/(?<![\w.~%$:/-]/)[A-Za-z0-9_.+@%-]{2,}(?:/[A-Za-z0-9_.+@%-]*)+")
# Under these names the builds run and keep their tools, on a hosted runner, in the container or on a maintainer's
# computer: the build's own directory, homes, temporary directories, disks, package managers, compilers. None of them may
# occur in a program or in the record of a build, whatever stands before it, so this is a plain search without exceptions.
# Two things hold the list: check_places, by the places of the real build in every run, and the controls, by a list of
# places that is written down apart from this one (controls.BUILT_AT).
ROOTS = ("/shisan-release-build", "/tmp/", "/private", "/var/folders", "/root", "/home", "/Users", "/Volumes", "/mnt", "/opt", "/nix", "/usr/local/Cellar", "/usr/local/lib", "/usr/local/bin",
         "/Applications", "/Library/Developer", "/usr/bin", "/usr/include", "/usr/lib/gcc", "/usr/libexec/gcc", "-alpine-linux-musl", "/__w", "/runner", "/workspace", "hostedtoolcache", ".ghcup", ".cabal")
# Directories that every machine of a system has, with the same meaning. They say nothing about the one that built, and
# nobody searches for them. So in the record of a build only these kinds can be one of them, and no compiler or checkout.
EVERYWHERE = ("/", "/bin", "/sbin", "/usr/sbin", "/usr/lib", "/tmp", "/private/tmp", "/var/tmp")
ORDINARY = {side + " " + kind: places for side in ("starter", "host") for kind, places in (("home", ("/",)), ("temporary", ("/tmp", "/private/tmp", "/var/tmp")))}
# What the record of a build has to name (Build.places in build.py, places_here in package.py).
RECORDED = {
    "all": {"build work", "build home", "build temporary", "build settings", "build tools", "build scripts", "build downloads", "build source", "build output", "starter home", "starter temporary",
            "host checkout", "host scripts", "host downloads", "host build", "host archives", "host home", "host temporary"},
    "macos": {"compiler sdk", "compiler developer", "compiler clang"},
    "linux": {"compiler cc1", "compiler gcc"},
}


def entries(tree):
    found = {}
    for directory, below, files in os.walk(tree):
        for name in below + files:
            path = os.path.join(directory, name)
            mode = os.lstat(path).st_mode
            require(stat.S_ISREG(mode) or stat.S_ISDIR(mode), "%s is neither a file nor a directory" % os.path.relpath(path, tree))
            if stat.S_ISREG(mode):
                found[os.path.relpath(path, tree)] = stat.S_IMODE(mode)
    return found


def directories(tree):
    return {os.path.relpath(os.path.join(d, name), tree) for d, below, _files in os.walk(tree) for name in below}


def above(files):
    """Every directory that these files need."""
    found = set()
    for path in files:
        while os.path.dirname(path):
            path = os.path.dirname(path)
            found.add(path)
    return found


def members(tree):
    """{path: checksum} of every file."""
    return {f: sha256_file(os.path.join(tree, f)) for f in sorted(entries(tree))}


def check_layout(tree):
    """The files outside the licence texts are exactly the expected ones, and every file has the mode it should have."""
    found = entries(tree)
    expected = {PROGRAM, package.RECORD}
    expected |= {"licenses/sources/" + n for n in (pins.GMP_SOURCE, package.SOURCE, package.TOOLING, inventory.SUFFIX_LIST)}
    expected |= {"licenses/sources/packages/%s-%s.%s" % (p.name, p.version, end) for p in lock.read_lock() for end in ("tar.gz", "cabal")}
    held = {f for f in found if not f.startswith("licenses/") or f.startswith("licenses/sources/") or f == package.RECORD}
    compare(held, expected)
    modes = sorted(f for f, m in found.items() if m != (0o755 if f == PROGRAM else 0o644))
    require(not modes, "wrong permissions: %s" % ", ".join(modes[:5]))


def check_directories(tree):
    """Every directory holds something. This comes after the files were compared, so that a missing file shows as one."""
    compare({d + "/" for d in directories(tree)}, {d + "/" for d in above(entries(tree))})


def compare(found, expected):
    missing, extra = sorted(expected - found), sorted(found - expected)
    require(not missing, "missing from the archive: %s" % ", ".join(missing[:5]))
    require(not extra, "not expected in the archive: %s" % ", ".join(extra[:5]))


def check_program(tree, target):
    system, cpu = target.split("-")
    p = binary.read_program(os.path.join(tree, PROGRAM))
    require((p.system, p.cpu) == (system, cpu), "%s is for %s-%s, not %s" % (PROGRAM, p.system, p.cpu, target))
    if system == "linux":
        require(p.static, "%s needs a loader or shared libraries" % PROGRAM)
    else:
        require(p.minimum == pins.MACOS_MINIMUM, "%s is built for macOS %s, not %s" % (PROGRAM, p.minimum, pins.MACOS_MINIMUM))
        require(not p.search, "%s has library search paths: %s" % (PROGRAM, ", ".join(p.search)))
        require(not p.deferred, "%s lacks code that it needs, which would show only in use: %s" % (PROGRAM, ", ".join(p.deferred[:3])))
        require(set(p.needs) <= SYSTEM, "%s needs a library that is not among those of macOS: %s" % (PROGRAM, ", ".join(sorted(set(p.needs) - SYSTEM))))


def foreign_path(data):
    """The first root of a build machine in some bytes, or None."""
    return next((r for r in ROOTS if r.encode() in data), None)


def unknown_paths(data, system):
    """The absolute paths in some bytes that are not among the known ones. A path that is glued to a letter or to another
    path is not seen here; ROOTS is for those."""
    known = re.compile(KNOWN["all"] + "|" + KNOWN[system])
    return sorted({p for p in (m.group(0).decode() for m in PATH.finditer(data)) if not known.fullmatch(p)})


def check_bytes(data, what, system):
    """Refuses a program or a record that names a place of the machine that built it."""
    named = foreign_path(data)
    require(not named, "%s names a place of a build machine: %s" % (what, named))
    unknown = unknown_paths(data, system)
    require(not unknown, "%s has a path that nobody has read: %s" % (what, ", ".join(unknown[:5])))


def check_paths(tree, target):
    """The program and the record of the build name no place of the machine that built them. The other files need no
    such search: they follow from their sources alone, and are made again and compared in every check, on another
    machine when the archives are collected."""
    for file in (PROGRAM, package.RECORD):
        with open(os.path.join(tree, file), "rb") as f:
            check_bytes(f.read(), file, target.split("-")[0])


def check_place_names(names, target):
    """The record of a build names every kind of place, and none that is not known here."""
    needed = RECORDED["all"] | RECORDED[target.split("-")[0]]
    missing, extra = sorted(needed - set(names)), sorted(set(names) - needed - {"runner " + n for n in build.RUNNER})
    require(not missing, "the record of the build does not say its places: %s" % ", ".join(missing))
    require(not extra, "the record of the build has places of an unknown kind: %s" % ", ".join(extra))


def check_places(record, target):
    """The real build says where it ran and where its tools are, each place as it was given and as what it links to; and
    ROOTS finds every one of them, with something below it. Returns the names, for the receipt."""
    require(isinstance(record, dict), "nothing says where this was built")
    check_place_names(record, target)
    whole = lambda p: isinstance(p, str) and os.path.isabs(p) and os.path.normpath(p) == p
    bad = sorted(n for n, both in record.items() if not (isinstance(both, list) and len(both) == 2 and all(map(whole, both))))
    require(not bad, "the record of the build does not say where these are and what they link to: %s" % ", ".join(bad))
    work = build.WORK[target.split("-")[0]]
    require(record["build work"] == [work, work], "the build did not run in %s: %s" % (work, record["build work"]))
    known = lambda name, p: p in ORDINARY.get(name, ()) if p in EVERYWHERE else foreign_path((p + "/").encode())
    missed = sorted({p for name, both in record.items() for p in both if not known(name, p)})
    require(not missed, "the build used places that the search for places does not know: %s" % ", ".join(missed))
    return sorted(record)


def check_sources(tree, checkout, source_sha, tooling_sha, version):
    sources = os.path.join(tree, "licenses/sources")
    require(sha256_file(os.path.join(sources, pins.GMP_SOURCE)) == pins.GMP_SHA256, "the source of GMP is not the pinned one")
    for p in lock.read_lock():
        for end, sha256 in (("tar.gz", p.source), ("cabal", p.metadata)):
            name = "%s-%s.%s" % (p.name, p.version, end)
            require(sha256_file(os.path.join(sources, "packages", name)) == sha256, "the source %s is not the locked one" % name)
    require(sha256_file(os.path.join(sources, inventory.SUFFIX_LIST)) == pins.SUFFIX_LIST_SHA256, "the Public Suffix List is not the one that http-client was made from")
    with tempfile.TemporaryDirectory() as d:
        own, scripts = os.path.join(d, package.SOURCE), os.path.join(d, package.TOOLING)
        package.export(checkout, source_sha, "%s-%s" % (PRODUCT, version), own)
        package.export_scripts(tooling_sha, scripts)
        require(sha256_file(own) == sha256_file(os.path.join(sources, package.SOURCE)), "the source of Shisan is not that of %s" % source_sha)
        require(sha256_file(scripts) == sha256_file(os.path.join(sources, package.TOOLING)), "the release scripts are not those of %s" % tooling_sha)


# What has to be there whatever inventory.py says, and words that it has to have. Written down from the licences and not
# computed, so that something that the producer forgets is missed here.
REQUIRED = {
    "NOTICE.md": ("LGPL", "Mozilla Public License 2.0", "RELINKING.md", "sources/public-suffix-list.dat"),
    "RELINKING.md": ("LGPL, version 3 or later", "gmp-6.3.0.tar.xz", "build.py build", "`bin/shisan`"),
    "COMPONENTS.tsv": ("gmp\t6.3.0\tLGPL-3.0-or-later or GPL-2.0-or-later", "public-suffix-list\t2015-04-07\tMPL-2.0", "hbc\t"),
    "shisan/LICENSE": ("MIT License", "shichirouji21"),
    "gmp/COPYING.LESSERv3": ("GNU LESSER GENERAL PUBLIC LICENSE", "Version 3, 29 June 2007", "Combined Works"),
    "gmp/COPYINGv3": ("GNU GENERAL PUBLIC LICENSE", "Version 3, 29 June 2007"),
    "gmp/COPYINGv2": ("GNU GENERAL PUBLIC LICENSE", "Version 2, June 1991"),
    "works/public-suffix-list/LICENSE": ("Mozilla Public License Version 2.0",), "works/publicsuffixlist/LICENSE": ("Myles C. Maxfield",),
    "works/xxHash/LICENSE": ("Yann Collet",), "works/md5-plumb/LICENSE": ("Colin Plumb",), "works/singletons/LICENSE": ("Richard Eisenberg",), "works/lens/LICENSE": ("Edward Kmett",),
    "works/unicode-character-database/LICENSE": ("UNICODE LICENSE V3",), "works/unicode-data-ghc/LICENSE": ("Composewell",), "works/bsd-execvp/LICENSE": ("Regents of the University of California",),
    "works/ed448-goldilocks/LICENSE": ("Cryptography Research, Inc.", "Permission is hereby granted, free of charge"), "works/hoehrmann-utf8-decoder/LICENSE": ("Bjoern Hoehrmann", "Permission is hereby granted, free of charge"),
    "works/th-desugar/LICENSE": ("Richard Eisenberg", "Neither the name of the author"), "works/file-embed/LICENSE": ("Michael Snoyman", "Redistributions in binary form"), "works/HTTP/LICENSE": ("Warrick Gray", "Redistributions in binary form"),
    "works/android-p256/LICENSE": ("The Android Open Source Project", "Redistributions in binary form"), "works/curve25519-donna/LICENSE": ("Code released into the public domain",), "works/ed25519-donna/LICENSE": ("Public domain by Andrew M.",),
    "works/poly1305-donna/LICENSE": ("MIT or PUBLIC DOMAIN",), "works/argon2-reference/LICENSE": ("Dmitry Khovratovich", "CC0 1.0 Universal"), "works/blake2-reference/LICENSE": ("Samuel Neves", "CC0 1.0 Universal"),
    "works/fast-pbkdf2/LICENSE": ("Joseph Birr-Pixton", "CC0 1.0 Universal"), "works/argon2-binding/LICENSE": ("Ollie Charles",), "works/web-routes/LICENSE": ("Jeremy Shaw",), "works/blaze-textual/LICENSE": ("MailRank, Inc.",),
    "works/golang-crypto/LICENSE": ("The Go Authors",), "works/openbsd-bcrypt-pbkdf/LICENSE": ("Ted Unangst",),
    "works/utf8-string/LICENSE": ("Galois Inc.",), "works/blaze-builder-enumerator/LICENSE": ("Simon Meier",), "works/nginx-mime-types/LICENSE": ("Igor Sysoev",), "works/apache-mime-types/LICENSE": ("public domain",),
    "works/musl/LICENSE": ("Rich Felker", "MIT license"),
    "haskell/toml-parser-templates/LICENSE-alex": ("Simon Marlow",), "haskell/toml-parser-templates/LICENSE-happy": ("Simon Marlow",),
    "haskell/crypton-1.0.6/NOTICES-IN-SOURCE.txt": ("Google Inc.", "Cryptography Research, Inc.", "The Android Open Source Project", "Samuel Neves"),
    "haskell/unix-time-0.4.17/NOTICES-IN-SOURCE.txt": ("The FreeBSD Foundation", "Nexenta Systems", "Kungliga Tekniska"),
    "haskell/streaming-commons-0.2.3.1/NOTICES-IN-SOURCE.txt": ("hoehrmann.de",), "haskell/hashable-1.5.1.0/NOTICES-IN-SOURCE.txt": ("Yann Collet",),
    "ghc/text-2.1.3/LICENSE": ("Tom Harper",), "ghc/bytestring-0.12.2.0/LICENSE": ("Don Stewart", "Duncan Coutts"), "ghc/exceptions-0.10.9/LICENSE": ("Edward Kmett",),
    "ghc/parsec-3.1.18.0/LICENSE": ("Daan Leijen", "Paolo Martini"), "ghc/filepath-1.5.4.0/LICENSE": ("Neil Mitchell",), "ghc/rts-1.0.2/LICENSE": ("The Glasgow Haskell Compiler License",),
    "ghc/NOTICES-IN-SOURCE.txt": ("Regents of the University of California", "Koz Ross", "Roman Leshchinskiy", "Lennart Kolmodin", "Bryan O'Sullivan"),
}
REQUIRED_ON_LINUX = {
    "works/libffi/LICENSE": ("libffi", "Anthony Green"), "works/dlmalloc/LICENSE": ("Doug Lea",), "works/llvm-elf-relocations/LICENSE": ("University of Illinois",),
    "works/gcc-runtime/COPYING.RUNTIME": ("GCC RUNTIME LIBRARY EXCEPTION",), "works/gcc-runtime/COPYING3": ("GNU GENERAL PUBLIC LICENSE", "Version 3, 29 June 2007"),
}


def check_required(tree, target):
    for path, words in dict(REQUIRED, **(REQUIRED_ON_LINUX if target.startswith("linux-") else {})).items():
        file = os.path.join(tree, "licenses", path)
        require(os.path.isfile(file), "required, and not there: licenses/%s" % path)
        with open(file, encoding="utf-8", errors="replace") as f:
            text = re.sub(r"\s+", " ", f.read())
        absent = [w for w in words if re.sub(r"\s+", " ", w) not in text]
        require(not absent, "licenses/%s does not have the words %r" % (path, absent))
    for p in lock.read_lock():
        place = os.path.join(tree, "licenses/haskell/%s-%s" % (p.name, p.version))
        require(p.use != "program" or os.path.isdir(place) and any(re.match(r"(licen[cs]e|copying)", n, re.I) for n in os.listdir(place)), "required, and not there: a licence of %s" % p.name)


MADE = {}


def expected_licences(target, version, own_licence, sources):
    """The notices again, from sources that check_sources has just found to be the pinned ones. Equal sources give equal
    notices, so they are made once for all trees of a target, whichever tree came first."""
    key = (target, version, own_licence)
    if key not in MADE:
        MADE[key] = inventory.licence_files(target, version, sources, own_licence, package.notice(version, target), package.relinking())
    return MADE[key]


def check_licences(tree, target, version, checkout):
    """Every notice is, byte for byte, what the verified sources give."""
    base = os.path.join(tree, "licenses")
    with open(os.path.join(checkout, "LICENSE"), "rb") as f:
        own_licence = f.read()
    files = expected_licences(target, version, own_licence, os.path.join(base, "sources"))
    found = {f[len("licenses/"):] for f in entries(tree) if f.startswith("licenses/") and not f.startswith("licenses/sources/") and f != package.RECORD}
    compare({"licenses/" + f for f in found}, {"licenses/" + f for f in files})
    other = sorted(f for f, data in files.items() if sha256_file(os.path.join(base, f)) != sha256_bytes(data))
    require(not other, "not what the verified sources give: %s" % ", ".join("licenses/" + f for f in other[:5]))


def check_info(tree, target, version, state, source_sha, tooling_sha):
    info = json.loads(read_text(os.path.join(tree, package.RECORD)))
    expected = {"product": PRODUCT, "version": version, "target": target, "state": state, "tag": "v" + version if state == "tagged" else None,
                "source_sha": source_sha, "tooling_sha": tooling_sha}
    wrong = sorted(k for k, v in expected.items() if info.get(k) != v)
    require(not wrong, "BUILD-INFO.json is about another build: %s" % ", ".join("%s is %r" % (k, info.get(k)) for k in wrong))
    require(info.get("program_sha256") == sha256_file(os.path.join(tree, PROGRAM)), "%s is not the file that was built" % PROGRAM)
    return info


def check_signatures(tree, target):
    """macOS on Apple silicon ends a program whose signature does not fit it. Only macOS can check one."""
    if target.startswith("macos-") and sys.platform == "darwin":
        try:
            run(["/usr/bin/codesign", "--verify", "--strict", os.path.join(tree, PROGRAM)])
        except Refused:
            raise Refused("the signature of %s does not fit it" % PROGRAM)


def check_tree(tree, target, version, state, source_sha, tooling_sha, checkout):
    """Every check of the files, in an order in which each fault shows as itself. Returns BUILD-INFO.json."""
    check_layout(tree)
    check_program(tree, target)
    check_paths(tree, target)
    check_sources(tree, checkout, source_sha, tooling_sha, version)
    check_licences(tree, target, version, checkout)
    forms.check(tree)
    check_directories(tree)
    check_required(tree, target)
    info = check_info(tree, target, version, state, source_sha, tooling_sha)
    build.check_tools(info["tools"], target)
    check_signatures(tree, target)
    return info
