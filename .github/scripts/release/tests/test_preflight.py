import os
import re
import shutil
import tempfile
import unittest
from unittest import mock

import documented
import preflight
from common import Refused, read_text, write_text

HEAD, TAGGED, OTHER, KEPT = "a" * 40, "b" * 40, "c" * 40, "d" * 64
REAL = "shichirouji21/shisan"
NOTHING = dict(event="workflow_dispatch", repository=REAL, ref="refs/heads/main", sha=HEAD, default_branch="main", pr_sha="", pr_repo="", action="", tag="", source="", tooling="", manifest="", waive_age=False)
ATTACH = dict(action="build-and-attach", tag="v1.0.0", source=TAGGED, tooling=HEAD)
VERIFY = dict(action="verify-published", tag="v1.0.0", source=TAGGED, tooling=HEAD, manifest=KEPT)
PULL = dict(event="pull_request", ref="refs/pull/2/merge", pr_sha=OTHER, pr_repo="somebody/shisan")


class Decide(unittest.TestCase):
    def decide(self, *changes, tags={"v1.0.0": TAGGED}):
        given = dict(NOTHING)
        for c in changes:
            given.update(c)

        def commit_of_tag(tag):
            if tag not in tags:
                raise Refused("no tag")
            return tags[tag]
        return preflight.decide(given, commit_of_tag)

    def test_a_pull_request_builds_its_own_head_and_not_the_merge(self):
        d = self.decide(PULL)
        self.assertEqual((d["mode"], d["state"], d["source_sha"], d["source_repo"], d["tooling_sha"], d["tooling_repo"]), ("build", "candidate", OTHER, "somebody/shisan", OTHER, "somebody/shisan"))

    def test_a_pull_request_cannot_ask_for_more(self):
        for more in (dict(action="build-and-attach"), dict(tag="v1.0.0"), dict(manifest=KEPT), dict(waive_age=True), dict(pr_sha=""), dict(pr_sha="main"), dict(pr_repo="")):
            with self.subTest(more), self.assertRaises(Refused):
                self.decide(PULL, more)

    def test_build(self):
        d = self.decide(dict(action="build", ref="refs/heads/some-branch"))
        self.assertEqual((d["mode"], d["state"], d["source_sha"], d["tooling_sha"]), ("build", "candidate", HEAD, HEAD))
        d = self.decide(dict(action="build", tag="v1.0.0"))
        self.assertEqual((d["state"], d["source_sha"], d["tooling_sha"]), ("tagged", TAGGED, HEAD))

    def test_attach_and_verify(self):
        d = self.decide(ATTACH)
        self.assertEqual((d["mode"], d["state"], d["source_sha"], d["tooling_sha"]), ("build-and-attach", "tagged", TAGGED, HEAD))
        d = self.decide(VERIFY)
        self.assertEqual((d["mode"], d["source_sha"], d["waive_age"]), ("verify-published", TAGGED, ""))

    def test_refuses_other_places_and_commits(self):
        for base in (ATTACH, VERIFY):
            for more in (dict(ref="refs/heads/other"), dict(ref="refs/tags/v1.0.0"), dict(ref="refs/heads/main2"), dict(source=OTHER), dict(source=""), dict(source=TAGGED[:12]), dict(tooling=OTHER),
                         dict(tooling=""), dict(tag=""), dict(tag="v1.0.1"), dict(tag="1.0.0"), dict(tag="v1.0"), dict(tag="v1.0.0-rc1"), dict(tag="v\u0661.0.0"), dict(tag="main"), dict(event="push"), dict(event="schedule"), dict(event="pull_request_target")):
                with self.subTest(action=base["action"], more=more), self.assertRaises(Refused):
                    self.decide(base, more)

    def test_verify_needs_the_kept_checksum(self):
        for manifest in ("", KEPT[:-1], KEPT.upper(), "x" * 64):
            with self.subTest(manifest), self.assertRaises(Refused):
                self.decide(VERIFY, dict(manifest=manifest))

    def test_inputs_of_another_mode_are_refused(self):
        for more in (dict(manifest=KEPT), dict(waive_age=True), dict(action=""), dict(action="publish")):
            with self.subTest(more), self.assertRaises(Refused):
                self.decide(ATTACH, more)

    def test_the_age_limit_is_waived_in_a_rehearsal_only(self):
        self.assertEqual(self.decide(VERIFY, dict(waive_age=True, repository="shichirouji21/shisan-rehearsal-x"))["waive_age"], "yes")
        for name in (REAL, REAL.upper(), "Shichirouji21/Shisan", "o/r", "rehearsal/shisan"):
            with self.subTest(name), self.assertRaises(Refused) as e:
                self.decide(VERIFY, dict(waive_age=True, repository=name))
            self.assertIn("the age limit is not waived", str(e.exception))

    def test_the_real_name_has_no_waiver_even_if_it_had_that_word(self):
        with mock.patch.object(documented, "REPOSITORY", "o/a-rehearsal"):
            for name in ("o/a-rehearsal", "O/A-Rehearsal"):
                self.assertFalse(documented.may_waive(name), name)
            self.assertTrue(documented.may_waive("o/b-rehearsal"))

    def test_only_the_digits_of_a_version_are_digits(self):
        """The commit of the tag is known here, so only the form of its name can refuse it."""
        for tag in ("v\u0661.0.0", "v1.\u0660.0", "v1.0.\u0967", "v1.0.0\n", "v1.0.0-rc1"):
            with self.subTest(tag), self.assertRaises(Refused) as e:
                self.decide(ATTACH, dict(tag=tag))
            self.assertIn("not a release tag", str(e.exception))

    def test_reads_the_steps_variables(self):
        self.assertIs(preflight.read({"INPUT_WAIVE_AGE": "true"})["waive_age"], True)
        self.assertIs(preflight.read({"INPUT_WAIVE_AGE": "false"})["waive_age"], False)
        self.assertIs(preflight.read({})["waive_age"], False)
        with self.assertRaises(Refused):
            preflight.read({"INPUT_WAIVE_AGE": "yes"})


class Procedure(unittest.TestCase):
    """The commands of docs/releasing.md that start a run, put to the decision that this run would make."""

    decide = Decide.decide
    NAMES = {"action": "action", "release_tag": "tag", "expected_source_sha": "source", "expected_tooling_sha": "tooling", "expected_manifest_sha256": "manifest"}

    def setUp(self):
        self.commands = [text for page, _heading, _language, text in documented.blocks(Versions.ROOT) if page == "docs/releasing.md" and "gh workflow run" in text]
        self.candidate, self.attach, self.verify, self.again = self.commands

    def start(self, command, main, tooling):
        """The run that a publisher starts whose values are COMMIT=TAGGED and TOOLING=tooling, while `main` is there."""
        self.assertIn(" --ref main ", command)
        values = {"$TAG": "v1.0.0", "$COMMIT": TAGGED, "$TOOLING": tooling, "$MANIFEST": KEPT}
        given = {self.NAMES[name]: values.get(value, value) for name, value in re.findall(r'-f (\w+)="?([$\w.-]+)"?', command)}
        self.assertEqual(len(given), command.count(" -f "))
        d = self.decide(dict(given, sha=main))
        return d["mode"], d["state"], d["source_sha"], d["tooling_sha"]

    def test_with_main_at_the_commit_of_the_release(self):
        self.assertEqual([self.start(c, TAGGED, TAGGED) for c in self.commands],
                         [("build", "candidate", TAGGED, TAGGED), ("build-and-attach", "tagged", TAGGED, TAGGED), ("verify-published", "tagged", TAGGED, TAGGED), ("build", "tagged", TAGGED, TAGGED)])

    def test_after_main_has_moved_the_source_is_still_that_of_the_tag(self):
        for command, mode in ((self.attach, "build-and-attach"), (self.verify, "verify-published"), (self.again, "build")):
            self.assertEqual(self.start(command, HEAD, HEAD), (mode, "tagged", TAGGED, HEAD))

    def test_no_command_builds_or_checks_something_else_when_main_has_moved(self):
        for command, tooling in [(c, TAGGED) for c in self.commands] + [(self.candidate, HEAD)]:
            with self.subTest(command=command[:120], tooling=tooling), self.assertRaises(Refused):
                self.start(command, HEAD, tooling)


class Versions(unittest.TestCase):
    """The checkout that these tests are in, copied, with one stale place at a time."""

    ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../../.."))

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.copy = os.path.join(d.name, "copy")
        shutil.copytree(self.ROOT, self.copy, ignore=shutil.ignore_patterns(".git", "dist-newstyle", "result*", "scripts"))
        self.version = preflight.package.declared_version(self.copy)

    def edit(self, name, change):
        path = os.path.join(self.copy, name)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        changed = change(text)
        self.assertNotEqual(changed, text, "the fault was not planted in %s" % name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(changed)

    def test_the_checkout_agrees_with_itself(self):
        preflight.check_versions(self.copy, self.version)

    def test_one_stale_place_is_found_and_named(self):
        old = lambda text: text.replace(self.version, "0.9.9", 1)
        places = dict({name: old for name in preflight.EXPECTATIONS}, **{
            "README.md": old, "docs/installation.md": lambda t: t.replace("version=" + self.version, "version=0.9.9"), "CHANGELOG.md": lambda t: t.replace("## " + self.version, "## 0.9.9"),
            "nix/package.nix": lambda t: t.replace("inherit version src;", 'version = "%s"; inherit src;' % self.version), "src/Shisan/Version.hs": lambda t: t.replace("showVersion version", '"%s"' % self.version),
            "src/Shisan/Http.hs": lambda t: t + '\n-- shisan/%s\n' % self.version, "test/golden/nothing.txt": lambda t: t + '\nshisan %s\n' % self.version,
            "shisan.cabal": lambda t: t.replace("version:            " + self.version, "version:            0.9.9")})
        for name, change in places.items():
            with self.subTest(name):
                with open(os.path.join(self.copy, name), encoding="utf-8") as f:
                    held = f.read()
                self.edit(name, change)
                with self.assertRaises(Refused):
                    preflight.check_versions(self.copy, self.version)
                with open(os.path.join(self.copy, name), "w", encoding="utf-8") as f:
                    f.write(held)

    def test_a_section_that_the_release_reads_is_there_and_not_empty(self):
        for name, change in (("README.md", lambda t: t.replace("### Imperative (mise)", "### mise")), ("README.md", lambda t: t.replace("mise use -g github:shichirouji21/shisan\n", "\n")),
                             ("docs/installation.md", lambda t: t.replace("## A release archive by hand", "## By hand")), ("docs/installation.md", lambda t: t.replace("shisan@" + self.version, "shisan@0.9.9")),
                             ("CHANGELOG.md", lambda t: t[:t.index("First version.")]), ("CHANGELOG.md", lambda t: t.replace("## Unreleased\n\n", ""))):
            with self.subTest(name):
                held = read_text(os.path.join(self.copy, name))
                self.edit(name, change)
                with self.assertRaises(Refused):
                    preflight.check_versions(self.copy, self.version)
                write_text(os.path.join(self.copy, name), held)


class Notes(unittest.TestCase):
    TEXT = "# Changelog\n\n## Unreleased\n\n## 1.0.0\n\nFirst.\n\n### Added\n\n- x\n\n## 0.1.0\n\nOld.\n"

    def test_takes_one_section(self):
        self.assertEqual(preflight.changelog_section(self.TEXT, "1.0.0"), "First.\n\n### Added\n\n- x\n")

    def test_refuses_a_section_that_is_missing_empty_or_there_twice(self):
        for text, version in ((self.TEXT, "1.0.1"), (self.TEXT, "1.0"), (self.TEXT, "Unreleased"), (self.TEXT + "## 1.0.0\n\nx\n", "1.0.0"), (self.TEXT.replace("## 1.0.0", "## 1.0.0 (unreleased)"), "1.0.0")):
            with self.subTest(version), self.assertRaises(Refused):
                preflight.changelog_section(text, version)


if __name__ == "__main__":
    unittest.main()
