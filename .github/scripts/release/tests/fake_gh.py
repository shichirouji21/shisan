"""In the place of `gh` when test_procedure.py walks the guide: runs, artifacts and one release, kept in a file. A run is
decided by preflight.py, as on GitHub, and fails there when it is refused. A download overwrites nothing, like the real one."""

import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import preflight
from common import Refused

STATE, ORIGIN = os.environ["GH_STATE"], os.environ["GH_ORIGIN"]


def commit(name):
    return subprocess.run(["git", "-C", ORIGIN, "rev-parse", "--verify", "-q", name + "^{commit}"], stdout=subprocess.PIPE).stdout.decode().strip()


def commit_of_tag(tag):
    found = commit("refs/tags/" + tag)
    if not found:
        raise Refused("no such tag: " + tag)
    return found


def start(state, argv):
    """A run of the workflow on `main`. It exists also when it is refused."""
    names = {"action": "action", "release_tag": "tag", "expected_source_sha": "source", "expected_tooling_sha": "tooling", "expected_manifest_sha256": "manifest"}
    inputs = dict(argv[i + 1].split("=", 1) for i, a in enumerate(argv) if a == "-f")
    given = dict({k: "" for k in names.values()}, event="workflow_dispatch", repository=argv[argv.index("-R") + 1], ref="refs/heads/" + argv[argv.index("--ref") + 1], sha=commit("refs/heads/main"), default_branch="main",
                 pr_sha="", pr_repo="", waive_age=False, **{names[k]: v for k, v in inputs.items()})
    # The title is the workflow's `run-name`.
    run, number = {"attempt": 1, "good": False, "commit": given["sha"], "title": "%s %s" % (given["action"], given["tag"])}, str(state["next"])
    state["next"] += 1
    state["runs"][number] = run
    try:
        d = preflight.decide(given, commit_of_tag)
    except Refused:
        return number
    run.update(mode=d["mode"], made={"source": d["source_sha"], "tooling": d["tooling_sha"], "program": state["program"]})
    release = state["release"]
    if d["mode"] == "build-and-attach":
        if not release or not release["draft"] or release["assets"]:
            return number
        release["assets"] = {"bundle.json": run["made"], "SHA256SUMS": "sums"}
    if d["mode"] == "verify-published" and (not release or release["draft"]):
        return number
    run["good"] = True
    return number


def download(state, argv):
    number, name, into = argv[2], argv[argv.index("-n") + 1], argv[argv.index("-D") + 1]
    made = state["runs"][number]["made"]
    made = dict(made, run=number)
    held = {"collection-1": {"collection.json": dict(made, receipts={"linux-x64": {"tools": {}}})}, "release-bundle-1": {"bundle.json": made, "SHA256SUMS": "sums"}}.get(name)
    if number in state["expired"] or held is None:
        sys.exit("no valid artifacts found to download")
    os.makedirs(into, exist_ok=True)
    for file, content in held.items():
        path = os.path.join(into, file)
        if os.path.exists(path):
            sys.exit("error extracting %r: openat %s: file exists" % (file, file))
        with open(path, "w") as f:
            f.write(json.dumps(content))


def main(argv):
    with open(STATE) as f:
        state = json.load(f)
    what, release = " ".join(argv[:2]), state["release"]
    if what == "auth token":
        print("made-up-token")
    elif what == "release list":
        print("" if not release else "%s\t%s" % (release["tag"], "Draft" if release["draft"] else "Latest"))
    elif what == "run list":
        found = [n for n, r in state["runs"].items() if r["commit"] == argv[argv.index("--commit") + 1] and (r["good"] or "--status" not in argv)]
        chosen = re.search(r'select\(\.displayTitle \| test\("([^"]+)"\)\)\]\[0\]', argv[argv.index("--jq") + 1]) if "--jq" in argv else None
        found = [n for n in sorted(found, key=int, reverse=True) if not chosen or re.search(chosen.group(1), state["runs"][n]["title"])]
        print("\n".join(found[:1] or ["null"]) if "--jq" in argv else "\n".join(found))
    elif what == "run view":
        print(state["runs"][argv[2]]["attempt"])
    elif what == "run watch":
        sys.exit(0 if state["runs"][argv[2]]["good"] else 1)
    elif what == "run download":
        download(state, argv)
    elif what == "workflow run":
        number = start(state, argv)
        print("" if state["broken"] else "https://github.com/%s/actions/runs/%s" % (argv[argv.index("-R") + 1], number))
    elif what == "release create":
        if release or not commit("refs/tags/" + argv[2]):
            sys.exit("there is a release, or no such tag")
        with open(argv[argv.index("--notes-file") + 1]) as f:
            state["release"] = {"id": 77, "tag": argv[2], "draft": True, "notes": f.read(), "assets": {}}
    elif what == "release view":
        names = sorted(release["assets"])
        print("\n".join((["true" if release["draft"] else "false"] if re.search("isDraft", " ".join(argv)) else []) + names))
    elif what == "release delete-asset":
        del release["assets"][argv[3]]
    elif what == "release edit":
        release["draft"] = False
    else:
        sys.exit("fake_gh.py does not know: %s" % " ".join(argv))
    with open(STATE, "w") as f:
        json.dump(state, f)


if __name__ == "__main__":
    main(sys.argv[1:])
