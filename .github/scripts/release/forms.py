"""Holds the licence names in a finished COMPONENTS.tsv against the texts beside them. It reads an archive's files alone and
shares nothing with inventory.py, which writes the table: a name that is wrong there is wrong for verify.py's comparison as
well, because that writes the table again with the same code.

A name is what the project declares, so it can differ from the text. Each such difference was read and is in READ. A new
one, or one that is gone, ends the check."""

import glob
import os
import re

from common import read_text, require

# What the conditions of a text say, whatever is around them. The words vary: "The name of N may NOT be used to endorse".
MARKS = {
    "source": r"redistributions? of source code", "binary": r"redistributions? in binary form", "endorse": r"neither (the )?names?\b|\bused to endorse", "advertise": r"advertising materials mentioning",
    "mit": r"permission is hereby granted, free of charge, to any person obtaining", "isc": r"permission to use, copy, modify,? (and/or|and) distribute this software", "zlib": r"altered source versions must be plainly marked",
    "unicode": r"unicode license v3", "ncsa": r"university of illinois/ncsa|llvm release license", "mpl": r"mozilla public license", "cc0": r"cc0 1\.0 universal", "exception": r"gcc runtime library exception",
    "lgpl": r"gnu lesser general public license", "gpl": r"gnu general public license", "public": r"public domain|no copyright is claimed",
}
ORDER = (("unicode", "Unicode-3.0"), ("ncsa", "NCSA"), ("mit", "MIT"), ("isc", "ISC"), ("zlib", "Zlib"), ("mpl", "MPL-2.0"), ("cc0", "CC0-1.0"), ("exception", "GPL with the runtime exception"), ("lgpl", "LGPL"), ("gpl", "GPL"), ("public", "public domain"))
# Names for one form.
SAME = {"BSD3": "BSD-3-Clause", "BSD2": "BSD-2-Clause", "BSD-4-Clause-UC": "BSD-4-Clause", "GPL-3.0-or-later WITH GCC-exception-3.1": "GPL with the runtime exception", "LGPL-3.0-or-later or GPL-2.0-or-later": "LGPL"}
# What GHC's libraries declare, written down here a second time and not taken from pins.py.
GHC_LIBRARIES = {
    "BSD2": {"parsec"}, "BSD-2-Clause": {"text", "time"},
    "BSD3": {"array", "containers", "deepseq", "exceptions", "ghc-bignum", "ghc-boot-th", "integer-gmp", "pretty", "stm", "template-haskell", "transformers", "unix"},
    "BSD-3-Clause": {"base", "binary", "bytestring", "directory", "filepath", "ghc-internal", "ghc-prim", "mtl", "os-string", "process", "rts"},
}
# Declared names that the text does not bear out, each read: {component: form of the text}.
READ = {
    **{name: "BSD-2-Clause" for name in ("bifunctors", "comonad", "distributive", "half", "zlib", "publicsuffixlist")},
    # Its text asks for the notice in source code and forbids endorsement, and says nothing of binary form.
    "time": "BSD, source and endorse",
}
# Terms by reference or by choice, where the text is that of the first.
CHOICE = {"CC0-1.0 or Apache-2.0": "CC0-1.0", "CC0-1.0 or OpenSSL or Apache-2.0": "CC0-1.0", "MIT or public domain": "BSD-3-Clause"}


def form(text):
    """What a text is by its conditions."""
    plain = re.sub(r"\s+", " ", re.sub(r"(?m)^[\s*#/;-]+", " ", text.lower()))
    marks = {mark for mark, words in MARKS.items() if re.search(words, plain)}
    if "ncsa" not in marks and marks & {"source", "binary"}:
        if {"source", "binary"} <= marks:
            return "BSD-4-Clause" if "advertise" in marks else "BSD-3-Clause" if "endorse" in marks else "BSD-2-Clause"
        return "BSD, " + " and ".join(m for m in ("source", "binary", "endorse") if m in marks)
    return next((name for mark, name in ORDER if mark in marks), "unknown")


def table(tree):
    """The rows of COMPONENTS.tsv: {component: (version, licence, place)}."""
    lines = read_text(os.path.join(tree, "licenses/COMPONENTS.tsv")).splitlines()
    require(lines and lines[0].split("\t") == ["component", "version", "licence", "what it is", "text"], "COMPONENTS.tsv has another head")
    rows = [line.split("\t") for line in lines[1:]]
    require(all(len(r) == 5 and all(r) for r in rows), "COMPONENTS.tsv has a row with a gap")
    require(len({r[0] for r in rows}) == len(rows), "COMPONENTS.tsv names a component twice")
    return {r[0]: (r[1], r[2], r[4]) for r in rows}


def check(tree):
    """Every name in the table fits the text beside it, or the difference was read; GHC's libraries have their own names."""
    rows, wrong, differ = table(tree), [], set()
    declared = {name: licence for licence, names in GHC_LIBRARIES.items() for name in names}
    held = {name: licence for name, (_version, licence, place) in rows.items() if place.startswith("licenses/ghc/") and not licence.startswith("as ")}
    for name in sorted(set(declared) | set(held)):
        if declared.get(name) != held.get(name):
            wrong.append("GHC's library %s is %s; it declares %s" % (name, held.get(name, "missing"), declared.get(name, "something that nobody wrote down")))
    for name, (_version, licence, place) in rows.items():
        files = [f for f in sorted(glob.glob(os.path.join(glob.escape(os.path.join(tree, place)), "*"))) if os.path.isfile(f) and os.path.basename(f) != "NOTICES-IN-SOURCE.txt"]
        found = set()
        for f in files:
            with open(f, encoding="utf-8", errors="replace") as text:
                found.add(form(text.read()))
        if licence.startswith("as "):
            fine = bool(files) and licence == "as " + os.path.basename(place)
        elif name in ("gmp", "happy-and-alex-templates", "gcc-runtime"):
            # Several texts: every one that the name speaks of is there.
            fine = {"gmp": {"LGPL"}, "happy-and-alex-templates": {"BSD-2-Clause", "BSD-3-Clause"}, "gcc-runtime": {"GPL with the runtime exception"}}[name] <= found
        else:
            wanted = CHOICE.get(licence) or SAME.get(licence, licence)
            if len(found) == 1 and found != {wanted} and READ.get(name) in found:
                differ.add(name)
                fine = True
            else:
                fine = found == {wanted}
        if not fine:
            wrong.append("%s is called %s, and its text is %s" % (name, licence, ", ".join(sorted(found)) or "missing"))
    wrong += ["%s fits its text now; take it out of READ" % name for name in sorted(set(READ) - differ)]
    require(not wrong, "COMPONENTS.tsv: %s" % "; ".join(wrong[:6]))
