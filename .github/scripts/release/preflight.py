"""Decides what a run of the release workflow is for, before anything is built, and refuses everything else.

  python3 preflight.py decide   reads the variables of the workflow's step (see `read`), prints NAME=VALUE lines
  python3 preflight.py source CHECKOUT vX.Y.Z|""
                                checks the source to be released and prints release_tag=vX.Y.Z

Modes:
  build             archives of the pull request's head, of the commit the run was started on, or of a tag
  build-and-attach  archives of a tag for its empty draft; from the default branch only, with both commits named
  verify-published  a public release from outside; from the default branch only, with the kept checksum as well"""

import os
import re
import sys

import documented
import github
import inventory
import lock
import package
from common import PRODUCT, Refused, read_text, require

MODES = ("build", "build-and-attach", "verify-published")
COMMIT = re.compile(r"[0-9a-f]{40}")


def decide(given, commit_of_tag):
    """What this run does. `commit_of_tag` asks GitHub for the commit of an annotated tag."""
    event, head = given["event"], given["sha"]
    if event == "pull_request":
        require(not any(given[k] for k in ("action", "tag", "source", "tooling", "manifest", "waive_age")), "a pull request brings no inputs")
        require(COMMIT.fullmatch(given["pr_sha"]) and given["pr_repo"], "the pull request has no head")
        return {"mode": "build", "state": "candidate", "source_sha": given["pr_sha"], "source_repo": given["pr_repo"], "tooling_sha": given["pr_sha"], "tooling_repo": given["pr_repo"], "waive_age": ""}
    require(event == "workflow_dispatch", "no run for the event %s" % event)
    mode, tag = given["action"], given["tag"]
    require(mode in MODES, "no such action: %r" % mode)
    require(COMMIT.fullmatch(head), "the run has no commit")
    for name in ("source", "tooling"):
        require(not given[name] or COMMIT.fullmatch(given[name]), "expected_%s_sha is no full commit" % name)
    require(not given["tooling"] or given["tooling"] == head, "this run has the scripts of %s, not of %s" % (head, given["tooling"]))
    require(not given["waive_age"] or mode == "verify-published", "waive_age is for verify-published")
    require(not given["manifest"] or mode == "verify-published", "expected_manifest_sha256 is for verify-published")
    if mode != "build":
        require(given["ref"] == "refs/heads/" + given["default_branch"], "%s runs from %s only, not from %s" % (mode, given["default_branch"], given["ref"]))
        require(tag and given["source"] and given["tooling"], "%s needs release_tag, expected_source_sha and expected_tooling_sha" % mode)
    if mode == "verify-published":
        require(re.fullmatch(r"[0-9a-f]{64}", given["manifest"]), "verify-published needs expected_manifest_sha256, kept from before the publication")
        require(not given["waive_age"] or documented.may_waive(given["repository"]), "the age limit is not waived for %s" % given["repository"])
    source = head
    if tag:
        require(re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag), "not a release tag: %r" % tag)
        source = commit_of_tag(tag)
    require(COMMIT.fullmatch(source), "the source is no commit")
    require(not given["source"] or given["source"] == source, "the source is %s, not %s" % (source, given["source"]))
    return {"mode": mode, "state": "tagged" if tag else "candidate", "source_sha": source, "source_repo": given["repository"], "tooling_sha": head, "tooling_repo": given["repository"],
            "waive_age": "yes" if given["waive_age"] else ""}


def read(env):
    names = {"event": "GITHUB_EVENT_NAME", "repository": "GITHUB_REPOSITORY", "ref": "GITHUB_REF", "sha": "GITHUB_SHA", "default_branch": "DEFAULT_BRANCH", "pr_sha": "PR_HEAD_SHA",
             "pr_repo": "PR_HEAD_REPO", "action": "INPUT_ACTION", "tag": "INPUT_TAG", "source": "INPUT_SOURCE_SHA", "tooling": "INPUT_TOOLING_SHA", "manifest": "INPUT_MANIFEST", "waive_age": "INPUT_WAIVE_AGE"}
    given = {k: env.get(v, "") for k, v in names.items()}
    require(given["waive_age"] in ("", "false", "true"), "waive_age is %r" % given["waive_age"])
    given["waive_age"] = given["waive_age"] == "true"
    return given


# ------------------------------------------------------------------ the source

def changelog_section(text, version):
    """The notes of a version: what stands under its heading, which is there once."""
    lines = text.splitlines()
    heading = "## " + version
    require(lines.count(heading) == 1, "CHANGELOG.md has %d headings %r" % (lines.count(heading), heading))
    section = []
    for line in lines[lines.index(heading) + 1:]:
        if re.match(r"## ", line):
            break
        section.append(line)
    notes = "\n".join(section).strip()
    require(notes, "CHANGELOG.md says nothing under %r" % heading)
    return notes + "\n"


def check_versions(checkout, version):
    """Every place that names the version of this release names this one, and the sections that the release reads are
    there and are not empty."""
    file = lambda name: read_text(os.path.join(checkout, name))
    changelog, readme, guide = file("CHANGELOG.md"), file("README.md"), file(documented.BY_HAND[0])
    changelog_section(changelog, version)
    first = [l for l in changelog.splitlines() if l.startswith("## ")][:2]
    require(first == ["## Unreleased", "## " + version], "CHANGELOG.md begins with %s" % " and ".join(first))
    badge = re.findall(r"img\.shields\.io/badge/version-([^)\s]*?)-\w+\)", readme)
    require(badge == [version], "the version badge of the README says %s" % (badge or "nothing"))
    require(re.findall(r"!\[Version ([^\]]*)\]", readme) == [version], "the text of the README's version badge names another version")
    by_hand = "\n".join(documented.commands(guide, documented.BY_HAND[1]))
    require(re.findall(r"^version=(.*)$", by_hand, re.M) == [version], "the guide installs another version by hand")
    named = set(re.findall(r"shisan-v?(\d+\.\d+\.\d+)", readme + guide))
    require(named <= {version}, "the pages name archives of other versions: %s" % ", ".join(sorted(named - {version})))
    pinned = "".join(documented.commands(guide, documented.PINNED[1]))
    require(pinned == "mise use -g github:%s@%s\n" % (documented.REPOSITORY, version), "the guide's fixed version is another one: %s" % pinned)
    unpinned = "".join(documented.commands(readme, documented.UNPINNED[1]))
    require(unpinned == "mise use -g github:%s\n" % documented.REPOSITORY, "the README's mise command is another one: %s" % unpinned)
    check_program_version(checkout, version)


# The tests that expect a version of the program, and how each writes it.
EXPECTATIONS = {"test/Test/App.hs": r"shisan (\d+\.\d+\.\d+)\\n", "test/Test/Executable.hs": r"shisan (\d+\.\d+\.\d+)\\n", "test/Test/Http.hs": r"shisan/(\d+\.\d+\.\d+)"}
ANY_VERSION = re.compile(r"shisan[ /@-]v?(\d+\.\d+\.\d+)")


def check_program_version(checkout, version):
    """What the program will say of itself, before anything is built: the tests expect this version, no other file names
    one, and the program and Nix take it from the Cabal file."""
    file = lambda name: read_text(os.path.join(checkout, name))
    for name, form in EXPECTATIONS.items():
        found = set(re.findall(form, file(name)))
        require(found == {version}, "%s expects the version %s" % (name, ", ".join(sorted(found)) or "in another form"))
    for top in ("src", "app", "test", "nix"):
        for directory, _below, files in os.walk(os.path.join(checkout, top)):
            for path in (os.path.join(directory, f) for f in files if f.endswith((".hs", ".nix", ".txt"))):
                name = os.path.relpath(path, checkout)
                found = ANY_VERSION.findall(read_text(path))
                require(not found or name in EXPECTATIONS, "%s names the version %s and is not known to" % (name, ", ".join(found)))
    nix = file("nix/package.nix")
    require("cabalFile = builtins.readFile ../shisan.cabal;" in nix and 'version = builtins.head (builtins.match ".*\\nversion:[ ]*([0-9.]+)\\n.*" cabalFile);' in nix
            and re.search(r"^ *inherit version src;$", nix, re.M), "nix/package.nix does not take the version from the Cabal file")
    require(re.findall(r"\nversion:[ ]*([0-9.]+)\n", file(PRODUCT + ".cabal")) == [version], "Nix would read another version from the Cabal file")
    source = file("src/Shisan/Version.hs")
    require("import Paths_shisan (version)" in source and "versionText = T.pack (showVersion version)" in source, "the program does not take its version from the Cabal file")


def check_source(checkout, tag):
    version = package.declared_version(checkout)
    require(not tag or tag == "v" + version, "the source declares %s, the tag is %s" % (version, tag))
    check_versions(checkout, version)
    inventory.reviewed(lock.LOCK)
    lock.read_lock()
    package.relinking()
    return "v" + version


def main():
    try:
        if sys.argv[1:] == ["decide"]:
            given = read(os.environ)
            hub = github.GitHub(given["repository"], os.environ.get("GH_TOKEN"))
            for item in decide(given, hub.commit).items():
                print("%s=%s" % item)
        elif len(sys.argv) == 4 and sys.argv[1] == "source":
            print("release_tag=" + check_source(sys.argv[2], sys.argv[3]))
        else:
            sys.exit(__doc__)
    except Refused as e:
        sys.exit("preflight: %s" % e)


if __name__ == "__main__":
    main()
