"""Writes licences/ghc/ from GHC's source: the licence of each of GHC's libraries and of its runtime system, and the
copyright statements in their files. Prints the checksum of each licence and the name that the library itself declares
for it, for GHC_LIBRARIES and GHC_DECLARED in pins.py.

  python3 ghc_texts.py ghc-9.10.3-src.tar.xz

GHC's binary distribution has the compiler's own licence in the place of each library's, so it cannot be used for this.
The source is the pinned one (GHC_SOURCE in pins.py). It is needed only here, when GHC changes; a build uses the tracked
files."""

import collections
import os
import re
import sys
import tarfile

import inventory
import pins
from common import Refused, require, sha256_file, write_text

# Not compiled into the libraries for macOS and Linux.
ELSEWHERE = re.compile(r"/(tests?|testsuite|bench(marks)?|containers-tests|simdutf|jsbits|js|wasm|win32|tools|docs?|codepages|scripts|examples)/", re.I)
OWN = re.compile(r"University (Court|of Glasgow)|Glasgow University|GHC (Team|Developers)|above copyright|copyright (notice|holder|owner|law)|SHALL THE COPYRIGHT", re.I)
# A statement names a year or somebody. One that goes on in the next lines has a holder in each.
STATEMENT = re.compile(r"^.*(?:(?i:\bcopyright\b).*[A-Za-z0-9]{3}|\([cC]\)\s+(?:(?:19|20)\d\d|[A-Z][a-z]+ [A-Z])|\u00a9|(?i:\bpublic domain\b)).*(?:\n(?:--|\s\*)?\s+\([cC]\)\s+(?:\d{4}|[A-Z]).*)*", re.M)


def place(library):
    name = library.rsplit("-", 1)[0]
    return {"rts": "rts/", "containers": "libraries/containers/containers/"}.get(name, "libraries/%s/" % name)


def collect(archive):
    top = "ghc-%s/" % pins.GHC_VERSION
    licences, declared, said = {}, {}, collections.OrderedDict()
    places = {library: place(library) for library in pins.GHC_LIBRARIES}
    seen = set()
    with tarfile.open(archive) as t:
        for m in t:
            name = m.name[len(top):]
            for library, below in places.items():
                # A licence may be a link to another file of the source.
                if name == below + "LICENSE" or library.startswith("rts-") and name == "LICENSE":
                    licences[library] = t.extractfile(m).read()
                if m.isfile() and re.fullmatch(re.escape(below) + r"[^/]+\.cabal(\.in)?", name):
                    named = re.findall(r"^license:[ \t]*(\S.*?)[ \t]*$", t.extractfile(m).read().decode("utf-8", "replace"), re.M | re.I)
                    require(len(named) == 1 and library not in declared, "%s declares %s" % (library, ", ".join(named) or "no licence"))
                    declared[library] = named[0]
                if m.isfile() and name.startswith(below) and re.search(r"\.(hs|hsc|lhs|c|h|S|cmm|def)$", name) and not ELSEWHERE.search("/" + name):
                    seen.add(library)
                    for comment in inventory.COMMENT.findall(t.extractfile(m).read().decode("utf-8", "replace")):
                        for statement in STATEMENT.findall(comment):
                            if not all(OWN.search(line) for line in statement.splitlines()):
                                said.setdefault(re.sub(r"\s+", " ", re.sub(r"^[\s*|{-]+", "", statement, flags=re.M)).strip(), []).append(name)
    require(set(licences) == set(places), "no licence of: %s" % ", ".join(sorted(set(places) - set(licences))))
    require(set(declared) == set(places), "no declared licence of: %s" % ", ".join(sorted(set(places) - set(declared))))
    require(seen == set(places), "nothing was read of: %s" % ", ".join(sorted(set(places) - seen)))
    return licences, declared, said


def main():
    try:
        require(len(sys.argv) == 2, __doc__)
        require(sha256_file(sys.argv[1]) == pins.GHC_SOURCE[1], "this is not the pinned source of GHC")
        licences, declared, said = collect(sys.argv[1])
        for library, text in licences.items():
            with open(inventory.ghc_text(library), "wb") as f:
                f.write(text)
        head = "Copyright statements in the files of GHC's runtime system and of its libraries that this program depends on, other\nthan those of the University of Glasgow and the GHC team. Found by a search in the source of GHC %s; it may miss\none, and the source is the authority: %s\n\n" % (pins.GHC_VERSION, pins.GHC_SOURCE[0])
        write_text(os.path.join(inventory.TEXTS, "ghc", inventory.NOTICES), head + "".join("%s\n    %s%s\n" % (s, f[0], " and %d more" % (len(f) - 1) if len(f) > 1 else "") for s, f in said.items()))
        for library in sorted(licences):
            print('    "%s": "%s",' % (library, sha256_file(inventory.ghc_text(library))))
        for library in sorted(declared):
            print('    "%s": "%s",' % (library, declared[library]))
    except Refused as e:
        sys.exit("ghc_texts: %s" % e)


if __name__ == "__main__":
    main()
