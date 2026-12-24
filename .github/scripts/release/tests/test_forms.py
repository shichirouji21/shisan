"""The check of the licence names, which must not go by what wrote them."""

import io
import os
import tarfile
import tempfile
import unittest

import forms
import inventory
import lock
import pins
from common import TARGETS, Refused, read_text, write_text

SOURCE, BINARY, NAMES = "* Redistributions of source code must retain the above\n  copyright notice.\n", "* Redistributions in binary\n  form must reproduce it.\n", "* Neither the name of the author nor\n  others may be used to endorse it.\n"
TEXTS = {"BSD-3-Clause": SOURCE + BINARY + NAMES, "BSD-2-Clause": SOURCE + BINARY, "BSD, source and endorse": SOURCE + NAMES, "MIT": "Permission is hereby granted, free of charge, to any\nperson obtaining a copy", "ISC": "Permission to use, copy, modify, and/or distribute this software",
         "LGPL": "GNU LESSER GENERAL PUBLIC LICENSE", "GPL with the runtime exception": "GCC RUNTIME LIBRARY EXCEPTION, GNU General Public License"}


class Form(unittest.TestCase):
    def test_a_form_goes_by_the_conditions_whatever_their_words(self):
        for name, text in TEXTS.items():
            self.assertEqual(forms.form(text), name)
        for words in ("The name of Bas van Dijk and the names of contributors may NOT\n * be used to endorse or promote products", "The names of contributors may not be used to endorse", "Neither name of the copyright holders"):
            self.assertEqual(forms.form(SOURCE + BINARY + words), "BSD-3-Clause")
        self.assertEqual(forms.form(TEXTS["BSD-3-Clause"] + "All advertising materials mentioning features"), "BSD-4-Clause")
        self.assertEqual(forms.form("nothing that is known"), "unknown")

    def test_the_tracked_texts_of_GHC_are_what_the_libraries_declare_or_were_read(self):
        for library, declared in pins.GHC_DECLARED.items():
            name = library.rsplit("-", 1)[0]
            with self.subTest(name):
                self.assertIn(name, forms.GHC_LIBRARIES[declared])
                self.assertEqual(forms.form(read_text(inventory.ghc_text(library))), forms.READ.get(name, forms.SAME.get(declared, declared)))
        self.assertEqual(set(pins.GHC_DECLARED), set(pins.GHC_LIBRARIES))
        self.assertEqual({n.rsplit("-", 1)[0] for n in pins.GHC_DECLARED}, set().union(*forms.GHC_LIBRARIES.values()))
        self.assertEqual({forms.SAME.get(pins.GHC_DECLARED[n], pins.GHC_DECLARED[n]) for n in ("text-2.1.3", "parsec-3.1.18.0", "time-1.12.2")}, {"BSD-2-Clause"})


class Table(unittest.TestCase):
    """A small archive with every library of GHC, everything that was read, and one component of each other kind."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir, self.rows, self.texts = d.name, {}, {}
        for declared, names in forms.GHC_LIBRARIES.items():
            for n in names:
                self.add(n, declared, "ghc/" + n, forms.READ.get(n) or forms.SAME.get(declared, declared))
        for n, found in forms.READ.items():
            if n not in self.rows:
                self.add(n, "BSD3", "haskell/" + n, found)
        self.add("shisan", "MIT", "shisan", "MIT")
        self.add("aeson", "BSD-3-Clause", "haskell/aeson-1", "BSD-3-Clause")
        self.add("gmp", inventory.COPYLEFT, "gmp", "LGPL")
        self.add("gcc-runtime", "GPL-3.0-or-later WITH GCC-exception-3.1", "works/gcc-runtime", "GPL with the runtime exception")
        self.add("hbc", "as rts", "ghc/rts", None)

    def add(self, name, licence, place, text):
        self.rows[name] = [name, "1", licence, "what it is", "licenses/" + place]
        if text:
            self.texts["licenses/%s/LICENSE" % place] = TEXTS[text]

    def check(self):
        for path, text in self.texts.items():
            write_text(os.path.join(self.dir, path), text)
        write_text(os.path.join(self.dir, "licenses/COMPONENTS.tsv"), "\n".join(["component\tversion\tlicence\twhat it is\ttext"] + ["\t".join(r) for r in self.rows.values()]) + "\n")
        forms.check(self.dir)

    def refused(self, says):
        with self.assertRaises(Refused) as e:
            self.check()
        self.assertIn(says, str(e.exception))

    def test_a_table_whose_names_fit(self):
        self.check()

    def test_every_library_of_GHC_has_its_own_name(self):
        for name in ("text", "parsec", "time", "base", "containers"):
            with self.subTest(name):
                self.setUp()
                right = self.rows[name][2]
                self.rows[name][2] = "BSD3" if right != "BSD3" else "BSD-3-Clause"
                self.refused("GHC's library %s is " % name)
                del self.rows[name]
                self.refused("GHC's library %s is missing; it declares %s" % (name, right))

    def test_a_new_library_of_GHC_needs_a_name(self):
        self.add("haskeline", "BSD-3-Clause", "ghc/haskeline", "BSD-3-Clause")
        self.refused("GHC's library haskeline is BSD-3-Clause; it declares something that nobody wrote down")

    def test_a_name_that_its_text_does_not_bear_out_has_to_be_read(self):
        self.add("aeson", "BSD-3-Clause", "haskell/aeson-1", "BSD-2-Clause")
        self.refused("aeson is called BSD-3-Clause, and its text is BSD-2-Clause")
        self.add("aeson", "MIT", "haskell/aeson-1", "BSD-3-Clause")
        self.refused("aeson is called MIT, and its text is BSD-3-Clause")
        self.setUp()
        self.add("zlib", "BSD3", "haskell/zlib", "MIT")
        self.refused("zlib is called BSD3, and its text is MIT")

    def test_a_difference_that_is_gone_is_taken_out(self):
        self.add("zlib", "BSD3", "haskell/zlib", "BSD-3-Clause")
        self.refused("zlib fits its text now; take it out of READ")

    def test_every_row_has_a_text(self):
        for name in ("aeson", "gmp", "gcc-runtime"):
            with self.subTest(name):
                self.setUp()
                self.rows[name][4] = "licenses/nowhere"
                self.refused("%s is called " % name)
        self.setUp()
        self.rows["hbc"][2] = "as base"
        self.refused("hbc is called as base")
        self.setUp()
        self.rows["again"] = self.rows["aeson"]
        self.refused("names a component twice")


class Producer(unittest.TestCase):
    """The real table, written by inventory.py from small stand-ins of every package in the lock and from the tracked texts."""

    def archive(self, path, files):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with tarfile.open(path, "w:gz") as t:
            for name, text in files.items():
                info = tarfile.TarInfo(name)
                info.size = len(text.encode())
                t.addfile(info, io.BytesIO(text.encode()))

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        gmp = "GNU LESSER GENERAL PUBLIC LICENSE, and some more words so that it is long enough for a text"
        self.archive(os.path.join(self.dir, pins.GMP_SOURCE), {"gmp-%s/%s" % (pins.GMP_VERSION, n): gmp for n in ("COPYING", "COPYING.LESSERv3", "COPYINGv2", "COPYINGv3", "README", "AUTHORS")})
        for p in lock.read_lock():
            whole, text = "%s-%s" % (p.name, p.version), TEXTS["BSD-2-Clause" if p.name in forms.READ or p.name == "happy" else "BSD-3-Clause"]
            self.archive(os.path.join(self.dir, "packages", whole + ".tar.gz"), {whole + "/" + p.name + ".cabal": "name: x\nlicense: BSD3\n", whole + "/LICENSE": text})

    def test_every_name_that_it_writes_fits_its_text(self):
        for target in TARGETS:
            with self.subTest(target):
                tree = os.path.join(self.dir, target)
                for path, data in inventory.licence_files(target, "1.0.0", self.dir, TEXTS["MIT"].encode(), "n" * 60, "r" * 60).items():
                    os.makedirs(os.path.dirname(os.path.join(tree, "licenses", path)), exist_ok=True)
                    with open(os.path.join(tree, "licenses", path), "wb") as f:
                        f.write(data)
                forms.check(tree)
                rows = forms.table(tree)
                self.assertEqual([rows[n][1] for n in ("text", "parsec", "time", "publicsuffixlist", "ed448-goldilocks")], ["BSD-2-Clause", "BSD2", "BSD-2-Clause", "BSD3", "MIT"])
                self.assertEqual("libffi" in rows, target.startswith("linux-"))


if __name__ == "__main__":
    unittest.main()
