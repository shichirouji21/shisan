import os
import re
import shutil
import tempfile
import unittest

import build
import controls
import inventory
import package
import pins
import verify
from common import TARGETS, Refused, write_text


class Paths(unittest.TestCase):
    def test_every_root_is_found_whatever_stands_before_it(self):
        for target in TARGETS:
            for name, paths in controls.places(target):
                for path in paths:
                    with self.subTest(path), self.assertRaises(Refused) as e:
                        verify.check_bytes(b"\0" + path.encode() + b"\0", "x", target.split("-")[0])
                    self.assertIn("names a place of a build machine", str(e.exception))

    def test_other_paths_are_not(self):
        for text in ("", "dist/build/Toml/Syntax/Parser.hs", "/shisan/lib/x", "/usr/lib/libSystem.B.dylib", "/etc/ssl/cert.pem", "/usr/local/share/", "~/.config/shisan", "/var/tmp", "/tmp", "/System/Library/Frameworks/x"):
            with self.subTest(text):
                self.assertIsNone(verify.foreign_path(text.encode()))

    def test_a_place_of_the_build_that_the_search_does_not_know_ends_it(self):
        real = [build.WORK["linux"], build.WORK["macos"] + "/tmp", "/root", "/tmp", "/home/runner/work/_temp/downloads", "/Users/runner", "/private/var/folders/a/T", "/var/folders/a/T", "/opt/homebrew/bin",
                "/usr/libexec/gcc/x86_64-alpine-linux-musl/15.2.0", "/Applications/Xcode_16.4.app/Contents/Developer", "/Library/Developer/CommandLineTools/SDKs/MacOSX.sdk"]
        verify.check_places(real)
        for places in (real + ["/srv/agent/work"], ["/data"], [], None, "x", [1], ["relative"]):
            with self.subTest(places), self.assertRaises(Refused):
                verify.check_places(places)

    def test_the_build_names_its_places_and_not_those_of_the_system(self):
        self.assertEqual(build.places_of("/usr/bin", "/bin", "", None, "/x/../y/", "/y"), ["/y"])

    def test_a_path_that_nobody_has_read_is_found_without_being_on_a_list(self):
        for path in ("/var/folders/ab/c0d/T/ghc1_0/ghc_1.o", "/tmp/cc12ab.o", "/tmp/ghc1_0/ghc_2.s", "/mnt/ci/x", "/root/.cabal/x", "/a1/b", "/usr/lib/gcc/x86_64-alpine-linux-musl/15.2.0/crtend.o", "/shisan/other", "/etc/ssl/private/x"):
            for around in (b"\0%s\0", b"x = %s ", b'"%s"', b"file=%s:12"):
                with self.subTest(path=path, around=around):
                    self.assertEqual([p[:len(path)] for p in verify.unknown_paths(around % path.encode(), "linux")], [path])

    def test_the_known_paths_belong_to_their_system(self):
        self.assertEqual(verify.unknown_paths(b"\0/usr/lib/libffi.dylib\0/bin/sh\0/etc/ssl/cert.pem\0", "macos"), [])
        self.assertEqual(verify.unknown_paths(b"\0/usr/lib/libffi.dylib\0/etc/hosts\0", "linux"), ["/usr/lib/libffi.dylib"])
        self.assertEqual(verify.unknown_paths(b"https://api.x.dev/v1/a dist/build/Toml/X.hs ~/.config/shisan/x $HOME/a/b //a/b", "linux"), [])

    def test_the_texts_that_are_written_here_name_none(self):
        for target in TARGETS:
            self.assertIsNone(verify.foreign_path((package.notice("1.0.0", target) + package.relinking()).encode()))


class Layout(unittest.TestCase):
    def test_the_directories_belong_to_the_exact_set(self):
        files = {verify.PROGRAM, package.RECORD} | {"licenses/sources/" + n for n in (pins.GMP_SOURCE, package.SOURCE, package.TOOLING, inventory.SUFFIX_LIST)}
        files |= {"licenses/sources/packages/%s-%s.%s" % (p.name, p.version, end) for p in inventory.lock.read_lock() for end in ("tar.gz", "cabal")}
        with tempfile.TemporaryDirectory() as d:
            for f in files:
                write_text(os.path.join(d, f), "")
                os.chmod(os.path.join(d, f), 0o755 if f == verify.PROGRAM else 0o644)
            verify.check_layout(d)
            verify.check_directories(d)
            for more in ("lib", "bin/.cache", "licenses/works/empty"):
                os.makedirs(os.path.join(d, more))
                with self.subTest(more), self.assertRaises(Refused) as e:
                    verify.check_directories(d)
                self.assertIn(more + "/", str(e.exception))
                shutil.rmtree(os.path.join(d, more if more != "licenses/works/empty" else "licenses/works"))
            verify.check_directories(d)


class Map(unittest.TestCase):
    """The owners of linked files, on small maps in the form of both linkers."""

    MACOS = "# Path: x\n# Object files:\n[  0] linker synthesized\n[  1] /w/dist-program/x/Main.o\n[  2] /w/cabal/store/ghc/tls-2/lib/libHStls-2.a(A.o)\n[  3] /w/ghc/lib/x/libHSbase-4.20.2.0-c1.a(B.o)\n" \
            "[  4] /w/gmp/lib/libgmp.a(add.o)\n[  5] /Applications/Xcode.app/SDKs/MacOSX15.5.sdk/usr/lib/libSystem.tbd\n# Sections:\n[  9] /not/a/file\n"
    PLAN = {"install-plan": [{"id": "tls-2", "pkg-name": "tls", "pkg-version": "2.1.8"}]}

    def observe(self, text):
        return inventory.observe(text, True, "/w", self.PLAN)

    def test_every_file_has_its_owner(self):
        found = self.observe(self.MACOS)
        self.assertEqual({k for k, _n in found}, {"own", "hackage", "ghc", "gmp", "system"})
        inventory.check_observed(found, "macos-arm64", ["tls-2.1.8"], ["base-4.20.2.0"])

    def test_a_file_without_an_owner_ends_it(self):
        for file in ("/opt/lib/libx.a(x.o)", "/w/elsewhere/x.o", "/w/cabal/store/ghc/unknown-1/lib/libHSunknown-1.a(A.o)", "/Applications/Xcode.app/SDKs/MacOSX15.5.sdk/usr/lib/libsqlite3.tbd", "/usr/lib/libz.a"):
            with self.subTest(file), self.assertRaises(Refused):
                self.observe(self.MACOS.replace("# Sections:", "[  7] %s\n# Sections:" % file))

    def test_what_is_not_a_map_is_not_an_empty_one(self):
        for text in ("", "# Object files:\n", "# Object files:\n# Sections:\n", "Linker script and memory map\n"):
            with self.subTest(text), self.assertRaises(Refused):
                self.observe(text)


class Inputs(unittest.TestCase):
    """Every control on the inventory's inputs, on small maps of both linkers, next to a map and a plan that pass. The
    hosted runs do the same with the real ones."""

    HACKAGE = ["%s-%s" % (p.name, p.version) for p in inventory.lock.read_lock() if p.use == "program"]
    MAPS = {"macos-arm64": Map.MACOS,
            "linux-x64": "Archive member included\n\n/w/gmp/lib/libgmp.a(add.o)\n/w/ghc/lib/x/libHSbase-4.20.2.0-c1.a(B.o)\n/w/cabal/store/ghc/tls-2/lib/libHStls-2.a(A.o)\n/w/ghc/lib/x/libCffi.a(c.o)\n/usr/lib/libc.a(d.o)\n"
                         "/usr/lib/gcc/x86_64-alpine-linux-musl/15.2.0/libgcc.a(e.o)\n\nLinker script and memory map\n\nLOAD /w/tmp/ghc1/x.o\nLOAD /w/gmp/lib/libgmp.a\nLOAD /w/ghc/lib/x/libHSbase-4.20.2.0-c1.a\n"
                         "LOAD /w/cabal/store/ghc/tls-2/lib/libHStls-2.a\nLOAD /w/ghc/lib/x/libCffi.a\nLOAD /usr/lib/libc.a\nLOAD /usr/lib/gcc/x86_64-alpine-linux-musl/15.2.0/libgcc.a\nLOAD /opt/only/offered.a\n"}

    def plan(self):
        split = lambda n: dict(zip(("pkg-name", "pkg-version"), n.rsplit("-", 1)))
        parts = [dict(split(p), type="configured", id="tls-2" if p.startswith("tls-") else p, depends=[]) for p in self.HACKAGE] + [dict(split(l), type="pre-existing", id=l, depends=[]) for l in pins.GHC_LIBRARIES]
        return {"install-plan": parts + [{"type": "configured", "id": "exe", "pkg-name": "shisan", "pkg-version": "1.0.0", "component-name": "exe:shisan", "depends": [p["id"] for p in parts]}]}

    def test_each_is_refused_for_its_reason_and_the_good_inputs_pass(self):
        for target, text in self.MAPS.items():
            plan = self.plan()
            controls.linked(lambda t, _m, h, g: (t, h, g))(target, text, "/w", plan, self.HACKAGE)
            inventory.lock.check_program(plan, inventory.lock.read_lock(), pins.GHC_LIBRARIES)
            for name, look, reason in controls.INPUTS:
                with self.subTest(target=target, control=name):
                    self.assertEqual(controls.refused(name, reason, lambda: look(target, text, "/w", plan, self.HACKAGE)), name)


class Tables(unittest.TestCase):
    def test_every_work_is_required_and_every_requirement_is_a_component(self):
        for target in TARGETS:
            system = target.split("-")[0]
            works = {n for n, _v, _l, _w, _t, on in inventory.WORKS if on in ("all", system)} | ({"gcc-runtime"} if system == "linux" else set())
            required = dict(verify.REQUIRED, **(verify.REQUIRED_ON_LINUX if system == "linux" else {}))
            self.assertEqual({p.split("/")[1] for p in required if p.startswith("works/")}, works)

    def test_every_stated_origin_is_in_a_package_or_library_that_is_there(self):
        there = {"haskell/%s-%s" % (p.name, p.version) for p in inventory.lock.read_lock() if p.use == "program"} | {"ghc/" + l for l in pins.GHC_LIBRARIES}
        for name, _said, place in inventory.STATED:
            self.assertIn(place, there, name)

    def test_the_works_that_name_a_package_name_its_locked_version(self):
        there = {"%s-%s" % (p.name, p.version) for p in inventory.lock.read_lock()} | set(pins.GHC_LIBRARIES) | {"ghc-" + pins.GHC_VERSION, "libffi-3.4.6"}
        for name, version, *_rest in inventory.WORKS:
            found = re.fullmatch(r"in (\S+)", version)
            self.assertTrue(not found or found.group(1) in there, "%s: %s" % (name, version))

    def test_the_names_of_the_controls_are_unique(self):
        for target in TARGETS:
            self.assertEqual(len(set(controls.names(target))), len(controls.names(target)))


if __name__ == "__main__":
    unittest.main()
