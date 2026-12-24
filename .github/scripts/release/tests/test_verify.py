import os
import re
import shutil
import tempfile
import unittest
from unittest import mock

import build
import controls
import forms
import inventory
import package
import pins
import verify
from common import TARGETS, Refused, write_text


class Paths(unittest.TestCase):
    def test_every_written_place_is_found_whatever_stands_before_it(self):
        for target in TARGETS:
            for _name, paths in controls.places(target):
                for path in paths:
                    with self.subTest(path), self.assertRaises(Refused) as e:
                        verify.check_bytes(b"\0" + path.encode() + b"\0", "x", target.split("-")[0])
                    self.assertIn("names a place of a build machine", str(e.exception))

    def test_every_root_is_needed_by_a_written_place(self):
        """The places are written down apart from the search. A root that none of them needs could go without a test noticing."""
        written = [p + "/x" for places in controls.BUILT_AT.values() for p in places]
        for root in verify.ROOTS:
            with self.subTest(root):
                self.assertTrue([p for p in written if [r for r in verify.ROOTS if r in p] == [root]])

    def test_other_paths_are_not(self):
        for text in ("", "dist/build/Toml/Syntax/Parser.hs", "/shisan/lib/x", "/usr/lib/libSystem.B.dylib", "/etc/ssl/cert.pem", "/usr/local/share/", "~/.config/shisan", "/var/tmp", "/tmp", "/System/Library/Frameworks/x"):
            with self.subTest(text):
                self.assertIsNone(verify.foreign_path(text.encode()))

    def test_the_controls_of_the_places_need_a_search_that_works(self):
        """They run in the check of every archive. A search that lets one written place through ends them."""
        with tempfile.TemporaryDirectory() as d:
            write_text(os.path.join(d, verify.PROGRAM), "the end of a program")
            for target in TARGETS:
                self.assertEqual(controls.run_places(d, target), [n for n, _p in controls.places(target)])
                needed = [r for r in verify.ROOTS if [p for p in controls.BUILT_AT[target.split("-")[0]] if [x for x in verify.ROOTS if x in p + "/x"] == [r]]]
                self.assertGreater(len(needed), 8)
                for root in needed:
                    with self.subTest(target=target, root=root), mock.patch.object(verify, "ROOTS", tuple(r for r in verify.ROOTS if r != root)), self.assertRaises(Refused):
                        controls.run_places(d, target)
                with mock.patch.object(verify, "ROOTS", verify.ROOTS + ("/dev/null",)), self.assertRaises(Refused) as e:
                    controls.run_places(d, target)
                self.assertIn("/dev/null", str(e.exception))

    def test_the_controls_of_the_places_run_with_the_others(self):
        with tempfile.TemporaryDirectory() as d:
            for name in (verify.PROGRAM, "plan.json", "shisan.map"):
                write_text(os.path.join(d, name), "{}")
            nothing = dict(planted=lambda _t: [], ARCHIVES=(), INPUTS=(), linked=lambda _c: lambda *_a: None, run_forgotten=lambda *_a: [], forgotten=lambda _t: [])
            run = lambda: controls.run_controls(d, "", d, d, d, "linux-x64", lambda _tree: None)
            with mock.patch.multiple(controls, **nothing), mock.patch.object(controls.lock, "check_program"):
                self.assertEqual(run(), [n for n, _p in controls.places("linux-x64")])
                with mock.patch.object(verify, "foreign_path", lambda _data: None), self.assertRaises(Refused):
                    run()

    def record(self, target, **changed):
        """The places of a hosted build, as build.py and package.py write them."""
        macos = target.startswith("macos-")
        home, work = ("/Users/runner", "/private/tmp/shisan-release-build") if macos else ("/home/runner", "/shisan-release-build")
        both = lambda p: [p, p]
        found = {"build " + n: both(work + "/" + n) for n in ("home", "temporary", "settings", "tools")}
        found.update({"build " + n: both(home + "/work/_temp/" + n) for n in ("scripts", "downloads", "source", "output")})
        found.update({"host " + n: both(home + "/work/x/" + n) for n in ("checkout", "scripts", "downloads", "build", "archives")})
        temporary = ["/var/folders/a/T", "/private/var/folders/a/T"] if macos else both("/tmp")
        found.update({"build work": both(work), "starter home": both(home if macos else "/root"), "starter temporary": temporary, "host home": both(home), "host temporary": temporary, "runner RUNNER_TEMP": both(home + "/work/_temp")})
        xcode = "/Applications/Xcode_16.4.app/Contents/Developer"
        found.update({"compiler developer": both(xcode), "compiler sdk": both(xcode + "/SDKs/MacOSX15.5.sdk"), "compiler clang": both(xcode + "/usr/lib/clang/17")} if macos
                     else {"compiler cc1": both("/usr/libexec/gcc/x86_64-alpine-linux-musl/15.2.0"), "compiler gcc": both("/usr/lib/gcc/x86_64-alpine-linux-musl/15.2.0")})
        return dict(found, **changed)

    def test_the_record_of_a_hosted_build_is_whole_and_known_to_the_search(self):
        for target in TARGETS:
            names = verify.check_places(self.record(target), target)
            self.assertEqual(names, sorted(self.record(target)))

    def test_a_record_without_one_kind_of_place_is_refused(self):
        for target in TARGETS:
            for name in verify.RECORDED["all"] | verify.RECORDED[target.split("-")[0]]:
                with self.subTest(target=target, name=name), self.assertRaises(Refused) as e:
                    verify.check_places({n: p for n, p in self.record(target).items() if n != name}, target)
                self.assertIn("does not say its places: " + name, str(e.exception))

    def test_a_record_that_does_not_say_what_a_place_links_to_is_refused(self):
        for bad in ("/home/runner", ["/home/runner"], ["/home/runner", None], ["/home/runner", ""], ["/home/runner", "work"], ["/home/x/../y", "/home/y"], [], None):
            with self.subTest(bad), self.assertRaises(Refused) as e:
                verify.check_places(self.record("linux-x64", **{"host home": bad}), "linux-x64")
            self.assertIn("what they link to: host home", str(e.exception))

    def test_a_place_that_the_search_does_not_know_ends_it(self):
        for both, missed in ((["/srv/agent/work", "/srv/agent/work"], "/srv/agent/work"), (["/home/runner/link", "/data/real"], "/data/real"), (["/build", "/build"], "/build")):
            with self.subTest(both), self.assertRaises(Refused) as e:
                verify.check_places(self.record("linux-x64", **{"host build": both}), "linux-x64")
            self.assertIn("does not know: " + missed, str(e.exception))
        for bad in (None, [], ["/tmp"], "x", {}, dict(self.record("linux-x64"), more=["/tmp", "/tmp"])):
            with self.subTest(bad), self.assertRaises(Refused):
                verify.check_places(bad, "linux-x64")

    def test_a_directory_of_every_machine_is_a_home_or_a_temporary_directory_and_nothing_else(self):
        """Such a directory is not searched for, so a compiler or a checkout in it would be found by nobody."""
        for target in TARGETS:
            kinds = verify.RECORDED["all"] | verify.RECORDED[target.split("-")[0]] | {"runner " + n for n in build.RUNNER}
            for name in sorted(kinds):
                for place in ("/", "/bin", "/sbin", "/usr/sbin", "/usr/lib", "/tmp", "/private/tmp", "/var/tmp"):
                    side, kind = name.split(" ")
                    can_be = side in ("starter", "host") and place in {"home": ("/",), "temporary": ("/tmp", "/private/tmp", "/var/tmp")}.get(kind, ())
                    for both in ([place, place], ["/home/x", place]):
                        with self.subTest(target=target, name=name, both=both):
                            record = self.record(target, **{name: both})
                            if can_be:
                                verify.check_places(record, target)
                            else:
                                self.assertRaises(Refused, verify.check_places, record, target)
        for place in ("/", "/usr/lib", "/tmp"):
            with self.subTest(place), self.assertRaises(Refused):
                verify.check_places({name: [place, place] for name in self.record("linux-x64")}, "linux-x64")

    def test_the_build_ran_in_its_own_directory(self):
        for target in TARGETS:
            own = build.WORK[target.split("-")[0]]
            for both in (["/home/runner/other"] * 2, ["/usr/lib/x"] * 2, [build.WORK["linux" if target.startswith("macos-") else "macos"]] * 2, [own + "/x"] * 2, [own, "/home/runner/other"], ["/home/runner/link", own]):
                with self.subTest(target=target, both=both), self.assertRaises(Refused) as e:
                    verify.check_places(self.record(target, **{"build work": both}), target)
                self.assertIn("the build did not run in " + build.WORK[target.split("-")[0]], str(e.exception))

    def test_the_record_that_the_scripts_write_is_the_one_that_is_asked_for(self):
        """Build.places with the answers of the tools, and places_here; and a link is recorded with what it leads to."""
        said = {"xcrun": "/Library/Developer/CommandLineTools/SDKs/MacOSX.sdk\n", "xcode-select": "/Library/Developer/CommandLineTools\n", "/usr/bin/clang": "/Library/Developer/CommandLineTools/usr/lib/clang/21\n"}
        with tempfile.TemporaryDirectory() as d:
            real, link = os.path.join(os.path.realpath(d), "real"), os.path.join(os.path.realpath(d), "link")
            os.mkdir(real)
            os.symlink(real, link)
            self.assertEqual(build.place(link), [link, real])
            for target in TARGETS:
                b = build.Build(target, link, build.WORK[target.split("-")[0]], 1)
                b.run = lambda *argv, **_more: said[argv[0]] if argv[0] in said else "/usr/libexec/gcc/x86_64-alpine-linux-musl/15.2.0/cc1\n" if "cc1" in argv[1] else "install: /usr/lib/gcc/x86_64-alpine-linux-musl/15.2.0/\nprograms: x\n"
                with mock.patch.dict(os.environ, {"RUNNER_TEMP": link}):
                    record = dict(b.places(link + "/s", link + "/o"), **package.places_here(link, link, link, link))
                verify.check_place_names(record, target)
                self.assertEqual((record["build downloads"], record["host checkout"], record["runner RUNNER_TEMP"]), ([link, real],) * 3)
                b.run = lambda *_argv, **_more: "\n"
                with self.assertRaises(Refused):
                    b.places(link, link)

    def test_a_directory_and_a_place_in_the_record_are_refused_by_the_whole_check(self):
        """check_tree with everything else taken as passed: these two are its own."""
        with tempfile.TemporaryDirectory() as d:
            write_text(os.path.join(d, verify.PROGRAM), "program")
            write_text(os.path.join(d, package.RECORD), "{}")
            passed = {n: mock.DEFAULT for n in ("check_layout", "check_program", "check_sources", "check_licences", "check_required", "check_info", "check_signatures")}
            with mock.patch.multiple(verify, **passed), mock.patch.object(build, "check_tools"), mock.patch.object(forms, "check") as names:
                whole = lambda: verify.check_tree(d, "linux-x64", "1.0.0", "candidate", "a", "b", "c")
                whole()
                names.assert_called_once_with(d)
                names.side_effect = Refused("a wrong name")
                self.assertRaises(Refused, whole)
                names.side_effect = None
                os.mkdir(os.path.join(d, "lib"))
                with self.assertRaises(Refused) as e:
                    whole()
                self.assertIn("not expected in the archive: lib/", str(e.exception))
                os.rmdir(os.path.join(d, "lib"))
                for place in (verify.PROGRAM, package.RECORD):
                    write_text(os.path.join(d, place), "x -I/home/runner/work")
                    with self.subTest(place), self.assertRaises(Refused) as e:
                        whole()
                    self.assertIn(place + " names a place of a build machine: /home", str(e.exception))
                    write_text(os.path.join(d, place), "{}")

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

    def test_an_owner_that_the_table_does_not_list_for_the_target_is_refused(self):
        """GHC's own copy of libffi has a row for Linux only; on macOS the program uses the system's."""
        look = lambda found, target: inventory.check_observed(found, target, ["tls-2.1.8"], ["base-4.20.2.0"])
        macos, linux = {("hackage", "tls-2.1.8"), ("ghc", "base-4.20.2.0"), ("gmp", "gmp-6.3.0"), ("own", "shisan")}, {("libffi", "libffi"), ("musl", "musl"), ("gcc", "gcc")}
        system = {("system", "libSystem.tbd")}
        look(macos | system, "macos-arm64")
        look(macos | linux, "linux-x64")
        for found, target, says in [(macos | system | {o}, "macos-arm64", "%s (%s)" % (o[1], o[0])) for o in sorted(linux)] + [(macos | linux | system, "linux-arm64", "libSystem.tbd (system)")]:
            with self.subTest(target=target, says=says), self.assertRaises(Refused) as e:
                look(found, target)
            self.assertIn("linked, but not listed for %s: %s" % (target, says), str(e.exception))
        with self.assertRaises(Refused):
            look(self.observe(self.MACOS.replace("# Sections:", "[  7] /w/ghc/lib/aarch64-osx-ghc-9.10.3/rts-1.0.2/libCffi.a(closures.o)\n# Sections:")), "macos-arm64")

    def test_an_archive_that_only_the_memory_map_names_was_linked(self):
        """GNU ld lists a member at the start of a line when something asked for it, and not when a whole archive is taken."""
        linux, offered = Inputs.MAPS["linux-x64"], "\nLOAD /opt/lib/libstrange.a\n"
        before = inventory.linked_files(linux, False)
        self.assertEqual(inventory.linked_files(linux + offered, False), before)
        for named in (" .text          0x0000000000401000       0x2a /opt/lib/libstrange.a(strange.o)\n", "/opt/lib/libstrange.a(strange.o)\n                              /w/x.o (f)\n"):
            with self.subTest(named):
                self.assertEqual(inventory.linked_files(linux + offered + named, False) - before, {"/opt/lib/libstrange.a"})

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

    def test_a_required_notice_has_to_be_there_with_its_words(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.multiple(verify, REQUIRED={"one": ("some words",)}, REQUIRED_ON_LINUX={"two": ("others",)}), mock.patch.object(verify.lock, "read_lock", lambda: []):
            def refused(says, target="linux-x64"):
                with self.assertRaises(Refused) as e:
                    verify.check_required(d, target)
                self.assertIn(says, str(e.exception))
            refused("required, and not there: licenses/one")
            write_text(os.path.join(d, "licenses/one"), "some\n   words here")
            verify.check_required(d, "macos-arm64")
            refused("required, and not there: licenses/two")
            write_text(os.path.join(d, "licenses/two"), "something else")
            refused("licenses/two does not have the words ['others']")
            write_text(os.path.join(d, "licenses/two"), "and others")
            verify.check_required(d, "linux-x64")

    def test_every_stated_origin_is_in_a_package_or_library_that_is_there(self):
        there = {"haskell/%s-%s" % (p.name, p.version) for p in inventory.lock.read_lock() if p.use == "program"} | {"ghc/" + l for l in pins.GHC_LIBRARIES} | {"works/" + n for n, _v, _l, _w, _t, on in inventory.WORKS if on == "all"}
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
