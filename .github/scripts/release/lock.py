"""The Haskell packages of the portable build: the tracked lock, the project file made from it, and the check
that what cabal planned is the lock.

  python3 lock.py update PLAN_JSON HACKAGE_INDEX_TAR SOURCES_DIR > packages.lock.tsv

writes a new lock from a plan that cabal resolved against Hackage (see README.md, "Changing an input").

  python3 lock.py compare

lists every difference between the lock and nixpkgs.json, which nixpkgs.nix writes from the nixpkgs of flake.lock, and
fails when one is not in DIFFERENCES."""

import collections
import hashlib
import json
import os
import re
import sys
import tarfile

import pins
from common import PRODUCT, Refused, read_text, require, sha256_file

HERE = os.path.dirname(os.path.abspath(__file__))
LOCK, NIXPKGS = os.path.join(HERE, "packages.lock.tsv"), os.path.join(HERE, "nixpkgs.json")

# Where the release build knowingly differs from the Nix package, and why. An entry without a difference is refused too.
BOUNDS = "a newer revision of the metadata at Hackage; it changes version bounds and no code"
DIFFERENCES = {"half": BOUNDS, "http-types": BOUNDS + ", and the name of a git tag", "tasty": BOUNDS, "tasty-quickcheck": BOUNDS, "toml-parser": BOUNDS, "vector": BOUNDS, "zlib": BOUNDS}

Package = collections.namedtuple("Package", "name version source revision metadata use")


def parse_lock(text):
    packages, seen = [], set()
    for number, line in enumerate(text.splitlines(), 1):
        if line.startswith("#"):
            continue
        fields = line.split("\t")
        require(len(fields) == 6, "lock line %d: six fields expected" % number)
        name, version, source, revision, metadata, use = fields
        require(re.fullmatch(r"[A-Za-z0-9]+(-[A-Za-z0-9]+)*", name) and re.fullmatch(r"\d+(\.\d+)*", version)
                and re.fullmatch(r"[0-9a-f]{64}", source) and re.fullmatch(r"0|[1-9]\d*", revision)
                and re.fullmatch(r"[0-9a-f]{64}", metadata) and use in ("program", "build"), "lock line %d is not a package" % number)
        require(name not in seen, "lock line %d: %s is there twice" % (number, name))
        seen.add(name)
        packages.append(Package(name, version, source, int(revision), metadata, use))
    require(packages, "the lock names no package")
    return packages


def read_lock(path=LOCK):
    return parse_lock(read_text(path))


def project_file(packages, target, gmp_prefix, link_map_dir, jobs):
    """The cabal project of the portable build. Only the packages of the lock can be chosen."""
    lines = ["packages: .", "active-repositories: locked", "jobs: %d" % jobs, "tests: True", "constraints:", "  zlib +bundled-c-zlib,"]
    lines.append(",\n".join("  any.%s ==%s" % (p.name, p.version) for p in packages))
    if target.startswith("linux-"):
        lines += ["package *", "  extra-lib-dirs: %s/lib" % gmp_prefix, "  extra-include-dirs: %s/include" % gmp_prefix]
        # GNU ld names the map after what it links when it is given a directory.
        options = ["-optl-Wl,-Map=%s/" % link_map_dir]
        static = ["  executable-static: True"]
    else:
        # GHC's archive had its own GMP removed (build.py): this one is the only one left.
        options = ["-optl%s/lib/libgmp.a" % gmp_prefix, "-optl-Wl,-map,%s/link.map" % link_map_dir]
        static = []
    lines += ["package %s" % PRODUCT, "  ghc-options: %s" % " ".join(options)] + static
    return "\n".join(lines) + "\n"


def check_plan(plan, packages):
    """Refuses a plan that is not exactly the lock: another package, version, source or metadata, or a package
    that would come from anywhere but the local directory."""
    require(isinstance(plan, dict) and isinstance(plan.get("install-plan"), list), "cabal's plan cannot be read")
    planned = {}
    for unit in plan["install-plan"]:
        name = unit.get("pkg-name")
        if unit.get("type") == "pre-existing" or name == PRODUCT:
            continue
        repo = (unit.get("pkg-src") or {}).get("repo") or {}
        require(repo.get("type") == "local-repo-no-index", "%s does not come from the checked directory" % name)
        found = (unit.get("pkg-version"), unit.get("pkg-src-sha256"), unit.get("pkg-cabal-sha256"))
        require(planned.setdefault(name, found) == found, "%s is planned in two forms" % name)
    locked = {p.name: (p.version, p.source, p.metadata) for p in packages}
    wrong = sorted(n for n in set(planned) | set(locked) if planned.get(n) != locked.get(n))
    require(not wrong, "the plan is not the lock: %s" % ", ".join(wrong))


def check_program(plan, packages, ghc_libraries):
    """Refuses a program that depends on other packages than the lock and pins.py say."""
    hackage, ghc = program_packages(plan)
    locked = sorted((p.name, p.version) for p in packages if p.use == "program")
    require(hackage == locked, "the program's packages are not those of the lock: %s" % ", ".join(sorted(n for n, _v in set(hackage) ^ set(locked))))
    require(["-".join(p) for p in ghc] == sorted(ghc_libraries),
            "GHC's libraries in the program are not those of pins.py: %s" % ", ".join(sorted(set("-".join(p) for p in ghc) ^ set(ghc_libraries))))


def program_packages(plan):
    """Name-version of what the program depends on, from the plan: (from Hackage, from GHC)."""
    units = {u["id"]: u for u in plan["install-plan"]}
    roots = [u["id"] for u in plan["install-plan"] if u["pkg-name"] == PRODUCT and u.get("component-name") == "exe:shisan"]
    require(len(roots) == 1, "the plan has no program")
    seen, waiting = set(), list(roots)
    while waiting:
        unit = units[waiting.pop()]
        if unit["id"] in seen:
            continue
        seen.add(unit["id"])
        parts = unit["components"].values() if "components" in unit else [unit]
        waiting += [d for part in parts for d in part.get("depends", [])]
    names = lambda pre: sorted({(units[i]["pkg-name"], units[i]["pkg-version"]) for i in seen
                                if (units[i]["type"] == "pre-existing") == pre and units[i]["pkg-name"] != PRODUCT})
    return names(False), names(True)


def differences(packages, there):
    """{name: what is different} between the lock, with GHC and GMP, and what nixpkgs has."""
    found = {}
    for p in packages:
        if p.name == "zlib-clib":
            # It holds the C sources of zlib. The Nix package loads the library of nixpkgs in their place.
            if p.version != there["zlib"]:
                found[p.name] = "zlib %s, nixpkgs %s" % (p.version, there["zlib"])
            continue
        other = there["packages"].get(p.name)
        ours = {"version": p.version, "source": p.source, "revision": p.revision}
        wrong = ["not in nixpkgs"] if other is None else ["%s %s, nixpkgs %s" % (k, v, other[k]) for k, v in ours.items() if other[k] != v]
        if wrong:
            found[p.name] = "; ".join(wrong)
    for name, ours in (("ghc", pins.GHC_VERSION), ("gmp", pins.GMP_VERSION)):
        if there[name] != ours:
            found[name] = "version %s, nixpkgs %s" % (ours, there[name])
    return found


def check_differences(found, accepted):
    unknown, stale = sorted(set(found) - set(accepted)), sorted(set(accepted) - set(found))
    require(not unknown, "the lock differs from nixpkgs without a reason: %s" % "; ".join("%s: %s" % (n, found[n]) for n in unknown))
    require(not stale, "DIFFERENCES has an entry where nothing differs: %s" % ", ".join(stale))


def update(plan, index_path, sources):
    wanted = {(u["pkg-name"], u["pkg-version"]): (u["pkg-src-sha256"], u["pkg-cabal-sha256"])
              for u in plan["install-plan"] if u["type"] != "pre-existing" and u["pkg-name"] != PRODUCT}
    revisions = collections.defaultdict(list)
    with tarfile.open(index_path) as index:
        for member in index:
            parts = member.name.split("/")
            if len(parts) == 3 and parts[2] == parts[0] + ".cabal" and tuple(parts[:2]) in wanted:
                revisions[tuple(parts[:2])].append(hashlib.sha256(index.extractfile(member).read()).hexdigest())
    program = set(program_packages(plan)[0])
    lines = ["# Haskell source packages of the portable build: name, version, SHA-256 of the source archive, metadata revision,",
             "# SHA-256 of that metadata, and what it is for: \"program\" is in the program, \"build\" serves its tests or its build."]
    for (name, version), (source, metadata) in sorted(wanted.items()):
        archive = os.path.join(sources, name, version, "%s-%s.tar.gz" % (name, version))
        require(sha256_file(archive) == source, "%s is not what the plan names" % archive)
        lines.append("\t".join((name, version, source, str(revisions[name, version].index(metadata)), metadata,
                                "program" if (name, version) in program else "build")))
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["compare"]:
            held = differences(read_lock(), json.loads(read_text(NIXPKGS)))
            print("".join("%s: %s (%s)\n" % (n, d, DIFFERENCES.get(n, "NO REASON GIVEN")) for n, d in sorted(held.items())), end="")
            check_differences(held, DIFFERENCES)
        elif len(sys.argv) == 5 and sys.argv[1] == "update":
            with open(sys.argv[2], encoding="utf-8") as f:
                sys.stdout.write(update(json.load(f), sys.argv[3], sys.argv[4]))
        else:
            sys.exit(__doc__)
    except Refused as e:
        sys.exit("lock: %s" % e)
