"""Nothing that was not compared is unpacked or run. The program here leaves a mark when it runs."""

import argparse
import datetime
import json
import os
import shutil
import signal
import sys
import tempfile
import time
import unittest
from unittest import mock

import archive
import binary
import collect
import documented
import package
import published
import verify
from common import TARGETS, Refused, host_target, read_text, sha256_bytes, sha256_file, write_text
from test_published import HELD

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../../..")
TAG, VERSION, REPO = "v1.0.0", "1.0.0", "o/rehearsal"
PROGRAM = '#!/bin/sh\n[ "$1" = --version ] || exit 9\necho x >> "$HOME/ran"\necho "shisan 1.0.0"\n'


class Case(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = os.path.realpath(d.name)
        self.name = package.asset_name(TAG, host_target())
        self.kept = self.release("kept", PROGRAM)
        self.program = sha256_bytes(PROGRAM.encode())
        self.source = self.release("served", PROGRAM)
        # The program here is a script; it is taken for one of this system.
        self.kind = host_target().split("-")
        read = lambda _path: binary.Program(self.kind[0], self.kind[1], (), True, None, (), ())
        for patch in (mock.patch.object(verify, "check_program", lambda *_: None), mock.patch.object(binary, "read_program", read), mock.patch.object(published.Install, "try_out", lambda *_, **__: None)):
            patch.start()
            self.addCleanup(patch.stop)
        self.tools = os.path.join(self.dir, "tools")
        os.mkdir(self.tools)
        a = argparse.Namespace(repo=REPO, tag=TAG, source=self.dir, manifest=self.kept, tools=self.tools, evidence=self.dir)
        os.mkdir(os.path.join(self.dir, "scratch"))
        self.install = published.Install(a, os.path.join(self.dir, "scratch"), {"published_at": "2026-12-23T00:00:00Z"}, lambda *_: None)
        self.blocks = ["version=1.0.0\n: curl ; cp '%s'/* .\ndirectory=$HOME/.local/opt/shisan-$version\n" % os.path.join(self.dir, "served"),
                       'mkdir -p "$HOME/.local/opt" && mkdir "$directory" && tar -xzf %s -C "$directory"\n' % self.name,
                       'mkdir -p "$HOME/.local/bin" && ln -s "$directory/bin/shisan" "$HOME/.local/bin/shisan"\n', '"$HOME/.local/bin/shisan" --version\n']
        self.install.documented = lambda _where: list(self.blocks)

    def release(self, directory, program, also=""):
        """The files of a release, which agree with each other; returns the checksum of SHA256SUMS."""
        base, tree = os.path.join(self.dir, directory), os.path.join(self.dir, "tree")
        shutil.rmtree(base, ignore_errors=True)
        shutil.rmtree(tree, ignore_errors=True)
        os.makedirs(base)
        write_text(os.path.join(tree, verify.PROGRAM), program)
        write_text(os.path.join(tree, "licenses/NOTICE.md"), "notice" + also)
        os.chmod(os.path.join(tree, verify.PROGRAM), 0o755)
        digests = {}
        for target in TARGETS:
            name = package.asset_name(TAG, target)
            path = os.path.join(base, name)
            if name == self.name:
                archive.pack(tree, path)
            else:
                write_text(path, target)
            digests[name] = sha256_file(path)
        write_text(os.path.join(base, "SHA256SUMS"), collect.manifest(digests))
        return sha256_file(os.path.join(base, "SHA256SUMS"))

    def ran(self):
        return [os.path.join(d, f) for d, _b, files in os.walk(self.install.scratch) for f in files if f == "ran"]

    def unpacked(self):
        return [d for d, _b, _f in os.walk(self.install.scratch) if d.endswith(("/opt/shisan-1.0.0", "/trusted"))]

    def refused(self, says, action, unpacked=None):
        with self.assertRaises(Refused) as e:
            action()
        self.assertIn(says, str(e.exception))
        self.assertEqual(self.ran(), [], "something ran before it was compared")
        if unpacked is not None:
            self.assertEqual(len(self.unpacked()), unpacked)


class ByHand(Case):
    def test_a_good_release(self):
        result = self.install.by_hand()
        self.assertEqual((result["state"], len(self.ran())), ("passed", 1))
        self.assertEqual(result["installed"], {"selected": self.name, "for": host_target(), "program": self.program})

    def test_a_program_for_another_system_does_not_run(self):
        self.kind = ["linux", "x64"] if host_target() != "linux-x64" else ["linux", "arm64"]
        self.refused("the installed program is not that of the archive for " + host_target(), self.install.by_hand)

    def guide(self):
        """The commands of docs/installation.md at this commit, with a curl that copies what the release would serve."""
        blocks = documented.commands(read_text(os.path.join(ROOT, documented.BY_HAND[0])), documented.BY_HAND[1])
        curl = 'curl() { [ "$1" = -fLO ] && case $2 in https://github.com/%s/releases/download/%s/*) cp "%s/${2##*/}" .;; *) return 22;; esac; }\n' % (documented.REPOSITORY, TAG, os.path.join(self.dir, "served"))
        return [curl + blocks[0]] + blocks[1:]

    def test_the_guide_itself(self):
        self.blocks = self.guide()
        self.assertEqual((self.install.by_hand()["state"], len(self.ran())), ("passed", 1))

    def test_the_guide_stops_at_another_archive_and_at_an_existing_directory(self):
        self.blocks = self.guide()
        with open(os.path.join(self.dir, "served", self.name), "ab") as f:
            f.write(b"x")
        self.refused("the documented commands ended with status 1", self.install.by_hand, unpacked=0)
        self.setUp()
        self.blocks = self.guide()
        self.blocks[1] = 'mkdir -p "$directory"\n' + self.blocks[1]
        self.refused("the documented commands ended with status 1", self.install.by_hand)

    def test_files_that_agree_with_each_other_but_are_not_the_kept_ones(self):
        self.assertNotEqual(self.release("served", PROGRAM, also=" changed"), self.kept)
        self.refused("SHA256SUMS downloads as another file than the kept one", self.install.by_hand, unpacked=0)

    def test_an_archive_that_is_not_what_the_kept_checksums_say(self):
        with open(os.path.join(self.dir, "served", self.name), "ab") as f:
            f.write(b"x")
        self.refused("downloads as another file than the kept checksums say", self.install.by_hand, unpacked=0)

    def test_an_installation_that_is_not_the_archive(self):
        self.blocks[1] = self.blocks[1].rstrip("\n") + ' && echo "# more" >> "$directory/bin/shisan"\n'
        self.refused("installed something else than the archive: bin/shisan", self.install.by_hand)
        self.setUp()
        self.blocks[1] = self.blocks[1].rstrip("\n") + ' && mkdir "$directory/lib"\n'
        self.refused("installed something else than the archive: lib/", self.install.by_hand)

    def test_a_link_to_something_else(self):
        self.blocks[2] = 'mkdir -p "$HOME/.local/bin" && ln -s /bin/echo "$HOME/.local/bin/shisan"\n'
        self.refused("the guide links", self.install.by_hand)

    def test_a_block_that_breaks_in_the_middle(self):
        for number, block in ((0, "version=1.0.0\n: curl ; false && true\n"), (1, "false && tar x\n"), (2, "false | true; false\n")):
            with self.subTest(number):
                self.setUp()
                self.blocks[number] = block
                self.refused("the documented commands ended with status 1", self.install.by_hand)

    def test_a_guide_that_runs_the_program_too_early(self):
        for number, block in ((0, self.blocks[0] + '"$directory/bin/shisan"\n'), (1, self.blocks[1] + '"$directory/bin/shisan" --version\n')):
            with self.subTest(number):
                self.setUp()
                self.blocks[number] = block
                self.refused("", self.install.by_hand, unpacked=0)
        self.setUp()
        self.blocks = self.blocks[:1] + ["".join(self.blocks[1:])]
        self.refused("in 2 blocks, not in four", self.install.by_hand, unpacked=0)

    def test_nothing_of_this_process_reaches_a_block(self):
        with mock.patch.dict(os.environ, {"SHISAN_TEST_LEAK": "x"}):
            self.blocks[0] += 'test -z "$SHISAN_TEST_LEAK"\n'
            self.install.by_hand()


class Mise(Case):
    """A mise that says what the test tells it to."""

    def setUp(self):
        super().setUp()
        self.install.trusted = published.contents(os.path.join(self.dir, "tree"))
        self.home = self.install.fresh("mise")
        self.place = os.path.join(self.home, "installs/shisan/1.0.0")
        shutil.copytree(os.path.join(self.dir, "tree"), self.place)
        # Its own note lies beside the versions, as the real mise puts it.
        write_text(os.path.join(self.home, "installs/shisan/.mise.backend.toml"), "its own note\n")
        self.says()

    def says(self, version=VERSION, tool="github:o/rehearsal[api_url=x]", ls=0, which=0, found=None, place=None, installed=True):
        listed = json.dumps({tool: [{"version": version, "install_path": place or self.place, "installed": installed}]})
        script = "#!/bin/sh\ncase $1 in\nls) echo '%s'; exit %d;;\nwhich) echo '%s'; exit %d;;\nesac\nexit 9\n" % (listed, ls, found or os.path.join(self.place, verify.PROGRAM), which)
        write_text(os.path.join(self.tools, "mise"), script)
        os.chmod(os.path.join(self.tools, "mise"), 0o755)

    def lately(self):
        """The time of a publication an hour ago."""
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 3600))

    def words(self, *names):
        """What mise prints when it has installed something."""
        return "mise by @jdx \u2013 installing 1 tool\n" + "".join("mise \u2713 github:o/rehearsal@1.0.0  1.3s  %s\n" % n for n in names or [self.name]) + "mise installed 1 tool in 1.3s\n"

    def go(self, *names, output=None):
        return self.install.installed_by_mise(self.home, "mise", self.words(*names) if output is None else output)

    def test_a_good_installation(self):
        self.assertEqual(self.go(), {"selected": self.name, "for": host_target(), "program": self.program})
        self.assertEqual(len(self.ran()), 1)

    def test_a_substituted_installation_with_the_right_version_does_not_run(self):
        write_text(os.path.join(self.place, verify.PROGRAM), PROGRAM + "# another one\n")
        os.chmod(os.path.join(self.place, verify.PROGRAM), 0o755)
        self.refused("installed something else than the archive: bin/shisan", self.go)

    def test_another_file_or_none_that_is_named_does_not_run(self):
        other = next(package.asset_name(TAG, x) for x in TARGETS if package.asset_name(TAG, x) != self.name)
        for names, output in (((other,), None), ((self.name, other), None), ((), "mise installed 1 tool\n"), ((), self.words("my" + self.name)), ((), self.words(self.name + ".sig"))):
            with self.subTest(names=names, output=output):
                self.refused("mise selected ", lambda: self.go(*names, output=output))

    def test_an_installed_program_for_another_cpu_does_not_run(self):
        self.kind = [self.kind[0], "x64" if self.kind[1] == "arm64" else "arm64"]
        self.refused("the installed program is not that of the archive for " + host_target(), self.go)

    def test_a_file_more_or_less(self):
        write_text(os.path.join(self.place, "bin/more"), "x")
        self.refused("something else than the archive: bin/more", self.go)
        os.remove(os.path.join(self.place, "bin/more"))
        os.remove(os.path.join(self.place, "licenses/NOTICE.md"))
        self.refused("something else than the archive: licenses/NOTICE.md", self.go)

    def test_a_hidden_file_or_one_with_the_clients_name_is_a_file_more(self):
        for more in (".mise.d/bin/payload", ".mise.backend", ".mise", "bin/.mise.x", ".hidden"):
            with self.subTest(more):
                self.setUp()
                write_text(os.path.join(self.place, more), "#!/bin/sh\n")
                os.chmod(os.path.join(self.place, more), 0o755)
                self.refused("something else than the archive: " + more.split("/")[0], self.go)
        self.setUp()
        os.mkdir(os.path.join(self.place, ".mise.d"))
        self.refused("something else than the archive: .mise.d/", self.go)

    def test_a_question_that_fails_with_a_plausible_answer(self):
        self.says(ls=1)
        self.refused("mise ls --json ended with status 1", self.go)
        self.says(which=1)
        self.refused("mise which shisan ended with status 1", self.go)

    def test_other_answers(self):
        for how, says in ((dict(version="0.9.0"), "mise chose the release 0.9.0"), (dict(tool="github:o/other"), "mise installed github:o/other"), (dict(installed=False), "mise chose"), (dict(found="/bin/echo"), "mise finds shisan at"),
                          (dict(place="/usr"), "outside of its own directory"), (dict(place=os.path.join(self.dir, "tree")), "outside of its own directory")):
            with self.subTest(how):
                self.says(**how)
                self.refused(says, self.go)

    def unpinned(self, *answers, waive=False):
        """The whole route of the command without a version; `answers` are what it says each time: (status, output)."""
        given = iter(answers)
        self.install.release = {"published_at": self.lately()}
        given = iter([(s, o or (self.words() if s == 0 else "")) for s, o in answers])
        with mock.patch.object(self.install, "one_command", lambda _where: "mise use -g github:o/rehearsal"), mock.patch.object(self.install, "mise", lambda *_a: (self.home,) + next(given)):
            return self.install.unpinned(waive)

    def test_only_a_refusal_for_the_age_of_this_release_is_pending(self):
        self.assertEqual(self.unpinned((1, HELD))["state"], "pending")
        self.assertEqual(self.ran(), [])
        self.assertEqual(self.unpinned((1, HELD), (0, ""), waive=True)["state"], "passed, not as written")
        route = self.unpinned((0, ""))
        self.assertEqual((route["state"], route["installed"]["selected"]), ("passed", self.name))

    def of(self, version, target=None):
        """What mise says when it has installed the file of that release."""
        return self.words(package.asset_name("v" + version, target or host_target()))

    def test_inside_the_limit_an_older_release_that_mise_installs_instead_is_pending(self):
        """So it is from the second release on: mise installs what is old enough, with status 0 and without a word about
        the newer one. None of that older release runs here."""
        for older in ("0.9.0", "0.10.12"):
            with self.subTest(older):
                self.says(version=older)
                route = self.unpinned((0, self.of(older)))
                ends = published.instant(self.install.release["published_at"]) + datetime.timedelta(hours=24)
                self.assertEqual((route["state"], route["until"], route["installed instead"]), ("pending", ends.strftime("%Y-%m-%dT%H:%M:%SZ"), older))
                self.assertEqual(self.ran(), [])

    def test_with_the_waiver_the_command_then_runs_once_more(self):
        answers = iter([(self.home, 0, self.of("0.9.0")), (self.home, 0, self.words())])

        def mise(_name, _command, env):
            self.says(version="1.0.0" if env else "0.9.0")
            asked.append(env)
            return next(answers)
        asked, self.install.release = [], {"published_at": self.lately()}
        with mock.patch.object(self.install, "one_command", lambda _where: "mise use -g github:o/rehearsal"), mock.patch.object(self.install, "mise", mise):
            route = self.install.unpinned(True)
        self.assertEqual((route["state"], asked), ("passed, not as written", [{}, {"MISE_MINIMUM_RELEASE_AGE": "0s"}]))

    def test_outside_the_limit_an_older_release_is_a_failure(self):
        self.says(version="0.9.0")
        for hours in (24, 25, 24 * 365):
            with self.subTest(hours), mock.patch.object(self, "lately", lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 3600 * hours))):
                self.refused("mise selected %s, not %s" % (package.asset_name("v0.9.0", host_target()), self.name), lambda: self.unpinned((0, self.of("0.9.0"))))

    def test_inside_the_limit_nothing_but_a_whole_older_release_is_pending(self):
        other = next(t for t in TARGETS if t != host_target())
        for version, output, says in (("2.0.0", self.of("2.0.0"), "mise selected "), ("1.0.1", self.of("1.0.1"), "mise selected "), ("0.9.0", self.of("0.9.0", other), "mise selected "), ("0.9.0", self.of("0.8.0"), "mise selected "),
                                      ("0.9.0", self.words(), "mise chose the release 0.9.0, not 1.0.0"), ("0.9.0", self.of("0.9.0") + self.words(), "mise selected "), ("0.9.0", "mise installed 1 tool\n", "mise selected no file"),
                                      ("1.0.0", self.of("0.9.0"), "mise selected "), ("0.9.0-rc1", self.of("0.9.0-rc1"), "mise selected ")):
            with self.subTest(version=version, output=output[-120:]):
                self.says(version=version)
                for waive in (False, True):
                    self.refused(says, lambda: self.unpinned((0, output), waive=waive))
        self.says(version="0.9.0", tool="github:o/other")
        self.refused("mise installed github:o/other", lambda: self.unpinned((0, self.of("0.9.0"))))

    def test_the_command_with_a_version_or_without_the_limit_never_gets_an_older_release(self):
        self.says(version="0.9.0")
        self.refused("mise selected ", lambda: self.go(output=self.of("0.9.0")))
        self.refused("mise selected ", lambda: self.unpinned((1, HELD), (0, self.of("0.9.0")), waive=True))
        self.refused("mise holds back 0.9.0", lambda: self.unpinned((1, HELD.replace("being 1.0.0", "being 0.9.0"))))

    def test_nothing_is_compared_with_nothing(self):
        self.install.trusted = None
        self.refused("there is nothing to compare with", self.go)


class Waiver(unittest.TestCase):
    """What the record says of mise's age limit is what was done. A stand-in is the client; the routes before are taken as passed."""

    NONE, LIFTED = "none of the client's settings changed", {"MISE_MINIMUM_RELEASE_AGE": "0s"}

    def setUp(self):
        self.case = Mise("go")
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)

    def run_with(self, *answers, waive=False, repo=REPO, more=None, before=None, **routes):
        """public.json, the refusal if there was one, and the settings of each time that the client was asked."""
        c, settings = self.case, []
        given = iter([(s, o or (c.words() if s == 0 else "")) for s, o in answers])
        evidence = os.path.join(c.dir, "evidence")
        os.makedirs(evidence, exist_ok=True)
        write_text(evidence + "/state.json", json.dumps({"tag": TAG, "commit": "a" * 40, "digests": {"SHA256SUMS": c.kept}, "published_at": c.lately()}))
        a = argparse.Namespace(repo=repo, tag=TAG, commit="a" * 40, manifest=c.kept, tools=c.tools, source=c.dir, evidence=evidence, state_of_release=evidence + "/state.json", waive_age=waive)

        def by_hand(install):
            install.trusted = published.contents(os.path.join(c.dir, "tree"))
            return passed()

        def passed(_install=None):
            return {"state": "passed", "installed": {"selected": c.name, "for": host_target(), "program": c.program}}

        def asked(_install, _name, _command, env):
            settings.append(dict(env))
            return (c.home,) + next(given)
        refused = None
        clean = dict({k: "" for k in os.environ if any(w in k for w in ("TOKEN", "SECRET", "PASSWORD"))}, **(more or {}))
        with mock.patch.multiple(published.Install, **dict({"by_hand": by_hand, "pinned": passed}, **routes), one_command=lambda _i, _where: "mise use -g github:o/rehearsal", mise=asked), \
                mock.patch.object(published, "fetch", lambda *_a: None), mock.patch.object(published.package, "check_source", lambda *_a: None), mock.patch.object(published.runtime, "fetch_images", before or (lambda *_a: None)), mock.patch.dict(os.environ, clean):
            try:
                published.install(a, evidence)
            except (Refused, KeyboardInterrupt) as e:
                refused = str(e) or type(e).__name__
        held = os.path.join(evidence, "public.json")
        made = json.loads(read_text(held))
        os.remove(held)
        self.assertEqual(sorted(made["routes"]), sorted(published.ROUTES), "every record names every route")
        for route in made["routes"].values():
            self.assertTrue(route["state"] in ("passed", "passed, not as written", "pending") or route.get("why"), route)
        return made, refused, settings

    def states(self, made):
        return [made["routes"][name]["state"] for name in published.ROUTES]

    class Odd(Exception):
        pass

    ERRORS = (Refused("made to fail"), KeyError("install_path"), OSError(28, "No space left on device"), ValueError("x"), TypeError("x"), UnicodeDecodeError("utf-8", b"x", 0, 1, "x"), RuntimeError("x"), MemoryError("x"), Odd("x"))

    def raises(self, error):
        def fails(*_a):
            raise error
        return fails

    def test_a_failure_of_any_class_is_the_record_of_its_route_and_the_others_are_tried(self):
        for error in self.ERRORS:
            name = "made to fail" if isinstance(error, Refused) else type(error).__name__
            with self.subTest(name):
                made, refused, _s = self.run_with((0, ""), pinned=self.raises(error))
                self.assertEqual((self.states(made), made["verdict"]), (["passed", "failed", "passed"], "failed"))
                self.assertIn(name, made["routes"]["mise, fixed version"]["why"])
                self.assertIn("mise, fixed version: ", refused)
                made, refused, settings = self.run_with(by_hand=self.raises(error))
                self.assertEqual((self.states(made), made["verdict"], settings), (["failed", "not run", "not run"], "failed", []))
                self.assertIn(name, made["routes"]["by hand"]["why"])
                self.assertIn("nothing to compare with", made["routes"]["mise, no version"]["why"])

    def test_what_keeps_every_route_from_being_tried_is_the_reason_of_each(self):
        for error in self.ERRORS:
            name = "made to fail" if isinstance(error, Refused) else type(error).__name__
            with self.subTest(name):
                made, refused, settings = self.run_with(before=self.raises(error))
                self.assertEqual((self.states(made), made["verdict"], settings), (["not run"] * 3, "failed", []))
                self.assertEqual({r["why"] for r in made["routes"].values()} | {made["failure"]}, {refused})
                self.assertIn(name, refused)

    def test_an_interruption_leaves_a_record_too(self):
        made, refused, _s = self.run_with(pinned=self.raises(KeyboardInterrupt()))
        self.assertEqual((self.states(made), made["verdict"], refused), (["passed", "failed", "not run"], "failed", "KeyboardInterrupt"))
        self.assertIn("ended while this ran", made["routes"]["mise, fixed version"]["why"])
        made, _r, _s = self.run_with(before=self.raises(KeyboardInterrupt()))
        self.assertEqual((self.states(made), made["verdict"]), (["not run"] * 3, "failed"))

    def test_a_signal_to_the_command_leaves_a_record_too(self):
        """The command in a process of its own; the signal comes while the second way of installing runs."""
        for number in (signal.SIGTERM, signal.SIGINT):
            with self.subTest(number):
                self.setUp()
                c = self.case
                evidence = os.path.join(c.dir, "evidence")
                os.makedirs(evidence)
                write_text(evidence + "/state.json", json.dumps({"tag": TAG, "commit": "a" * 40, "digests": {"SHA256SUMS": c.kept}, "published_at": c.lately()}))
                for restored in (signal.SIGTERM, signal.SIGINT):
                    self.addCleanup(signal.signal, restored, signal.getsignal(restored))

                def by_hand(install):
                    install.trusted = published.contents(os.path.join(c.dir, "tree"))
                    return {"state": "passed", "installed": install.wanted()}

                def pinned(_install):
                    # Without a handler SIGTERM would end the tests themselves, so its absence is a failure here.
                    self.assertTrue(callable(signal.getsignal(number)), "the command does not see signal %d" % number)
                    os.kill(os.getpid(), number)
                    time.sleep(5)
                argv = ["published.py", "install", "--repo", REPO, "--tag", TAG, "--commit", "a" * 40, "--manifest", c.kept, "--state-of-release", evidence + "/state.json", "--source", c.dir, "--tools", c.tools, "--evidence", evidence]
                clean = {k: "" for k in os.environ if any(w in k for w in ("TOKEN", "SECRET", "PASSWORD"))}
                with mock.patch.multiple(published.Install, by_hand=by_hand, pinned=pinned), mock.patch.object(published, "fetch", lambda *_a: None), mock.patch.object(published.package, "check_source", lambda *_a: None), \
                        mock.patch.object(published.runtime, "fetch_images", lambda *_a: None), mock.patch.dict(os.environ, clean), mock.patch.object(sys, "argv", argv), self.assertRaises(SystemExit) as e:
                    published.main()
                self.assertEqual(e.exception.code, "ended by signal %d" % number)
                made = json.loads(read_text(evidence + "/public.json"))
                self.assertEqual((self.states(made), made["verdict"]), (["passed", "failed", "not run"], "failed"))
                self.assertIn("ended while this ran", made["routes"]["mise, fixed version"]["why"])

    def test_a_route_with_the_record_of_another_program_is_no_pass(self):
        other = lambda _install: {"state": "passed", "installed": {"selected": self.case.name, "for": host_target(), "program": "0" * 64}}
        made, refused, _s = self.run_with((0, ""), pinned=other)
        self.assertEqual(made["verdict"], "failed")
        self.assertIn("nothing shows that the program of the archive was installed: mise, fixed version", refused)

    def test_the_setting_is_named_when_it_was_used_and_only_then(self):
        worked, held = (0, ""), (1, HELD)
        for waive, answers, used, state, verdict in ((False, [worked], [{}], "passed", "passed"), (True, [worked], [{}], "passed", "passed"), (False, [held], [{}], "pending", "incomplete"),
                                                     (True, [held, worked], [{}, self.LIFTED], "passed, not as written", "incomplete")):
            with self.subTest(waive=waive, state=state):
                made, refused, settings = self.run_with(*answers, waive=waive)
                self.assertIsNone(refused)
                self.assertEqual((settings, made["routes"]["mise, no version"]["state"], made["verdict"]), (used, state, verdict))
                self.assertEqual(made["settings"], published.WAIVED + " for one command: " + state if self.LIFTED in used else self.NONE)

    def test_an_older_release_inside_the_limit_leaves_the_verdict_incomplete(self):
        self.case.says(version="0.9.0")
        made, refused, settings = self.run_with((0, self.case.of("0.9.0")))
        self.assertIsNone(refused)
        self.assertEqual((self.states(made), made["verdict"], made["settings"], settings), (["passed", "passed", "pending"], "incomplete", self.NONE, [{}]))

    def test_a_failure_says_whether_the_setting_was_used(self):
        self.case.says(version="0.9.0")
        for answers, used in (([(0, "")], False), ([(1, HELD), (0, "")], True), ([(1, HELD), (1, "mise ERROR no space")], True), ([(1, "mise ERROR no space")], False)):
            with self.subTest(answers=len(answers), used=used):
                made, refused, _settings = self.run_with(*answers, waive=True)
                self.assertTrue(refused)
                self.assertEqual((made["verdict"], made["failure"], made["routes"]["mise, no version"]["state"]), ("failed", refused, "failed"))
                self.assertEqual(made["settings"], published.WAIVED + " for one command: failed" if used else self.NONE)

    def test_each_route_has_its_record_also_one_that_failed(self):
        self.case.says(version="0.9.0")
        made, refused, _settings = self.run_with((0, ""))
        self.assertEqual({k: r["state"] for k, r in made["routes"].items()}, {"by hand": "passed", "mise, fixed version": "passed", "mise, no version": "failed"})
        self.assertIn("mise chose the release 0.9.0", made["routes"]["mise, no version"]["why"])
        self.assertIn("mise, no version: mise chose the release 0.9.0", refused)

    def test_a_route_that_failed_does_not_keep_the_next_from_being_tried(self):
        def fails(_install):
            raise Refused("made to fail")
        made, refused, _settings = self.run_with((0, ""), pinned=fails)
        self.assertEqual({k: r["state"] for k, r in made["routes"].items()}, {"by hand": "passed", "mise, fixed version": "failed", "mise, no version": "passed"})
        self.assertIn("mise, fixed version: made to fail", refused)
        made, _refused, settings = self.run_with(by_hand=fails)
        self.assertEqual({k: r["state"] for k, r in made["routes"].items()}, {"by hand": "failed", "mise, fixed version": "not run", "mise, no version": "not run"})
        self.assertEqual((made["verdict"], settings), ("failed", []))

    def test_the_real_repository_has_no_waiver_and_no_run_has_a_token(self):
        for repo in (documented.REPOSITORY, documented.REPOSITORY.upper(), "Shichirouji21/Shisan", " " + documented.REPOSITORY, "o/r", "rehearsal/shisan", documented.REPOSITORY + "${rehearsal}", documented.REPOSITORY + " #rehearsal", documented.REPOSITORY + "?rehearsal",
                     documented.REPOSITORY + "/rehearsal", "o/rehearsal\n", "", "rehearsal"):
            with self.subTest(repo):
                made, refused, settings = self.run_with(waive=True, repo=repo)
                self.assertIn("the age limit is not waived", refused)
                self.assertEqual((self.states(made), settings), (["not run"] * 3, []))
        self.assertIn("the environment has a token", self.run_with(more={"GH_TOKEN": "x"})[1])


if __name__ == "__main__":
    unittest.main()
