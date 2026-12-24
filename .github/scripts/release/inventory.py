"""Whose code is inside a portable archive, and the licences and sources that go with it.

Three questions, each answered from a different observation:
  what was linked      the linker's map: every object has a known owner, or the build ends
  what it came from    cabal's plan: every package the program depends on, since GHC copies code of one package
                       into another without a trace in the map
  what was read        WORKS below: code of other projects inside those packages, found by reading the sources
                       that packages.lock.tsv and pins.py name. REVIEWED says which ones were read.

README.md, "Whose code is inside", says what this shows and where it ends."""

import collections
import io
import os
import re
import tarfile

import lock
import pins
from common import PRODUCT, require, sha256_bytes, sha256_file

HERE = os.path.dirname(os.path.abspath(__file__))
TEXTS = os.path.join(HERE, "licences")

Component = collections.namedtuple("Component", "name version licence origin place")

# The lock whose packages were read for the works of others. Another lock has to be read again.
REVIEWED = "8dffc39378d1a654033f9eee13def3b3b51f1a603bafec47b331d4f318d276f0"

# Code or data of other projects inside what is linked: name, version, licence, where it is, its text in licences/, targets.
# The licence of a Haskell package is what that package declares; of anything else, what its text is. Code from a project
# that has a row of its own, as a package or as one of GHC's libraries, is not listed again, and neither is code that is
# compiled on other systems only (FreeBSD's strftime in unix-time, HighwayHash for POWER in xxHash).
WORKS = (
    ("xxHash", "0.8.3", "BSD-2-Clause", "the hash function of GHC's runtime system (rts/xxhash.h) and of the package hashable", "xxhash-0.8.3.txt", "all"),
    ("unicode-character-database", "16.0.0, 15.1.0 and 10.0.0", "Unicode-3.0", "tables in GHC's libraries text and ghc-internal and in the package basement", "unicode-3.0.txt", "all"),
    ("unicode-data-ghc", "in ghc-9.10.3", "BSD-3-Clause", "the modules around those tables in ghc-internal", "unicode-data-ghc.txt", "all"),
    ("md5-plumb", "1993", "public domain", "the MD5 code in ghc-internal (cbits/md5.c), by Colin Plumb", "md5.txt", "all"),
    ("singletons", "in ghc-9.10.3", "BSD3", "class declarations in ghc-internal, copied from the package singletons", "singletons.txt", "all"),
    ("lens", "in containers-0.7", "BSD2", "alterF of Data.IntMap in GHC's library containers, from the package lens", "lens.txt", "all"),
    ("bsd-execvp", "in ghc-9.10.3", "BSD-4-Clause-UC", "a derivative of BSD's execvp in GHC's library unix (cbits/execvpe.c); the University of California withdrew the advertising clause in 1999", "bsd-execvp.txt", "all"),
    ("ed448-goldilocks", "in crypton-1.0.6", "MIT", "the code for Ed448 and X448 in the package crypton (Decaf, by Mike Hamburg)", "ed448-goldilocks.txt", "all"),
    ("curve25519-donna", "in crypton-1.0.6", "public domain", "the code for X25519 in the package crypton, by Adam Langley", "curve25519-donna.txt", "all"),
    ("ed25519-donna", "in crypton-1.0.6", "public domain", "the code for Ed25519 in the package crypton, by Andrew Moon", "ed25519-donna.txt", "all"),
    ("poly1305-donna", "in crypton-1.0.6", "MIT or public domain", "parts of the code for Poly1305 in the package crypton, by Andrew Moon; used here as public domain", "poly1305-donna.txt", "all"),
    ("android-p256", "in crypton-1.0.6", "BSD-3-Clause", "the code for the curve P-256 in the package crypton, from the Android Open Source Project", "android-p256.txt", "all"),
    ("argon2-reference", "in crypton-1.0.6", "CC0-1.0 or Apache-2.0", "the reference code of Argon2 in the package crypton; used here under the CC0", "argon2-reference.txt", "all"),
    ("blake2-reference", "in crypton-1.0.6", "CC0-1.0 or OpenSSL or Apache-2.0", "the reference code of BLAKE2 in the package crypton; used here under the CC0", "blake2-reference.txt", "all"),
    ("fast-pbkdf2", "in crypton-1.0.6", "CC0-1.0", "the code for PBKDF2 in the package crypton, by Joseph Birr-Pixton", "fast-pbkdf2.txt", "all"),
    ("argon2-binding", "in crypton-1.0.6", "BSD3", "the module Crypto.KDF.Argon2 of the package crypton started from the package argon2, by Ollie Charles", "argon2-binding.txt", "all"),
    ("golang-crypto", "in crypton-1.0.6", "BSD-3-Clause", "the Twofish code of the package crypton is based on that of Go", "golang-crypto.txt", "all"),
    ("openbsd-bcrypt-pbkdf", "in crypton-1.0.6", "ISC", "a port of OpenBSD's bcrypt_pbkdf in the package crypton", "openbsd-bcrypt-pbkdf.txt", "all"),
    ("publicsuffixlist", "in http-client-0.7.19", "BSD3", "the modules Network.PublicSuffixList in the package http-client, from the package publicsuffixlist", "publicsuffixlist.txt", "all"),
    ("public-suffix-list", "2015-04-07", "MPL-2.0", "the data in those modules, generated from Mozilla's list; the list itself is sources/public-suffix-list.dat", "mpl-2.0.txt", "all"),
    ("HTTP", "in http-client-0.7.19", "BSD3", "the module Network.HTTP.Proxy in the package http-client, from the package HTTP", "http.txt", "all"),
    ("web-routes", "in http-types-0.12.4", "BSD3", "the first implementation of the path encoding in the package http-types, by Jeremy Shaw", "web-routes.txt", "all"),
    ("th-desugar", "in th-abstraction-0.7.2.0", "BSD3", "the code for function types in the package th-abstraction, from the package th-desugar", "th-desugar.txt", "all"),
    ("file-embed", "in th-compat-0.1.7", "BSD2", "a function of the package th-compat, modified from the package file-embed", "file-embed.txt", "all"),
    ("hoehrmann-utf8-decoder", "2010", "MIT", "the decoder of UTF-8 in the package streaming-commons (cbits/text-helper.c), and the tables of its state machine in GHC's library text", "hoehrmann-utf8.txt", "all"),
    ("blaze-textual", "in bytestring-0.12.2.0", "BSD3", "the writing of decimal numbers in GHC's libraries bytestring and text, from the package blaze-textual of MailRank, Inc.", "blaze-textual.txt", "all"),
    ("utf8-string", "in network-uri-2.6.4.2", "BSD3", "two functions of the package network-uri, from the package utf8-string", "utf8-string.txt", "all"),
    ("blaze-builder-enumerator", "in streaming-commons-0.2.3.1", "BSD3", "Data.Streaming.ByteString.Builder in the package streaming-commons is adapted from it", "blaze-builder-enumerator.txt", "all"),
    ("apache-mime-types", "in mime-types-0.1.2.2", "public domain", "the table of the package mime-types is generated from this list of Apache's and from the one of nginx", "apache-mime-types.txt", "all"),
    ("nginx-mime-types", "in mime-types-0.1.2.2", "BSD-2-Clause", "the other list that the table of the package mime-types is generated from", "nginx.txt", "all"),
    ("musl", pins.ALPINE_REVIEWED["musl"], "MIT", "strndup in GHC's runtime system (rts/RtsUtils.c) and, on Linux, the C library as Alpine builds it", "musl-1.2.5.txt", "all"),
    ("llvm-elf-relocations", "in ghc-9.10.3", "NCSA", "the numbers of ELF relocations in GHC's runtime system", "llvm-elf-relocations.txt", "linux"),
    ("libffi", "3.4.6", "MIT", "the foreign function library that GHC's Linux distributions link into the runtime system", "libffi-3.4.6.txt", "linux"),
    ("dlmalloc", "in libffi-3.4.6", "public domain", "the memory allocator in libffi, by Doug Lea", "dlmalloc.txt", "linux"),
)

# Origins that a project states without other terms than its own: name, what the project says, where its licence is.
STATED = (
    ("hbc", "GHC says that the conversion of floating point numbers in its runtime system and nubBy in ghc-internal come from the compiler HBC", "ghc/rts-1.0.2"),
    ("gnu-getopt", "GHC says that System.Console.GetOpt in base is a Haskell port of the GNU getopt library, by Sven Panne", "ghc/base-4.20.2.0"),
    ("gcc-response-files", "GHC says that the order of the cases in GHC.ResponseFile is taken from GCC", "ghc/ghc-internal-9.1003.0"),
    ("c2hs-gmodule", "GHC says that System.Posix.DynamicLinker in unix is derived from GModule.chs of c2hs, by M. Weber and M. Chakravarty", "ghc/unix-2.8.7.0"),
    ("haskell-98-report", "GHC says that parts of its libraries are code of the Haskell 98 Report and of its addendum on foreign functions, whose terms are in the same text", "ghc/base-4.20.2.0"),
    ("nhc12", "GHC says that the merge sort of Data.List was contributed to the compiler nhc12 by Thomas Nordin", "ghc/ghc-internal-9.1003.0"),
    ("ghc", "bifunctors says that three functions on lists are taken from GHC", "ghc/rts-1.0.2"),
    ("farsh", "xxHash says that the constant secret of its XXH3 is taken from FARSH", "works/xxHash"),
    ("meta-async", "async says that two of its modules are by Meta Platforms, Inc., under the licence in its file LICENSE", "haskell/async-2.2.6"),
    ("whirlpool-reference", "crypton says that its Whirlpool code is by Paulo Barreto and Vincent Rijmen, modified by Stijn van Drongelen", "haskell/crypton-1.0.6"),
    ("crypto-4.2", "crypton says that its DES module is a copy and its Blowfish module a descendant of those of the package Crypto", "haskell/crypton-1.0.6"),
    ("notmuch", "crypton says that a compiler macro in decaf/common.h is taken from libnotmuch", "haskell/crypton-1.0.6"),
    ("prim-ref", "primitive says that Data.Primitive.PrimVar is adapted from Edward Kmett's library prim-ref", "haskell/primitive-0.9.1.0"),
    ("bspack", "memory says that Data.ByteArray.Pack comes from the package bspack, by Nicolas Di Prima", "haskell/memory-0.18.0"),
)

COPYLEFT = "LGPL-3.0-or-later or GPL-2.0-or-later"
NOTICES = "NOTICES-IN-SOURCE.txt"
# The source form of the one component under the MPL, shipped beside the other sources.
SUFFIX_LIST = "public-suffix-list.dat"

# Templates that the generators happy and alex copy into the parser of the package toml-parser.
GENERATORS = ("happy", "happy-lib", "alex")

# What the macOS linker may take from the system: these stubs of the SDK, and nothing else.
MACOS_STUBS = re.compile(r"/SDKs/MacOSX[0-9.]*\.sdk/(usr/lib/(lib(m|dl|c|z|iconv|ffi|pthread|charset|charset\.1|System|System\.B)|system/lib[A-Za-z0-9_]+)"
                         r"|System/Library/Frameworks/Security\.framework/(Versions/A/)?Security)\.tbd$")


# ------------------------------------------------------------------ what was linked

def linked_files(text, macos):
    """The object files and archives in a linker's map, archives without their members."""
    if macos:
        require("# Object files:" in text and "# Sections:" in text, "this is not a map of Apple's linker")
        section = text.split("# Object files:", 1)[1].split("# Sections:", 1)[0]
        files = {m.group(1) for m in re.finditer(r"^\[ *\d+\] (.+)$", section, re.M)} - {"linker synthesized"}
    else:
        require("Linker script and memory map" in text, "this is not a map of GNU ld")
        files = {m.group(1) for m in re.finditer(r"^LOAD (\S+)$", text, re.M)}
        # Of an archive that was merely offered, no member is named: neither in the list of what was taken, at the start of
        # a line, nor in the memory map, which alone has the members of an archive that was taken as a whole.
        taken = set(re.findall(r"(/[^\s()]+\.a)\([^\s()]+\)", text))
        files = {f for f in files if not f.endswith(".a") or f in taken}
    files = {re.sub(r"\([^()]*\)$", "", f) for f in files}
    require(files, "the map names no file")
    return files


def owner(file, macos, work, units):
    """Who a linked file belongs to: ("hackage"|"ghc"|"gmp"|"libffi"|"musl"|"gcc"|"system"|"own", name-version)."""
    inside = file[len(work) + 1:] if file.startswith(work + "/") else None
    if inside:
        found = re.match(r"cabal/store/[^/]+/([^/]+)/lib/libHS[^/]+\.a$", inside)
        if found and found.group(1) in units:
            return "hackage", units[found.group(1)]
        found = re.match(r"ghc/lib/.*/libHS([A-Za-z][A-Za-z0-9-]*?)-(\d+(?:\.\d+)*)[^/]*\.a$", inside)
        if found:
            return "ghc", "%s-%s" % found.groups()
        if re.match(r"ghc/lib/.*/libCffi[^/]*\.a$", inside):
            return "libffi", "libffi"
        if inside == "gmp/lib/libgmp.a":
            return "gmp", "gmp-" + pins.GMP_VERSION
        if re.match(r"(dist-[a-z]+|tmp)/", inside):
            return "own", PRODUCT
    elif macos and MACOS_STUBS.search(file):
        return "system", os.path.basename(file)
    elif not macos and re.match(r"/tmp/cc\w+\.o$", file):
        return "own", PRODUCT
    elif not macos and re.match(r"/usr/lib/gcc/[^/]+/%s/(\.\./)*(\.\./lib/)?(lib(c|m|dl|pthread|rt|util|ssp_nonshared)\.a|r?crt[1in]\.o)$" % re.escape(pins.ALPINE_REVIEWED["gcc"]), file) \
            or not macos and re.match(r"/usr/lib/(lib(c|m|dl|pthread|rt|util|ssp_nonshared)\.a|r?crt[1in]\.o)$", file):
        return "musl", "musl"
    elif not macos and re.match(r"/usr/lib/gcc/[^/]+/%s/(libgcc(_eh)?\.a|crt(begin|end)[TS]?\.o)$" % re.escape(pins.ALPINE_REVIEWED["gcc"]), file):
        return "gcc", "gcc"
    require(False, "nothing owns the linked file %s" % file)


def observe(map_text, macos, work, plan):
    """The owners of everything in the map: {(kind, name)}."""
    units = {u["id"]: "%s-%s" % (u["pkg-name"], u["pkg-version"]) for u in plan["install-plan"]}
    return {owner(f, macos, work, units) for f in linked_files(map_text, macos)}


def check_observed(observed, target, hackage, ghc):
    """Refuses a link that has something outside the inventory, or lacks what must be there."""
    needed = {"hackage", "ghc", "gmp", "own"} | ({"system"} if target.startswith("macos-") else {"libffi", "musl", "gcc"})
    others = sorted("%s (%s)" % (n, k) for k, n in observed if k not in needed)
    require(not others, "linked, but not listed for %s: %s" % (target, ", ".join(others)))
    known = {"hackage": set(hackage), "ghc": set(ghc)}
    strange = sorted(n for k, n in observed if k in known and n not in known[k])
    require(not strange, "linked, but not a dependency of the program in the plan: %s" % ", ".join(strange))
    kinds = {k for k, _n in observed}
    require(needed <= kinds, "the map shows nothing of: %s" % ", ".join(sorted(needed - kinds)))


# ------------------------------------------------------------------ what has to be there

def components(target, hackage, ghc):
    """Every component whose notice the archive of this target must have. Packages are name-version."""
    found = [Component(PRODUCT, None, "MIT", "this program", PRODUCT)]
    found.append(Component("gmp", pins.GMP_VERSION, COPYLEFT, "arithmetic on large numbers, linked statically; see RELINKING.md", "gmp"))
    split = lambda p: p.rsplit("-", 1)
    found += [Component(*split(p), None, "a Haskell package from Hackage", "haskell/" + p) for p in hackage]
    found += [Component(*split(p), None, "a library that comes with GHC " + pins.GHC_VERSION, "ghc/" + p) for p in ghc]
    system = target.split("-")[0]
    found += [Component(n, v, licence, where, "works/" + n) for n, v, licence, where, _text, on in WORKS if on in ("all", system)]
    found += [Component(n, None, "as the project it is in", said, place) for n, said, place in STATED]
    if system == "linux":
        found.append(Component("gcc-runtime", pins.ALPINE_REVIEWED["gcc"], "GPL-3.0-or-later WITH GCC-exception-3.1", "the C compiler's runtime library", "works/gcc-runtime"))
    return found


# ------------------------------------------------------------------ texts and sources

def licence_of(archive):
    """The licence that a Haskell source archive declares, and its licence files: (identifier, {name: bytes})."""
    texts, declared = {}, None
    with tarfile.open(archive) as t:
        for m in t:
            parts = m.name.split("/")
            if len(parts) == 2 and m.isfile():
                data = t.extractfile(m).read()
                if parts[1].endswith(".cabal"):
                    named = re.search(r"^license:\s*(\S.*)$", data.decode("utf-8", "replace"), re.M | re.I)
                    declared = named and named.group(1).strip()
                if re.match(r"(licen[cs]e|copying|notice)", parts[1], re.I):
                    texts[parts[1]] = data
    return declared, texts


COMMENT = re.compile(r"/\*.*?\*/|\{-.*?-\}|(?:^[ \t]*(?://|--|#)[^\n]*\n)+", re.S | re.M)
HOLDER = re.compile(r"copyright|\(c\) *\d{4}|public domain|creative ?commons|\bCC0\b", re.I)


def notices_in_source(archive):
    """The comments of a source archive that name a holder or a dedication, each once, with the files they are in."""
    found = collections.OrderedDict()
    with tarfile.open(archive) as t:
        for m in sorted(t.getmembers(), key=lambda m: m.name):
            if not m.isfile() or not re.search(r"\.(hs|hsc|lhs|x|y|c|h|S|inc|table)$", m.name):
                continue
            text = t.extractfile(m).read().decode("utf-8", "replace")
            for c in COMMENT.finditer(text):
                if HOLDER.search(c.group(0)):
                    found.setdefault(c.group(0).strip("\n"), []).append(m.name.split("/", 1)[1])
    out = io.StringIO()
    for comment, files in found.items():
        out.write("%s\n%s\n\n" % ("\n".join("== " + f for f in files), comment))
    return out.getvalue()


def ghc_text(library):
    """The tracked licence of one of GHC's libraries."""
    return os.path.join(TEXTS, "ghc", library + ".txt")


def licence_files(target, version, sources, own_licence, notice, relinking):
    """Everything in licenses/ but the sources and BUILD-INFO.json, as {path: bytes}. It follows from verified inputs
    alone: package.py writes these files, and verify.py makes them again and compares.

    `sources` has GMP's archive and packages/."""
    files, listed = {}, []
    def tracked(name):
        with open(os.path.join(TEXTS, name), "rb") as f:
            return f.read()
    works = {n: text for n, _v, _l, _w, text, _on in WORKS}
    stated = {n for n, _said, _place in STATED}
    hackage = ["%s-%s" % (p.name, p.version) for p in lock.read_lock() if p.use == "program"]
    with tarfile.open(os.path.join(sources, pins.GMP_SOURCE)) as t:
        for name in ("COPYING", "COPYING.LESSERv3", "COPYINGv2", "COPYINGv3", "README", "AUTHORS"):
            files["gmp/" + name] = t.extractfile("gmp-%s/%s" % (pins.GMP_VERSION, name)).read()
    for c in components(target, hackage, pins.GHC_LIBRARIES):
        licence = c.licence
        if c.name == PRODUCT:
            files[c.place + "/LICENSE"] = own_licence
        elif c.name in stated:
            licence = "as %s" % c.place.split("/")[1]
        elif c.place.startswith("haskell/"):
            archive = os.path.join(sources, "packages", "%s-%s.tar.gz" % (c.name, c.version))
            licence, texts = licence_of(archive)
            require(licence and texts, "%s-%s has no licence text" % (c.name, c.version))
            files.update(("%s/%s" % (c.place, name), data) for name, data in texts.items())
            found = notices_in_source(archive)
            if found:
                files[c.place + "/" + NOTICES] = found.encode("utf-8")
        elif c.place.startswith("ghc/"):
            library = "%s-%s" % (c.name, c.version)
            data = tracked("ghc/%s.txt" % library)
            require(sha256_bytes(data) == pins.GHC_LIBRARIES[library], "the licence text of GHC's library %s is another one" % library)
            files[c.place + "/LICENSE"], licence = data, pins.GHC_DECLARED[library]
        elif c.name == "gcc-runtime":
            files[c.place + "/COPYING.RUNTIME"], files[c.place + "/COPYING3"] = tracked("gcc-runtime-exception-3.1.txt"), files["gmp/COPYINGv3"]
        elif c.place != "gmp":
            files[c.place + "/LICENSE"] = tracked(works[c.name])
        listed.append(c._replace(licence=licence))
    # The generators' templates are in the parser of toml-parser. happy-lib is happy's own library, without a licence file.
    for p in lock.read_lock():
        if p.name in GENERATORS:
            _licence, texts = licence_of(os.path.join(sources, "packages", "%s-%s.tar.gz" % (p.name, p.version)))
            require(texts or p.name == "happy-lib", "%s has no licence text" % p.name)
            files.update(("haskell/toml-parser-templates/%s-%s" % (name, p.name), data) for name, data in texts.items())
    listed.append(Component("happy-and-alex-templates", "as in the lock", "BSD-2-Clause and BSD-3-Clause", "parser code that happy and alex generate into the package toml-parser", "haskell/toml-parser-templates"))
    files["ghc/" + NOTICES] = tracked("ghc/" + NOTICES)
    for c in listed:
        require(any(f.startswith(c.place + "/") for f in files), "%s has no text at licenses/%s" % (c.name, c.place))
    rows = ["component\tversion\tlicence\twhat it is\ttext"] + ["\t".join((c.name, c.version or (version if c.name == PRODUCT else "not stated"), c.licence, c.origin, "licenses/" + c.place)) for c in listed]
    files["COMPONENTS.tsv"] = ("\n".join(rows) + "\n").encode("utf-8")
    files["NOTICE.md"], files["RELINKING.md"] = notice.encode("utf-8"), relinking.encode("utf-8")
    empty = sorted(f for f, data in files.items() if len(data) < 60)
    require(not empty, "no text in %s" % ", ".join(empty))
    return files


def reviewed(lock_path):
    require(sha256_file(lock_path) == REVIEWED, "packages.lock.tsv is not the one whose packages were read for the works of others (REVIEWED in inventory.py)")


def observed_table(observed):
    return "".join("%s\t%s\n" % o for o in sorted(observed))

