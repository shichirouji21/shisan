"""Compares the archives of a release, file by file, with those that were tested before.

  python3 compare.py --tested COLLECTION_JSON [--tested ...] --bundle DIR --tag vX.Y.Z

COLLECTION_JSON is the record of a run that built and checked the same commit with the same scripts (collection.json);
its receipts have the checksum of every file of each archive. An archive holds the scripts that made it, so a record from
before a correction of the scripts does not fit. The rule, for each target:

  bin/shisan                   equal to the program of one of the tested runs
  licenses/BUILD-INFO.json     may differ: it records its own build, and says that it is of this commit
  every other file             equal in all of them, and no file more or less

Anything else ends with an error and says what differs. The same commit is no proof: two builds of it can give other
bytes. A program that nobody tested is neither good nor bad; somebody has to look before it is published."""

import argparse
import json
import os
import sys
import tempfile

import archive
import collect
import package
import verify
from common import TARGETS, Refused, read_text, require


def differences(held, tested):
    """What of an archive is not as the rule wants it; both sides are {path: checksum}, `tested` a list of them."""
    wrong = []
    for path in sorted(set(held).union(*tested)):
        known = [t.get(path) for t in tested]
        if path == package.RECORD:
            if held.get(path) is None:
                wrong.append("%s is missing" % path)
        elif path == verify.PROGRAM:
            if held.get(path) is None or held[path] not in known:
                wrong.append("%s is a program that was not tested: %s" % (path, held.get(path)))
        elif known != [held.get(path)] * len(known):
            wrong.append("%s is %s; in the tested archives: %s" % (path, held.get(path) or "missing", ", ".join(sorted({k or "missing" for k in known}))))
    return wrong


def tested_members(collections, tag, source_sha):
    """{target: [members of its archive in each tested run]}, from runs of this commit and version alone."""
    require(collections, "no tested run is given")
    for c in collections:
        require((c.get("tag"), c.get("source_sha")) == (tag, source_sha), "a tested run is of %s at %s, not of %s at %s" % (c.get("tag"), c.get("source_sha"), tag, source_sha))
        for target in TARGETS:
            receipt = (c.get("receipts") or {}).get(target)
            collect.check_receipt(receipt, target, {k: c.get(k) for k in ("tag", "state", "source_sha", "tooling_sha", "run")})
    return {t: [c["receipts"][t]["members"] for c in collections] for t in TARGETS}


def compare(bundle, tag, collections, say):
    collect.check_bundle(bundle, tag)
    wrong = []
    for target in TARGETS:
        with tempfile.TemporaryDirectory() as d:
            tree = os.path.join(d, "tree")
            archive.unpack(os.path.join(bundle, package.asset_name(tag, target)), tree)
            held, info = verify.members(tree), json.loads(read_text(os.path.join(tree, package.RECORD)))
        tested = tested_members(collections, tag, info.get("source_sha"))[target]
        found = differences(held, tested)
        wrong += ["%s: %s" % (target, w) for w in found]
        say("%-11s %d files, program %s: %s" % (target, len(held), held.get(verify.PROGRAM), "NOT as tested" if found else "as tested"))
    require(not wrong, "do not publish before this was looked at:\n%s" % "\n".join(wrong))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tested", action="append", required=True)
    ap.add_argument("--bundle", required=True)
    ap.add_argument("--tag", required=True)
    a = ap.parse_args()
    try:
        compare(a.bundle, a.tag, [json.loads(read_text(c)) for c in a.tested], print)
        print("every file is as tested; only %s records another build" % package.RECORD)
    except (Refused, ValueError) as e:
        sys.exit("compare: %s" % e)


if __name__ == "__main__":
    main()
