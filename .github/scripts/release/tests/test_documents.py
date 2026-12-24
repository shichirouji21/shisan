import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

import package
from common import Refused, read_text, write_text

ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../../.."))
PAGES = [os.path.join(ROOT, "README.md"), os.path.join(ROOT, "CHANGELOG.md"), os.path.join(ROOT, ".github/scripts/release/README.md")] + sorted(glob.glob(os.path.join(ROOT, "docs/**/*.md"), recursive=True))


def without_code(text):
    return re.sub(r"^ *```.*?^ *```$", "", text, flags=re.M | re.S)


def anchors(text):
    """The anchors that GitHub gives the headings of a page."""
    found, seen = set(), {}
    for heading in re.findall(r"^#{1,6} (.+)$", without_code(text), re.M):
        plain = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading).replace("`", "").lower()
        slug = re.sub(r"[^\w\- ]", "", plain).replace(" ", "-")
        number = seen.get(slug, 0)
        seen[slug] = number + 1
        found.add(slug if number == 0 else "%s-%d" % (slug, number))
    return found


def broken(page, text):
    """The relative links of a page that lead nowhere."""
    found = []
    for target in re.findall(r"\]\(([^)\s]+)\)", re.sub(r"`[^`\n]*`", "", without_code(text))):
        if re.match(r"[a-z]+:", target):
            continue
        path, _, anchor = target.partition("#")
        file = os.path.normpath(os.path.join(os.path.dirname(page), path)) if path else page
        if not os.path.exists(file) or anchor and anchor not in anchors(read_text(file)):
            found.append(target)
    return found


def unpasteable(text):
    """What a reader's zsh, the shell of macOS, takes otherwise than bash: $NAME:r and the like are modifiers,
    and a comment after an assignment is a command."""
    blocks = re.findall(r"^ *```sh\n(.*?)^ *```$", text, re.M | re.S)
    return [m.group(0) for b in blocks for m in re.finditer(r"\$\w+:[a-zA-Z&]|^\s*\w+=\S*\s+#.*$", b, re.M)]


class Documents(unittest.TestCase):
    def test_the_pages_are_there(self):
        names = {os.path.relpath(p, ROOT) for p in PAGES}
        self.assertLessEqual({"README.md", "docs/installation.md", "docs/releasing.md", "docs/maintainer.md"}, names)

    def test_every_page_of_docs_can_be_reached_from_the_README(self):
        linked = set(re.findall(r"\]\((docs/[^)#]+)", read_text(PAGES[0])))
        self.assertEqual(linked, {os.path.relpath(p, ROOT) for p in PAGES if "/docs/" in p})

    def test_links_and_anchors(self):
        for page in PAGES:
            with self.subTest(os.path.relpath(page, ROOT)):
                self.assertEqual(broken(page, read_text(page)), [])

    def test_code_fences_are_closed_and_named(self):
        for page in PAGES:
            with self.subTest(os.path.relpath(page, ROOT)):
                fences = re.findall(r"^ *```(.*)$", read_text(page), re.M)
                self.assertEqual(len(fences) % 2, 0)
                self.assertTrue(all(fences[0::2]) and not any(fences[1::2]))

    def test_commands_mean_the_same_in_zsh(self):
        for page in PAGES:
            with self.subTest(os.path.relpath(page, ROOT)):
                self.assertEqual(unpasteable(read_text(page)), [])

    def test_the_checks_find_what_they_look_for(self):
        page = PAGES[0]
        self.assertEqual(broken(page, "[a](docs/none.md) [b](docs/installation.md#none) [c](#none) [d](docs/installation.md#systems) [e](https://x/y)"), ["docs/none.md", "docs/installation.md#none", "#none"])
        self.assertEqual(unpasteable('```sh\ngit push origin "$C:refs/heads/main"\nA=   # fill in\nB=1\ngit push "${C}:refs"\n```\n'), ["$C:r", "A=   # fill in"])


class Clean(unittest.TestCase):
    def test_the_documented_commands_leave_a_checkout_that_they_accept(self):
        """The guides call the scripts with a plain python3. Most write __pycache__ beside them, Apple's does not.
        package.py and check.py refuse a checkout with files that git does not know."""
        with tempfile.TemporaryDirectory() as d:
            scripts = ".github/scripts/release"
            os.makedirs(os.path.join(d, scripts))
            shutil.copy(os.path.join(ROOT, ".gitignore"), d)
            for name in os.listdir(os.path.join(ROOT, scripts)):
                if name.endswith((".py", ".tsv", ".json")):
                    shutil.copy(os.path.join(ROOT, scripts, name), os.path.join(d, scripts))
            git = lambda *a: subprocess.run(["git", "-C", d, "-c", "user.name=x", "-c", "user.email=x@example.invalid", "-c", "commit.gpgsign=false", *a], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True).stdout.decode().strip()
            git("init", "-q")
            git("add", "-A")
            git("commit", "-q", "-m", "x")
            plain = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
            subprocess.run([sys.executable, os.path.join(d, scripts, "package.py"), "--help"], env=plain, stdout=subprocess.PIPE, check=True)
            # What the others write, whatever this one does.
            write_text(os.path.join(d, scripts, "__pycache__/common.cpython-313.pyc"), "x")
            package.check_source(d, git("rev-parse", "HEAD"))
            write_text(os.path.join(d, scripts, "more.py"), "")
            with self.assertRaises(Refused):
                package.check_source(d, git("rev-parse", "HEAD"))


if __name__ == "__main__":
    unittest.main()
