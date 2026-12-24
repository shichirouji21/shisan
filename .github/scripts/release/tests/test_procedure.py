"""Walks docs/releasing.md with its own command blocks. Every block runs in a new shell that knows only what the guide's
file `values` holds, in bash and, where there is one, zsh. Git works on repositories of this test; `gh` is fake_gh.py,
which puts every run to the decision of the real workflow; the scripts of the clone are stand-ins that say which commit
they are of. What this shows: each place where the guide sends somebody can be entered and left again."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

import documented
from common import read_text, write_text

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.realpath(os.path.join(HERE, "../../../.."))
PAGE = "docs/releasing.md"
SHELLS = [s for s in (["bash", "--noprofile", "--norc"], ["zsh", "-f"]) if shutil.which(s[0])]
STEPS = ["## 1. ", "## 2. ", "## 3. ", "## 4. ", "## 5. ", "## 6. ", "## 7. ", "## 8. "]

# The scripts of the clone. Each says of which commit it is, so that a clone with old scripts shows.
SCRIPTS = {
    "preflight.py": "print('release_tag=' + sys.argv[3])\n",
    "github.py": """
what, given = sys.argv[1], dict(zip(sys.argv[2::2], sys.argv[3::2]))
release = state['release']
if what == 'commit':
    print('the commit of', given['--tag'])
elif what == 'draft':
    if not release or not release['draft'] or release['assets']:
        sys.exit('there is no empty draft')
    print(release['id'])
elif what == 'inspect':
    published = sys.argv[-1] == '--published'
    if given['--id'] != str(release['id']) or release['draft'] == published:
        sys.exit('it is another release, or in another state')
    with open(given['--bundle'] + '/bundle.json') as f:
        held = json.load(f)
        held.pop('run')
        if held != release['assets']['bundle.json']:
            sys.exit('the draft is not the bundle')
""",
    "compare.py": """
given = list(zip(sys.argv[1::2], sys.argv[2::2]))
load = lambda path: json.load(open(path))
bundle = load(dict(given)['--bundle'] + '/bundle.json')
tested = [load(path) for name, path in given if name == '--tested']
if load(dict(given)['--attached'])['run'] != bundle['run'] or bundle['run'] in [t.get('run') for t in tested]:
    sys.exit('compare: no run vouches for itself')
for t in tested:
    if (t['source'], t['tooling']) != (bundle['source'], bundle['tooling']):
        sys.exit('compare: licenses/sources/release-scripts.tar')
if bundle['program'] not in [t['program'] for t in tested]:
    sys.exit('compare: a program that was not tested')
print('as tested, by the scripts', VERSION)
""",
}


class Walk(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = os.path.realpath(d.name)
        self.home, self.origin, bin_ = (os.path.join(self.dir, n) for n in ("home", "origin", "bin"))
        for path in (self.home, self.origin, bin_):
            os.mkdir(path)
        write_text(os.path.join(bin_, "gh"), "#!/bin/sh\nexec '%s' -B '%s' \"$@\"\n" % (sys.executable, os.path.join(HERE, "fake_gh.py")))
        write_text(os.path.join(bin_, "python3"), "#!/bin/sh\nexec '%s' -B \"$@\"\n" % sys.executable)
        for name in os.listdir(bin_):
            os.chmod(os.path.join(bin_, name), 0o755)
        write_text(os.path.join(self.dir, "gitconfig"), "[user]\nname = x\nemail = x@example.invalid\n[commit]\ngpgsign = false\n[tag]\ngpgsign = false\n[advice]\ndetachedHead = false\n"
                   "[url \"%s\"]\ninsteadOf = https://github.com/%s.git\n" % (self.origin, documented.REPOSITORY))
        self.state = os.path.join(self.dir, "state.json")
        self.env = {"HOME": self.home, "PATH": "%s:/usr/bin:/bin:%s" % (bin_, os.path.dirname(shutil.which("git"))), "GIT_CONFIG_GLOBAL": os.path.join(self.dir, "gitconfig"), "GIT_CONFIG_NOSYSTEM": "1", "GH_STATE": self.state, "GH_ORIGIN": self.origin, "LC_ALL": "C"}
        self.blocks = {}
        for page, heading, _language, text in documented.blocks(ROOT):
            if page == PAGE:
                self.blocks.setdefault(heading, []).append(text)
        self.shell = SHELLS[0]
        self.git("init", "-q", "-b", "main")
        self.commit("first", "notes of the tag")
        self.keep({"release": None, "runs": {}, "next": 500, "expired": [], "program": "p1", "broken": []})

    # ---- what there is

    def git(self, *argv):
        return subprocess.run(["git", "-C", self.origin, *argv], env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True).stdout.decode().strip()

    def commit(self, name, notes):
        """A commit on `main` with its own scripts and its own words in the changelog."""
        write_text(os.path.join(self.origin, "shisan.cabal"), "name: shisan\nversion: 1.0.0\n")
        write_text(os.path.join(self.origin, "CHANGELOG.md"), "# Changelog\n\n## 1.0.0\n\n%s\n\n## 0.9.0\n\nolder\n" % notes)
        for script, text in SCRIPTS.items():
            head = "import json, os, sys\nVERSION = %r\nwith open(os.environ['GH_STATE']) as f:\n    state = json.load(f)\n" % name
            write_text(os.path.join(self.origin, ".github/scripts/release", script), head + text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", name)
        return self.git("rev-parse", "HEAD")

    def held(self):
        return json.loads(read_text(self.state))

    def keep(self, state=None, **changed):
        write_text(self.state, json.dumps(dict(state or self.held(), **changed)))

    def work(self, *path):
        return os.path.join(self.home, "shisan-release", *path)

    # ---- walking

    def of(self, heading, number=None):
        found, = [b for h, b in self.blocks.items() if h.startswith(heading)]
        return found if number is None else found[number]

    def run_block(self, text, new=True, good=True):
        """One block in a shell of its own. A variable that nobody set ends it."""
        resume = self.of("## 1. ")[-1] if new else ""
        p = subprocess.run([*self.shell, "-eu", "-c", resume + text], env=self.env, cwd=self.dir, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        said = p.stdout.decode()
        self.assertEqual(p.returncode == 0, good, "%s\n---\n%s" % (text, said))
        self.assertNotIn("unbound variable", said)
        self.assertNotIn("parameter not set", said)
        return said

    def step(self, number):
        """All blocks of a step that belong to its ordinary way."""
        blocks = self.of(STEPS[number - 1])
        if number == 1:
            self.run_block("".join(blocks[:-1]), new=False)
        else:
            for text in blocks[:1] if number == 2 else blocks:
                self.run_block(text)

    def steps(self, *numbers):
        for n in numbers:
            self.step(n)

    def candidate(self):
        """The run of the accepted pull request."""
        self.keep(runs={"401": {"attempt": 1, "good": True, "title": "candidate " + self.git("rev-parse", "main"), "commit": self.git("rev-parse", "main"), "made": {"source": self.git("rev-parse", "main"), "tooling": self.git("rev-parse", "main"), "program": "p1"}}})

    def take_scripts(self):
        self.run_block(self.of("### Take the scripts of main", 0))

    def record_again(self):
        for text in self.of("### A new tested record"):
            self.run_block(text)

    def empty_draft(self):
        self.assertEqual(self.run_block(self.of("## When a step fails", 0)).splitlines()[0], "true")
        self.run_block(self.of("## When a step fails", 1))
        self.assertEqual(self.held()["release"]["assets"], {})

    def compared(self):
        return self.run_block(self.of("## 6. ", 1))

    def in_every_shell(self, walk):
        for shell in SHELLS:
            with self.subTest(shell[0]):
                self.setUp()
                self.shell = shell
                self.candidate()
                walk()

    # ---- the ways through

    def test_the_whole_way(self):
        def walk():
            self.steps(1, 2, 3, 4, 5, 6, 7, 8)
            state = self.held()
            self.assertEqual((state["release"]["draft"], state["release"]["notes"].strip()), (False, "notes of the tag"))
            self.assertEqual([r["mode"] for r in state["runs"].values() if "mode" in r], ["build-and-attach", "verify-published"])
        self.in_every_shell(walk)

    def test_a_record_that_is_gone_before_the_tag(self):
        def walk():
            self.step(1)
            self.keep(expired=["401"])
            self.run_block(self.of("## 2. ", 0), good=False)
            self.run_block(self.of("## 2. ", 1))
            self.steps(2, 3, 4, 5, 6)
        self.in_every_shell(walk)

    def test_a_record_that_is_gone_after_the_tag_and_after_main_has_moved(self):
        """The way of B2 b and c of the review: there is no directory to move, and the notes are those of the tag."""
        def walk():
            self.steps(1, 3)
            self.keep(expired=["401"])
            self.run_block(self.of("## 2. ", 0), good=False)
            moved = self.commit("second", "words that came later")
            self.run_block(self.of("### A new tested record", 0))
            self.run_block(self.of("### A new tested record", 1), good=False)   # it refuses, and the guide says what then
            self.take_scripts()
            self.record_again()
            self.steps(4, 5, 6, 7, 8)
            state = self.held()
            self.assertEqual(state["release"]["notes"].strip(), "notes of the tag")
            self.assertEqual({r["made"]["tooling"] for r in state["runs"].values() if r.get("mode") and r["good"]}, {moved})
            self.assertEqual({r["made"]["source"] for r in state["runs"].values() if r.get("mode") and r["good"]}, {self.git("rev-parse", "v1.0.0^{commit}")})
        self.in_every_shell(walk)

    def test_the_copy_of_the_handoff(self):
        place, = re.findall(r"Save it as `\$WORK/([\w./]+)`", read_text(os.path.join(ROOT, PAGE)))

        def walk():
            self.step(1)
            self.keep(expired=["401"])
            write_text(self.work(place), json.dumps(self.held()["runs"]["401"]["made"]))
            self.steps(3, 4, 5, 6)
        self.in_every_shell(walk)

    def test_the_scripts_are_corrected_after_the_draft_was_filled(self):
        def walk():
            self.steps(1, 2, 3, 4, 5, 6)
            self.commit("second", "words that came later")
            self.run_block(self.of("## 5. ", 0))
            self.run_block(self.of("## 5. ", 1), good=False)
            self.empty_draft()
            self.take_scripts()
            self.step(5)
            self.run_block(self.of("## 6. ", 0))
            self.assertEqual(self.run_block(self.of("## 6. ", 1), good=False).strip(), "compare: licenses/sources/release-scripts.tar")
            self.record_again()
            self.assertIn("by the scripts second", self.compared())
            old, = [n for n in os.listdir(self.work()) if n.startswith("candidate-until-")]
            both = self.of("## 6. ", 1).replace("--tested ", '--tested "$WORK/%s/collection.json" --tested ' % old)
            self.run_block(both, good=False)
            self.run_block(self.of("## 6. ", 2))
            self.steps(7, 8)
        self.in_every_shell(walk)

    def test_another_program_with_the_same_scripts(self):
        def walk():
            self.steps(1, 2, 3, 4)
            self.keep(program="p2")
            self.step(5)
            self.run_block(self.of("## 6. ", 0))
            self.assertIn("a program that was not tested", self.run_block(self.of("## 6. ", 1), good=False))
            self.assertIn("linux", self.run_block(self.of("## When a step fails", 2)))
            self.record_again()
            self.compared()
            old, = [n for n in os.listdir(self.work()) if n.startswith("candidate-until-")]
            self.run_block(self.of("## 6. ", 1).replace("--tested ", '--tested "$WORK/%s/collection.json" --tested ' % old))
            self.run_block(self.of("## 6. ", 2))
            self.steps(7, 8)
        self.in_every_shell(walk)

    def test_the_scripts_are_corrected_after_the_publication(self):
        """The way of B2 a: step 9 is step 8 a day later, in a shell that has only the file."""
        def walk():
            self.steps(1, 2, 3, 4, 5, 6, 7)
            self.commit("second", "words that came later")
            self.run_block(self.of("## 8. ", 0))
            self.run_block(self.of("## 8. ", 1), good=False)
            self.take_scripts()
            self.step(8)
            self.step(8)
            self.assertEqual([r["good"] for r in self.held()["runs"].values() if r.get("mode") == "verify-published" or not r["good"]], [False, True, True])
        self.in_every_shell(walk)

    def test_step_2_never_takes_the_run_that_filled_the_draft(self):
        """Repeated after the release, it still finds the candidate; and a record of the attaching run is refused."""
        def walk():
            self.steps(1, 2, 3, 4, 5, 6)
            shutil.rmtree(self.work("candidate"))
            self.step(2)
            self.compared()
            shutil.copy(self.work("attached", "collection.json"), self.work("candidate", "collection.json"))
            self.assertIn("no run vouches for itself", self.run_block(self.of("## 6. ", 1), good=False))
            shutil.rmtree(self.work("candidate"))
            self.steps(7, 8, 2)
            self.compared()
        self.in_every_shell(walk)

    def test_a_run_that_the_command_did_not_name(self):
        """The guide has the reader add the number to the file by hand."""
        self.assertIn("add the line `ATTACH=` with that number to the file `values`", read_text(os.path.join(ROOT, PAGE)))

        def walk():
            self.steps(1, 2, 3, 4)
            self.keep(broken=["the address of a new run"])
            self.run_block(self.of("## 5. ", 0), good=False)
            self.assertNotIn("ATTACH=", read_text(self.work("values")))
            with open(self.work("values"), "a") as f:
                f.write("ATTACH=%s\n" % max(self.held()["runs"], key=int))
            self.keep(broken=[])
            self.run_block(self.of("## 5. ", 1))
            self.steps(6, 7, 8)
        self.in_every_shell(walk)

    def test_a_home_with_a_space_in_its_name(self):
        self.home = self.env["HOME"] = os.path.join(self.dir, "a home")
        os.mkdir(self.home)
        self.candidate()
        self.steps(1, 2, 3, 4, 5, 6, 7, 8)


if __name__ == "__main__":
    unittest.main()
