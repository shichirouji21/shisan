import os
import re
import subprocess
import tempfile
import textwrap
import unittest

import pins
import runtime
from common import TARGETS, read_text, write_text

HERE = os.path.dirname(os.path.abspath(__file__))
WORKFLOW = os.path.join(HERE, "../../../workflows/release-binaries.yml")


@unittest.skipUnless(os.path.exists(WORKFLOW), "the scripts are here without the workflow")
class Workflow(unittest.TestCase):
    def setUp(self):
        self.text = read_text(WORKFLOW)
        body = self.text.split("\njobs:\n", 1)[1]
        parts = re.split(r"^  ([a-z]+):\n", body, flags=re.M)
        self.jobs = dict(zip(parts[1::2], parts[2::2]))

    def test_has_the_jobs_and_nothing_else(self):
        self.assertEqual(sorted(self.jobs), ["attach", "build", "collect", "draft", "preflight", "public", "verify"])

    def test_every_action_is_pinned_to_a_commit(self):
        used = re.findall(r"uses: (\S+)", self.text)
        self.assertGreater(len(used), 10)
        for action in used:
            self.assertRegex(action, r"^actions/(checkout|upload-artifact|download-artifact)@[0-9a-f]{40}$")
        self.assertEqual(len({a for a in used}), 3)

    def test_no_checkout_keeps_its_credentials(self):
        self.assertEqual(self.text.count("uses: actions/checkout@"), self.text.count("persist-credentials: false"))

    def test_shell_gets_values_by_variables_only(self):
        for step in re.findall(r"^( +)run: (\|\n(?:\1  .*\n|\n)+|.*\n)", self.text, re.M):
            self.assertNotIn("${{", step[1])

    def runs(self, job, **facts):
        """Whether GitHub starts a job, by its own condition. Everything that an earlier job says is a lie in favour of it."""
        condition = re.search(r"^    if: (.*)$", self.jobs[job], re.M).group(1)
        condition = re.sub(r"^\$\{\{(.*)\}\}$", r"\1", condition.strip()).strip()
        given = dict({"github.event_name": "workflow_dispatch", "inputs.action": "build-and-attach", "github.ref": "refs/heads/main", "github.event.repository.default_branch": "main"}, **facts)
        names = set(re.findall(r"\b(?:github|inputs|needs)(?:\.\w+)+", condition))
        unknown = {n for n in names if n not in given and not re.fullmatch(r"needs\.\w+\.(result|outputs\.mode)", n)}
        self.assertEqual(unknown, set(), "the condition goes by something that this test does not know")
        value = lambda n: given.get(n, "success" if n.endswith(".result") else facts.get("mode", "build-and-attach"))
        python = re.sub(r"\b(?:github|inputs|needs)(?:\.\w+)+", lambda m: repr(value(m.group(0))), condition).replace("&&", " and ").replace("||", " or ")
        python = re.sub(r"!(?!=)", " not ", python).replace("cancelled()", "False")
        return eval(python, {"__builtins__": {}, "format": lambda text, *a: text.replace("{0}", a[0])})

    def test_no_lie_of_an_earlier_job_starts_a_job_that_can_write(self):
        others = {"a pull request": {"github.event_name": "pull_request", "inputs.action": "", "github.ref": "refs/pull/2/merge"}, "a pull request that claims the action": {"github.event_name": "pull_request"},
                  "a push": {"github.event_name": "push"}, "another branch": {"github.ref": "refs/heads/other"}, "a branch with a like name": {"github.ref": "refs/heads/main2"}, "a tag": {"github.ref": "refs/tags/main"},
                  "a build": {"inputs.action": "build"}, "a verification": {"inputs.action": "verify-published"}, "no action": {"inputs.action": ""}, "an earlier job that says no": {"mode": "build"}}
        for job in ("draft", "attach"):
            self.assertIs(self.runs(job), True)
            for name, facts in others.items():
                with self.subTest(job=job, facts=name):
                    self.assertIs(self.runs(job, **facts), False)
            for needed in re.findall(r"needs\.(\w+)\.result", re.search(r"^    if: (.*)$", self.jobs[job], re.M).group(1)):
                for result in ("failure", "skipped", "cancelled", ""):
                    with self.subTest(job=job, needed=needed, result=result):
                        self.assertIs(self.runs(job, **{"needs.%s.result" % needed: result}), False)

    def test_a_job_that_can_write_takes_nothing_but_the_checksum_and_the_draft_from_an_earlier_one(self):
        for name in ("draft", "attach"):
            steps = self.jobs[name].split("    steps:\n", 1)[1]
            self.assertEqual(set(re.findall(r"needs\.[\w.]+", steps)), {"needs.collect.outputs.manifest", "needs.draft.outputs.id"} if name == "attach" else set())
            self.assertIn("ref: ${{ github.sha }}", steps)
            self.assertRegex(steps, r'tooling=\$\(git -C tooling rev-parse HEAD\)\n +test "\$tooling" = "\$GITHUB_SHA"\n +test "\$GITHUB_SHA" = "\$TOOLING_SHA"\n')

    def test_every_job_looks_at_what_it_checked_out(self):
        for name, body in self.jobs.items():
            for path in set(re.findall(r"^          path: (tooling|source)$", body, re.M)):
                with self.subTest(job=name, path=path):
                    self.assertRegex(body, r'\n +%s=\$\(git -C %s rev-parse HEAD\)\n +(test "\$%s" = "\$\w+"|grep -qxF "tooling_sha=\$tooling" "\$RUNNER_TEMP/decided")\n' % (path, path, path))

    def test_preflight_sees_every_input(self):
        inputs = set(re.findall(r"^      (\w+):$", self.text.split("    inputs:\n", 1)[1].split("\npermissions:", 1)[0], re.M))
        given = set(re.findall(r"^          INPUT_\w+: \$\{\{ inputs\.(\w+) \}\}$", self.jobs["preflight"], re.M))
        self.assertEqual(given, inputs)
        self.assertEqual(inputs, {"action", "release_tag", "expected_source_sha", "expected_tooling_sha", "expected_manifest_sha256", "waive_age"})

    def test_two_jobs_can_write_and_they_run_no_product(self):
        self.assertEqual(self.text.count("contents: write"), 2)
        self.assertIn("\npermissions:\n  contents: read\n", self.text)
        for name in ("draft", "attach"):
            self.assertIn("contents: write", self.jobs[name])
            self.assertNotIn("path: source", self.jobs[name])
            self.assertEqual(re.findall(r"\$SCRIPTS/(\w+)\.py", self.jobs[name]), ["github"])
            self.assertIn("mode == 'build-and-attach'", self.jobs[name])

    def test_no_secret_no_cache_no_privileged_event(self):
        for word in ("secrets.", "pull_request_target", "actions/cache", "id-token", "workflow_run"):
            self.assertNotIn(word, self.text)

    def test_jobs_that_run_archives_have_no_token(self):
        for name in ("build", "collect", "verify"):
            self.assertNotIn("github.token", self.jobs[name])

    def test_verification_does_not_build_and_building_does_not_verify(self):
        self.assertEqual(re.findall(r"\$SCRIPTS/(\w+)\.py", self.jobs["verify"]), ["published"])
        self.assertIn("mode == 'verify-published'", self.jobs["verify"])
        self.assertNotIn("verify-published", self.jobs["build"])

    def test_both_matrices_are_the_list_of_targets(self):
        for name in ("build", "verify"):
            self.assertEqual(sorted(re.findall(r"- \{ target: (\S+), runner: \S+ \}", self.jobs[name])), sorted(TARGETS))

    def test_a_later_job_does_not_run_after_a_failure(self):
        for name, needed in {"collect": ["build"], "attach": ["draft", "collect"]}.items():
            condition = re.search(r"^    if: (.*)$", self.jobs[name], re.M).group(1)
            for job in needed:
                self.assertIn("needs.%s.result == 'success'" % job, condition)

    def test_artifacts_belong_to_an_attempt(self):
        for name in re.findall(r"^          (?:name|pattern): (.*)$", self.text, re.M):
            self.assertTrue(name.endswith("-${{ github.run_attempt }}"), name)

    def test_images_and_pins_are_by_digest(self):
        for image in list(runtime.IMAGES.values()) + [pins.ALPINE_IMAGE]:
            self.assertRegex(image, r"@sha256:[0-9a-f]{64}$")


@unittest.skipUnless(os.path.exists(WORKFLOW), "the scripts are here without the workflow")
class Steps(unittest.TestCase):
    """The shell of every step, run as GitHub runs it. Every program that a step calls is a stand-in, which writes down
    that it was called and can give a wrong answer, or none and a failure."""

    ONE, OTHER, MANIFEST = "a" * 40, "b" * 40, "c" * 64
    STAND_INS = {
        "git": 'case "$*" in "-C tooling rev-parse HEAD") what=tooling;; "-C source rev-parse HEAD") what=source;; *) exit 9;; esac\nanswer $what @ONE@ @OTHER@\n',
        "sha256sum": 'case "$*" in --strict*) answer sums "" "";; *) answer manifest "@MANIFEST@  x" "@OTHER@  x";; esac\n',
        "python3": 'case "$*" in\n*host_target*) answer host macos-arm64 linux-x64;;\n*"preflight.py decide") answer decide "tooling_sha=@ONE@" "tooling_sha=@OTHER@";;\n'
                   '*) for word in "$@"; do case "$word" in */*.py) name=${word##*/};; esac; done\n echo "$name" >> "$CALLED"\n answer "$name" "101" "102";;\nesac\n'}
    ANSWER = '#!/bin/bash\nanswer() { if [ "$1" = "$FAILS" ]; then exit 1; elif [ "$1" = "$WRONG" ]; then echo "$3"; else echo "$2"; fi; }\n'

    def setUp(self):
        body = read_text(WORKFLOW).split("\njobs:\n", 1)[1]
        self.assertRegex(read_text(WORKFLOW), r"(?m)^defaults:\n  run:\n    shell: bash$")
        parts, self.steps = re.split(r"^  ([a-z]+):\n", body, flags=re.M), []
        for job, text in zip(parts[1::2], parts[2::2]):
            for step in re.split(r"^      - ", text.split("    steps:\n", 1)[1], flags=re.M)[1:]:
                self.assertNotIn("shell:", step)
                shell = re.search(r"^        run: (?:\|\n((?:          .*\n|\n)+)|(.*)\n)", step, re.M)
                if shell:
                    self.steps.append((job, re.match(r"name: (.*)", step).group(1), textwrap.dedent(shell.group(1) or shell.group(2) + "\n")))

    @classmethod
    def setUpClass(cls):
        # Once for all: macOS looks at every new program before its first run.
        held = tempfile.TemporaryDirectory()
        cls.addClassCleanup(held.cleanup)
        cls.bin = held.name
        for name, text in cls.STAND_INS.items():
            path = os.path.join(cls.bin, name)
            write_text(path, cls.ANSWER + text.replace("@ONE@", cls.ONE).replace("@OTHER@", cls.OTHER).replace("@MANIFEST@", cls.MANIFEST))
            os.chmod(path, 0o755)

    def run_step(self, shell, fails="", wrong="", **values):
        with tempfile.TemporaryDirectory() as d:
            write_text(d + "/bundle/SHA256SUMS", "sums\n")
            write_text(d + "/downloaded/packaged-linux-x64-1/file", "x")
            for name in ("output", "summary", "called"):
                write_text(os.path.join(d, name), "")
            env = {"PATH": self.bin + ":/usr/bin:/bin", "CALLED": d + "/called", "FAILS": fails, "WRONG": wrong, "GITHUB_OUTPUT": d + "/output", "GITHUB_STEP_SUMMARY": d + "/summary", "RUNNER_TEMP": d, "GITHUB_RUN_ATTEMPT": "1",
                   "GITHUB_REPOSITORY": "o/r", "SCRIPTS": "tooling/scripts", "GITHUB_SHA": self.ONE, "SOURCE_SHA": self.ONE, "TOOLING_SHA": self.ONE, "TARGET": "macos-arm64", "MANIFEST": self.MANIFEST, "RELEASE_ID": "101", "TAG": "v1.0.0",
                   "STATE": "tagged", "THIS_RUN": "{}", "INPUT_TAG": "v1.0.0"}
            script = os.path.join(d, "step.sh")
            write_text(script, shell)
            p = subprocess.run(["/bin/bash", "--noprofile", "--norc", "-eo", "pipefail", script], cwd=d, env=dict(env, **values), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            return p.returncode, read_text(d + "/called").split(), read_text(d + "/output") + read_text(d + "/summary")

    def test_steps_end_well_when_everything_is_right(self):
        self.assertEqual(sorted({s[0] for s in self.steps}), ["attach", "build", "collect", "draft", "preflight", "public", "verify"])
        for job, name, shell in self.steps:
            with self.subTest(job=job, step=name):
                self.assertEqual(self.run_step(shell)[0], 0)

    def test_nothing_runs_after_a_wrong_checkout_or_value(self):
        compared, seen = {"tooling": ("TOOLING_SHA", "GITHUB_SHA"), "source": ("SOURCE_SHA",), "host": ("TARGET",), "manifest": ("MANIFEST",)}, []
        for job, name, shell in self.steps:
            for what in re.findall(r"^(tooling|source|host|manifest)=\$\(", shell, re.M):
                names = [n for n in compared[what] if "$" + n + '"' in shell]
                if what == "manifest" and 'test "$manifest"' not in shell:
                    continue  # the job that makes it
                empty = {n: "" for n in names}
                for how in [dict(wrong=what), dict(fails=what), dict(empty, fails=what)] + [{n: v} for n in names for v in ("", "d" * 40)]:
                    with self.subTest(job=job, step=name, what=what, how=how):
                        status, called, written = self.run_step(shell, **how)
                        self.assertNotEqual(status, 0)
                        self.assertEqual((called, written), ([], ""))
                seen.append((job, what))
        self.assertEqual(sorted(seen), sorted([(j, "tooling") for j in ("preflight", "draft", "build", "collect", "attach", "public", "verify")] + [(j, "source") for j in ("preflight", "build", "collect", "verify")] + [("build", "host"), ("verify", "host"), ("attach", "manifest")]))

    def test_a_script_that_fails_ends_its_step(self):
        failed = 0
        for job, name, shell in self.steps:
            called = self.run_step(shell)[1] + (["sums"] if "sha256sum --strict" in shell else []) + (["decide"] if "preflight.py\" decide" in shell else [])
            for what in called:
                with self.subTest(job=job, step=name, what=what):
                    status, _called, written = self.run_step(shell, fails=what)
                    self.assertNotEqual(status, 0)
                    self.assertEqual(written, "")
                    failed += 1
        self.assertGreaterEqual(failed, 11)

    def test_the_draft_that_was_found_is_handed_on(self):
        shell = next(s[2] for s in self.steps if s[0] == "draft")
        self.assertEqual(self.run_step(shell)[2], "id=101\n")
        self.assertIn('--id "$RELEASE_ID"', next(s[2] for s in self.steps if s[0] == "attach"))


if __name__ == "__main__":
    unittest.main()
