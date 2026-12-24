"""The commands that the documents give, to run them as a reader would.

  python3 documented.py CHECKOUT
      lists every shell and Nix block of README.md and docs/: its number, page, heading and first line"""

import glob
import os
import re
import sys

from common import read_text, require

REPOSITORY = "shichirouji21/shisan"
# Where the commands stand that the verification of a release runs.
BY_HAND = ("docs/installation.md", "## A release archive by hand")
PINNED = ("docs/installation.md", "## mise, a fixed version")
UNPINNED = ("README.md", "### Imperative (mise)")


def may_waive(repository):
    """Whether mise's age limit may be lifted there: in a scratch repository, which has "rehearsal" in its name. Never in
    the real one, however it is spelled; GitHub does not tell upper from lower case."""
    form = re.fullmatch(r"[A-Za-z0-9-]+/([A-Za-z0-9._-]+)", repository)
    return bool(form) and repository.casefold() != REPOSITORY.casefold() and "rehearsal" in form.group(1).casefold()


def commands(text, heading):
    """The shell blocks of the section under exactly this heading."""
    lines = text.splitlines()
    require(lines.count(heading) == 1, "%d headings %r" % (lines.count(heading), heading))
    level = len(heading) - len(heading.lstrip("#"))
    section, fenced = [], False
    for line in lines[lines.index(heading) + 1:]:
        if not fenced and re.match(r"#{1,%d} " % level, line):
            break
        fenced ^= line.startswith("```")
        section.append(line)
    blocks = re.findall(r"^```sh\n(.*?)^```$", "\n".join(section) + "\n", re.M | re.S)
    require(blocks and all(b.strip() for b in blocks), "no commands under %r" % heading)
    return blocks


def for_repository(text, repository):
    """The commands with another repository in the place of the real one (a rehearsal), and nothing else changed."""
    require(REPOSITORY in text, "the commands do not name %s" % REPOSITORY)
    return text.replace(REPOSITORY, repository)


def blocks(checkout):
    """Every fenced shell or Nix block of the README and the pages under docs/: (page, heading, language, text)."""
    found = []
    pages = [os.path.join(checkout, "README.md")] + sorted(glob.glob(os.path.join(checkout, "docs/**/*.md"), recursive=True))
    for page in pages:
        heading, language, held = "", None, []
        for line in read_text(page).splitlines():
            fence = re.match(r" *```(\w*)", line)
            if fence and language is None:
                language, held = fence.group(1), []
            elif fence:
                if language in ("bash", "sh", "shell", "zsh", "nix", "console"):
                    found.append((os.path.relpath(page, checkout), heading, language, "\n".join(held) + "\n"))
                language = None
            elif language is not None:
                held.append(line)
            elif re.match(r"#{1,6} ", line):
                heading = line
    return found


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    for number, (page, heading, language, text) in enumerate(blocks(sys.argv[1]), 1):
        print("%2d  %s  %s  (%s)  %s" % (number, page, heading, language, text.strip().splitlines()[0]))
