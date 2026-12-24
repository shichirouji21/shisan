"""Turns the checked archives of one run into the files of a release: one archive for each target, and SHA256SUMS.

  python3 collect.py --input DIR --bundle DIR --evidence DIR --source CHECKOUT --source-sha SHA --tooling-sha SHA
                     --tag vX.Y.Z --state candidate|tagged --run RUN_JSON

--input has one directory for each target, with that target's archive and its receipt, as their jobs left them.
They are taken only together: the same run and attempt, commits, tag and state, one for each target, and bytes
that are still those of the receipt. Receipts of different attempts of a run are not combined: a run in which one
target failed is run again as a whole. A receipt has to name every check that belongs to its target, and the static
checks are made again here on each archive. The receipts go to --evidence."""

import argparse
import json
import os
import re
import shutil
import sys
import tempfile

import archive
import build
import controls
import live
import package
import runtime
import verify
from common import PRODUCT, TARGETS, Refused, read_text, require, sha256_file, write_json, write_text

SHA256 = re.compile(r"[0-9a-f]{64}")
# Fewer tests than this were not the whole suite.
SUITE = 250


def manifest(digests):
    """SHA256SUMS: {name: digest}, in the order of the names."""
    return "".join("%s  %s\n" % (digests[n], n) for n in sorted(digests))


def read_manifest(text, tag):
    """The digests of a SHA256SUMS that names exactly the archive of each target, once."""
    digests = {}
    for line in text.splitlines():
        found = re.fullmatch(r"([0-9a-f]{64})  ([A-Za-z0-9][A-Za-z0-9._-]*)", line)
        require(found and found.group(2) not in digests, "SHA256SUMS has the line %r" % line)
        digests[found.group(2)] = found.group(1)
    require(sorted(digests) == sorted(package.asset_name(tag, t) for t in TARGETS), "SHA256SUMS names %s" % (", ".join(sorted(digests)) or "nothing"))
    require(text == manifest(digests), "SHA256SUMS is not in its form")
    return digests


def check_receipt(receipt, target, expected):
    require(isinstance(receipt, dict), "the receipt for %s is no receipt" % target)
    name = package.asset_name(expected["tag"], target)
    wanted = dict(expected, product=PRODUCT, target=target, archive=name)
    wrong = sorted(k for k, v in wanted.items() if receipt.get(k) != v)
    require(not wrong, "the receipt for %s is about something else: %s" % (target, ", ".join("%s is %s" % (k, json.dumps(receipt.get(k), sort_keys=True)) for k in wrong)))
    require(isinstance(receipt.get("sha256"), str) and SHA256.fullmatch(receipt["sha256"]), "the receipt for %s has no checksum" % target)
    members = receipt.get("members")
    require(isinstance(members, dict) and {verify.PROGRAM, package.RECORD} <= set(members) and all(isinstance(d, str) and SHA256.fullmatch(d) for d in members.values()), "the receipt for %s does not name the files of the archive" % target)
    build.check_tools(receipt.get("tools"), target)
    check_checks(receipt.get("checks"), target)


def check_checks(checks, target):
    """Refuses a list of checks that is not all of them, by their names."""
    lacks = lambda what: "the receipt for %s does not show all checks: %s" % (target, what)
    names = lambda v: isinstance(v, list) and all(isinstance(n, str) and n for n in v) and len(set(v)) == len(v)
    require(isinstance(checks, dict) and set(checks) == {"files", "places", "controls", "suite", "relinked", "runtime", "live"}, lacks("the parts"))
    require(checks["files"] == "passed", lacks("the files"))
    require(names(checks["places"]), lacks("the places of the build"))
    try:
        verify.check_place_names(checks["places"], target)
    except Refused as e:
        raise Refused(lacks(str(e)))
    require(checks["controls"] == controls.names(target), lacks("the planted faults"))
    require(checks["relinked"] == list(runtime.RELINKED), lacks("the relinked program"))
    suite, ran = checks["suite"], checks["runtime"]
    require(names(suite) and len(suite) >= SUITE, lacks("the whole suite"))
    executable = [n for n in suite if n.startswith(runtime.EXECUTABLE)]
    places = [name for name, _image in runtime.places(target)]
    require(isinstance(ran, dict) and sorted(ran) == sorted(places), lacks("the places"))
    for place in places:
        wanted = {"commands": list(runtime.COMMANDS), "trust": list(runtime.TRUST), "suite": executable, "stand-in": list(runtime.STAND_IN)}
        wrong = sorted(k for k in wanted if not isinstance(ran[place], dict) or ran[place].get(k) != wanted[k])
        require(executable and not wrong and set(ran[place]) == set(wanted), lacks("%s: %s" % (place, ", ".join(wrong) or "other parts")))
    try:
        live.check_summary(checks["live"])
    except Refused as e:
        raise Refused(lacks(str(e)))


def examine_with(checkout, expected):
    """The static checks of verify.py on an archive, whatever system it is for."""
    def examine(path, target):
        with tempfile.TemporaryDirectory() as d:
            tree = os.path.join(d, "tree")
            archive.unpack(path, tree)
            info = verify.check_tree(tree, target, expected["tag"][1:], expected["state"], expected["source_sha"], expected["tooling_sha"], checkout)
            return verify.members(tree), info["tools"]
    return examine


def collect(source, bundle, evidence, expected, examine):
    found = sorted(os.listdir(source))
    require(found == sorted(TARGETS), "the input is for %s; exactly %s is needed" % (", ".join(found) or "nothing", ", ".join(TARGETS)))
    taken, receipts = {}, {}
    for target in TARGETS:
        directory, name = os.path.join(source, target), package.asset_name(expected["tag"], target)
        held = sorted(os.listdir(directory))
        require(held == [name, name + ".receipt.json"], "%s left %s" % (target, ", ".join(held) or "nothing"))
        try:
            receipt = json.loads(read_text(os.path.join(directory, name + ".receipt.json")))
        except ValueError as e:
            raise Refused("the receipt for %s cannot be read: %s" % (target, e))
        check_receipt(receipt, target, expected)
        digest = sha256_file(os.path.join(directory, name))
        require(digest == receipt["sha256"], "the archive for %s is not the one that was checked" % target)
        members, tools = examine(os.path.join(directory, name), target)
        require(members == receipt["members"], "the files in the archive for %s are not those of its receipt" % target)
        require(tools == receipt["tools"], "the archive for %s was built with other tools than its receipt says" % target)
        taken[name], receipts[target] = digest, receipt
    require(len(set(taken.values())) == len(TARGETS), "two targets have the same archive")
    suites = {t: receipts[t]["checks"]["suite"] for t in TARGETS}
    different = sorted(set.union(*map(set, suites.values())) - set.intersection(*map(set, suites.values())))
    require(not different, "the test suites of the targets are not the same: %s" % ", ".join(different[:3]))
    os.makedirs(bundle)
    for target in TARGETS:
        name = package.asset_name(expected["tag"], target)
        shutil.copy(os.path.join(source, target, name), os.path.join(bundle, name))
    write_text(os.path.join(bundle, "SHA256SUMS"), manifest(taken))
    digests = check_bundle(bundle, expected["tag"])
    require(digests == taken, "the bundle changed while it was made")
    summary = dict(expected, manifest_sha256=sha256_file(os.path.join(bundle, "SHA256SUMS")), archives=taken, receipts=receipts)
    write_json(os.path.join(evidence, "collection.json"), summary)
    return summary


def check_bundle(directory, tag):
    """The digests of a bundle's archives; it must be exactly the files of a release, and each what SHA256SUMS says."""
    names = sorted(os.listdir(directory))
    require(names == sorted([package.asset_name(tag, t) for t in TARGETS] + ["SHA256SUMS"]), "the bundle holds %s" % ", ".join(names))
    digests = read_manifest(read_text(os.path.join(directory, "SHA256SUMS")), tag)
    for name, digest in digests.items():
        require(sha256_file(os.path.join(directory, name)) == digest, "%s is not what SHA256SUMS says" % name)
    return digests


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("input", "bundle", "evidence", "source", "source-sha", "tooling-sha", "tag", "run"):
        ap.add_argument("--" + name, required=True)
    ap.add_argument("--state", choices=("candidate", "tagged"), required=True)
    a = ap.parse_args()
    try:
        expected = {"tag": a.tag, "state": a.state, "source_sha": a.source_sha, "tooling_sha": a.tooling_sha, "run": json.loads(a.run)}
        package.check_source(a.source, a.source_sha)
        summary = collect(a.input, a.bundle, a.evidence, expected, examine_with(os.path.abspath(a.source), expected))
        print(read_text(os.path.join(a.bundle, "SHA256SUMS")) + "SHA256SUMS itself: " + summary["manifest_sha256"])
    except Refused as e:
        sys.exit("collect: %s" % e)


if __name__ == "__main__":
    main()
