"""Checks a finished archive on the platform it is for and writes a receipt for its bytes.

  python3 check.py --archive FILE --source CHECKOUT --source-sha SHA --tooling-sha SHA --tag vX.Y.Z
                   --state candidate|tagged --build DIR --evidence DIR --run RUN_JSON [--no-live]

--build is the directory that package.py filled. --run is a JSON object that says which run this is (repository,
workflow run, attempt, mode); it goes into the receipt as it is. What was unpacked from the archive is what is
checked and run, and the archive has the same checksum before and after. No receipt is written unless every check
ran and passed; what was seen until a failure is in the evidence. A check starts without a receipt and with an empty
directory for the evidence, and the record of the build has to name the program that was unpacked and every file of the
build that the checks use. --no-live leaves out the checks that ask the
providers (live.py) and therefore writes no receipt either."""

import argparse
import gzip
import json
import os
import re
import shutil
import sys
import tempfile
import time

import archive
import binary
import build
import collect
import controls
import live
import package
import pins
import runtime
import verify
from common import PRODUCT, Refused, host_target, require, sha256_file, write_json, write_text


def check_relinked(out, shipped, place, scratch, version):
    """The program that was linked with a changed GMP runs that GMP, and neither program has another one."""
    program = os.path.join(scratch, "relinked-shisan")
    shutil.copy(os.path.join(out, "relinked/shisan"), program)
    env = {"HOME": scratch, package.MARKER_ASKED: "1"}
    said = (0, "shisan %s\n" % version)
    runtime.expect("the program linked with a changed GMP", place.run(env, [program, "--version"]), said + (package.MARKER + "\n",))
    runtime.expect("the shipped program", place.run(env, [shipped, "--version"]), said + ("",))
    for which, path in (("shipped", os.path.join(out, "shisan.map")), ("relinked", os.path.join(out, "relinked/shisan.map"))):
        with open(path, encoding="utf-8", errors="replace") as f:
            members = set(re.findall(r"libHSghc-bignum-[^/ ]*\.a\(([^)]+)\)", f.read()))
        require(members and members <= build.BIGNUM_OWN, "the %s program has another GMP from GHC's own library" % which)
    require(not binary.read_program(program).deferred, "the relinked program lacks code that it needs")
    return list(runtime.RELINKED)


def suite_and_relinked(target, version, scratch, tree, out, checkout):
    """Every test of the repository against the packages of the lock, on this platform; and the relinked program."""
    base = os.path.join(scratch, "full")
    os.makedirs(base)
    suite = os.path.join(base, "shisan-test")
    shutil.copy(os.path.join(out, "shisan-test"), suite)
    name, image = runtime.places(target)[0]
    with runtime.Place(name, image, scratch, checkout, runtime.LOOPBACK) as place:
        relinked = check_relinked(out, os.path.join(tree, verify.PROGRAM), place, scratch, version)
        names = runtime.check_suite(place, base, tree, suite, checkout, None)
    return names, relinked


# What the checks use of the directory that the build left.
USED = ("shisan-test", "shisan.map", "plan.json", "relinked/shisan", "relinked/shisan.map")


def check_record(out, target, members):
    """The directory of the build is that of this archive: its record names the program and the source that were unpacked,
    and every file that is used from it. So nothing that an earlier run or another build left there can stand in for it."""
    with open(os.path.join(out, "build-info.json"), encoding="utf-8") as f:
        record = json.load(f)
    files = record.get("sha256") if isinstance(record, dict) else None
    require(isinstance(files, dict), "the record of the build has no checksums")
    for what, held, expected in (("target", record.get("target"), target), ("network", record.get("network_denied") is True, True), ("source of GMP", record.get("gmp_source_sha256"), pins.GMP_SHA256),
                                 ("source of Shisan", record.get("source_archive_sha256"), members["licenses/sources/" + package.SOURCE]), ("program", files.get(PRODUCT), members[verify.PROGRAM])):
        require(held == expected, "the record of the build is of something else, by its %s: %s, not %s" % (what, held, expected))
    other = [name for name in USED if not os.path.isfile(os.path.join(out, name)) or sha256_file(os.path.join(out, name)) != files.get(name)]
    require(not other, "the build left other files than its record says: %s" % ", ".join(other))
    return record


def check(a, evidence, say):
    target, version = host_target(), a.tag[1:]
    file = os.path.abspath(a.archive)
    require(os.path.basename(file) == package.asset_name(a.tag, target), "%s is not the archive for %s" % (os.path.basename(file), target))
    checkout, out = os.path.abspath(a.source), os.path.join(os.path.abspath(a.build), "out")
    package.check_source(checkout, a.source_sha)
    before = sha256_file(file)
    # Not below the directory of a user or a build: the paths of a test are in what it prints.
    scratch = os.path.realpath(tempfile.mkdtemp(prefix="shisan-check-", dir=os.environ.get("RUNNER_TEMP")))
    try:
        tree = os.path.join(scratch, "unpacked")
        archive.unpack(file, tree)
        static = lambda t: verify.check_tree(t, target, version, a.state, a.source_sha, a.tooling_sha, checkout)
        info = static(tree)
        members = verify.members(tree)
        record = check_record(out, target, members)
        places = verify.check_places(record.get("places"), target)
        say("the files of the archive")
        planted = controls.run_controls(tree, file, out, build.WORK[target.split("-")[0]], scratch, target, static)
        write_text(os.path.join(evidence, "controls.txt"), "".join("refused as it should be: %s\n" % n for n in planted))
        say("%d planted faults refused" % len(planted))
        runtime.fetch_images(target, os.path.join(evidence, "images.jsonl"))
        ran = runtime.check_all(tree, target, version, scratch, os.path.join(out, "shisan-test"), checkout)
        say("runs without a network in: %s" % ", ".join(ran))
        names, relinked = suite_and_relinked(target, version, scratch, tree, out, checkout)
        write_text(os.path.join(evidence, "tests.txt"), "\n".join(sorted(names)) + "\n")
        say("%d tests of the whole suite; relinked: %s" % (len(names), ", ".join(relinked)))
        # Last, so that nothing is asked of the providers for an archive that fails anyway.
        reached = None if a.no_live else live.check(tree, checkout, scratch, os.path.join(evidence, "live.json"))
        require(static(tree) == info and verify.members(tree) == members, "the unpacked files changed while they were checked")
        require(check_record(out, target, members) == record, "the record of the build changed while it was used")
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    package.check_source(checkout, a.source_sha)
    require(sha256_file(file) == before, "the archive changed while it was checked")
    if a.no_live:
        return None
    say("live: %s" % ", ".join("%s: %s" % h for h in reached["hosts"].items()))
    receipt = {"product": PRODUCT, "archive": os.path.basename(file), "sha256": before, "target": target, "tag": a.tag, "state": a.state,
               "source_sha": a.source_sha, "tooling_sha": a.tooling_sha, "run": json.loads(a.run), "members": members, "tools": info["tools"],
               "checks": {"files": "passed", "places": places, "controls": planted, "suite": names, "relinked": relinked, "runtime": ran, "live": reached}}
    # What collect.py will ask of it.
    collect.check_receipt(receipt, target, {k: receipt[k] for k in ("tag", "state", "source_sha", "tooling_sha", "run")})
    return receipt


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("archive", "source", "source-sha", "tooling-sha", "tag", "build", "evidence", "run"):
        ap.add_argument("--" + name, required=True)
    ap.add_argument("--state", choices=("candidate", "tagged"), required=True)
    ap.add_argument("--no-live", action="store_true")
    a = ap.parse_args()
    evidence, started = os.path.abspath(a.evidence), time.time()
    # Nothing that an earlier run left can be taken for a result of this one.
    os.makedirs(evidence, exist_ok=True)
    if os.path.lexists(a.archive + ".receipt.json") or os.listdir(evidence):
        sys.exit("check: there is a receipt beside the archive already, or something in %s; a check starts without either" % evidence)

    def say(what):
        print("%4d s  %s" % (time.time() - started, what), flush=True)
    try:
        for name in ("build.log", "build-info.json", "observed.tsv", "plan.json", "acquisitions.jsonl"):
            if os.path.exists(os.path.join(a.build, "out", name)):
                shutil.copy(os.path.join(a.build, "out", name), evidence)
        if os.path.exists(os.path.join(a.build, "out/shisan.map")):
            with open(os.path.join(a.build, "out/shisan.map"), "rb") as f, gzip.open(os.path.join(evidence, "shisan.map.gz"), "wb", 6) as packed:
                shutil.copyfileobj(f, packed)
        receipt = check(a, evidence, say)
        if receipt:
            write_json(a.archive + ".receipt.json", receipt)
            print("%s  %s" % (receipt["sha256"], receipt["archive"]))
        else:
            print("without the live checks this is no receipt")
    except Exception as e:
        write_text(os.path.join(evidence, "failure.txt"), "%s\n" % (e if isinstance(e, Refused) else "%s: %s" % (type(e).__name__, e)))
        if isinstance(e, Refused):
            sys.exit("check: %s" % e)
        raise


if __name__ == "__main__":
    main()
