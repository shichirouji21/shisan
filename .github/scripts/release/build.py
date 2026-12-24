"""Builds the program of a portable archive, natively, from checked inputs only.

  python3 build.py acquire --downloads DIR [--target TARGET]
      fetches what DIR does not hold yet, each file against its pin; the only step that uses the network
  python3 build.py build   --downloads DIR --source SOURCE.tar --out OUT [--work WORK] [--gmp GMP.tar.xz]
                           [--no-network] [--relink GMP.tar.xz] [--jobs N]
      builds from DIR and the source archive; WORK must not exist and holds everything built on the way;
      --no-network refuses to start where the network can be reached; --relink links the program a second time,
      with that GMP, into OUT/relinked

On Linux this runs in Alpine (see package.py), as the program is linked against Alpine's C library, statically.
WORK has a fixed place by default, so that no path of the machine that built it can get into the program.

OUT receives shisan, shisan-test, the linker map, cabal's plan, the log and build-info.json."""

import argparse
import concurrent.futures
import glob
import json
import os
import re
import shutil
import socket
import sys
import tempfile

import lock
import pins
from common import PRODUCT, Refused, fetch, host_target, read_text, require, run, sha256_file, write_json, write_text

HERE = os.path.dirname(os.path.abspath(__file__))
# The name occurs in nothing else, so that verify.py can search a program for it without an exception.
WORK = {"macos": "/private/tmp/shisan-release-build", "linux": "/shisan-release-build"}
# The objects of GHC's library ghc-bignum itself. On macOS its archive holds all of GMP besides.
BIGNUM_OWN = {n + ".o" for n in "Backend BigNat GMP Integer Native Natural Primitives Selected WordArray gmp_wrappers".split()}
TRIPLE = {"macos-arm64": "aarch64-apple-darwin", "linux-arm64": "aarch64-unknown-linux-musl", "linux-x64": "x86_64-unknown-linux-musl"}
IDENTIFIER = "io.github.shichirouji21.shisan"
# Cabal writes the directories of an installation into the module Paths_shisan, from which the program takes only its
# version. For a package of the project they are below CABAL_DIR, wherever its settings point. So CABAL_DIR is a name that
# exists nowhere, and what cabal really uses is named one by one in its configuration.
CABAL_DIR = "/shisan"
# How much is built at the same time. A hosted runner has three or four processors, and a maintainer's computer has
# other work to do.
JOBS = min(4, os.cpu_count() or 1)
FETCHES = 8
# What a hosted runner says of its own places.
RUNNER = ("RUNNER_TEMP", "RUNNER_TOOL_CACHE", "GITHUB_WORKSPACE")
# In WORK: whose it is, so that nobody removes the directory of another build.
OWNER = "owner"


def asset(pin):
    return pin[0].rsplit("/", 1)[1]


# ------------------------------------------------------------------ inputs

def inputs(target, packages):
    """Every pinned file a build of this target reads: (path in the downloads, addresses, SHA-256)."""
    files = [(asset(pins.GHC[target]), pins.GHC[target][:1], pins.GHC[target][1]),
             (asset(pins.CABAL[target]), pins.CABAL[target][:1], pins.CABAL[target][1]),
             (pins.GMP_SOURCE, pins.GMP_URLS, pins.GMP_SHA256)]
    for p in packages:
        source, metadata = pins.hackage_urls(p.name, p.version, p.revision)
        files.append(("packages/%s-%s.tar.gz" % (p.name, p.version), source, p.source))
        files.append(("packages/%s-%s.cabal" % (p.name, p.version), metadata, p.metadata))
    return files


def acquire(target, downloads):
    """Several files at a time: nearly all of them are small, and most of the time goes into asking for them."""
    os.makedirs(downloads, exist_ok=True)
    ledger = os.path.join(downloads, "acquisitions.jsonl")
    with concurrent.futures.ThreadPoolExecutor(FETCHES) as pool:
        waiting = [pool.submit(fetch, urls, sha256, os.path.join(downloads, path), ledger) for path, urls, sha256 in inputs(target, lock.read_lock())]
        try:
            for one in waiting:
                one.result()
        except Refused:
            pool.shutdown(cancel_futures=True)
            raise


def check_inputs(target, downloads, packages):
    wrong = []
    for path, _urls, sha256 in inputs(target, packages):
        file = os.path.join(downloads, path)
        if not os.path.isfile(file) or sha256_file(file) != sha256:
            wrong.append(path)
    require(not wrong, "not in the downloads with the pinned content: %s" % ", ".join(wrong[:5]))
    extra = set(os.listdir(os.path.join(downloads, "packages"))) - {p.split("/")[1] for p, _u, _s in inputs(target, packages) if "/" in p}
    require(not extra, "the package directory holds more than the lock: %s" % ", ".join(sorted(extra)[:5]))


# ------------------------------------------------------------------ steps

class Build:
    def __init__(self, target, downloads, work, jobs):
        self.target, self.downloads, self.work, self.jobs = target, os.path.abspath(downloads), work, jobs
        self.macos = target.startswith("macos-")
        self.log = os.path.join(work, "build.log")
        self.gmp = os.path.join(work, "gmp")
        self.source = os.path.join(work, "source")
        self.env = {"HOME": os.path.join(work, "home"), "TMPDIR": os.path.join(work, "tmp"), "CABAL_DIR": CABAL_DIR, "CABAL_CONFIG": os.path.join(work, "cabal/config"),
                    "LANG": "en_US.UTF-8" if self.macos else "C.UTF-8",
                    "PATH": ":".join([os.path.join(work, "ghc/bin"), os.path.join(work, "cabal-bin"), "/usr/bin", "/bin", "/usr/sbin", "/sbin"])}
        if self.macos:
            self.env["MACOSX_DEPLOYMENT_TARGET"] = pins.MACOS_MINIMUM

    def run(self, *argv, **kwargs):
        return run(list(argv), env=self.env, log=self.log, **kwargs)

    def unpack(self, archive, name):
        """The single top directory of a source archive, in WORK/unpacked/NAME."""
        into = os.path.join(self.work, "unpacked", name)
        os.makedirs(into)
        self.run("tar", "-xf", archive, "-C", into)
        top = os.listdir(into)
        require(len(top) == 1, "%s has %d top entries" % (os.path.basename(archive), len(top)))
        return os.path.join(into, top[0])

    def compiler(self):
        tree = self.unpack(os.path.join(self.downloads, asset(pins.GHC[self.target])), "ghc")
        shutil.rmtree(os.path.join(tree, "doc"), ignore_errors=True)
        self.run("./configure", "--prefix=" + os.path.join(self.work, "ghc"), cwd=tree)
        self.run("make", "install", cwd=tree)
        os.makedirs(os.path.join(self.work, "cabal-bin"))
        self.run("tar", "-xf", os.path.join(self.downloads, asset(pins.CABAL[self.target])), "-C", os.path.join(self.work, "cabal-bin"))
        require(self.run("ghc", "--numeric-version").strip() == pins.GHC_VERSION, "another GHC answers")
        require(self.run("cabal", "--numeric-version").strip() == pins.CABAL_VERSION, "another cabal answers")
        self.without_embedded_gmp()

    def without_embedded_gmp(self):
        """Leaves GHC's own objects alone in the archive of ghc-bignum. GHC's macOS distribution has GMP in it,
        and the linker would take that one whatever GMP it is given."""
        found = [f for f in glob.glob(os.path.join(self.work, "ghc/lib/**/libHSghc-bignum-*.a"), recursive=True)
                 if re.search(r"/libHSghc-bignum-[0-9.]+-[0-9a-f]+\.a$", f)]
        require(len(found) == 1, "%d archives of ghc-bignum" % len(found))
        members = lambda: [m for m in self.run("ar", "t", found[0]).splitlines() if m and not m.startswith("__.SYMDEF")]
        before = members()
        require(BIGNUM_OWN <= set(before) and len(before) == len(set(before)), "ghc-bignum's archive is not the one that was read")
        foreign = [m for m in before if m not in BIGNUM_OWN]
        require(self.macos or not foreign, "ghc-bignum's archive holds more than its own objects")
        if foreign:
            self.run("ar", "d", found[0], *foreign)
            self.run("ranlib", found[0])
        require(set(members()) == BIGNUM_OWN, "GMP's objects are still in ghc-bignum's archive")

    def big_numbers(self, archive, name):
        """GMP for any CPU of the architecture, static, after its own tests. It is made for WORK/gmp and kept aside until
        `use` puts it there, so that another one can be made while the program is being linked with the first."""
        tree, aside = self.unpack(archive, name), os.path.join(self.work, "aside", name)
        compiler, triple, jobs = "/usr/bin/clang" if self.macos else "gcc", TRIPLE[self.target], "-j%d" % self.jobs
        self.run("./configure", "--prefix=" + self.gmp, "--build=" + triple, "--host=" + triple, "--disable-shared", "--enable-static",
                 "--with-pic", "CC=%s -std=gnu17" % compiler, cwd=tree)
        self.run("make", jobs, cwd=tree)
        self.run("make", jobs, "check", cwd=tree)
        self.run("make", "install", "DESTDIR=" + aside, cwd=tree)
        return aside + self.gmp

    def use(self, made):
        shutil.rmtree(self.gmp, ignore_errors=True)
        os.rename(made, self.gmp)

    def plan(self, name):
        """What cabal would build, checked against the lock before anything is compiled: (its command, the plan's file,
        the directory of the linker map)."""
        packages = lock.read_lock()
        maps, dist = os.path.join(self.work, "maps-" + name), os.path.join(self.work, "dist-" + name)
        os.makedirs(maps)
        write_text(self.env["CABAL_CONFIG"], "repository locked\n  url: file+noindex://{0}/packages\n"
                   "remote-repo-cache: {0}/cabal/packages\nstore-dir: {0}/cabal/store\nlogs-dir: {0}/cabal/logs\n".format(self.work))
        project = "%s-portable.project" % PRODUCT
        write_text(os.path.join(self.source, project), lock.project_file(packages, self.target, self.gmp, maps, self.jobs))
        cabal = ["cabal", "build", "--project-file=" + project, "--builddir=" + dist]
        plan = os.path.join(dist, "cache/plan.json")
        self.run(*cabal, "--dry-run", "all", cwd=self.source)
        with open(plan, encoding="utf-8") as f:
            lock.check_plan(json.load(f), packages)
        return cabal, plan, maps

    def program(self, planned, out, tests):
        """Builds the program and, when asked, its test suite, and checks what was built against the lock again."""
        cabal, plan, maps = planned
        packages = lock.read_lock()
        self.run(*cabal, "exe:" + PRODUCT, cwd=self.source)
        link_map = os.path.join(maps, "link.map" if self.macos else PRODUCT + ".map")
        shutil.copy(link_map, os.path.join(out, "shisan.map"))
        if tests:
            self.run(*cabal, "all", cwd=self.source)
        with open(plan, encoding="utf-8") as f:
            built = json.load(f)
        lock.check_plan(built, packages)
        lock.check_program(built, packages, pins.GHC_LIBRARIES)
        shutil.copy(plan, os.path.join(out, "plan.json"))
        for component, file in (("exe:shisan", "shisan"), ("test:shisan-test", "shisan-test"))[:2 if tests else 1]:
            paths = [u["bin-file"] for u in built["install-plan"] if u.get("component-name") == component and u["pkg-name"] == PRODUCT]
            require(len(paths) == 1 and os.path.isfile(paths[0]), "cabal built no %s" % component)
            shutil.copy(paths[0], os.path.join(out, file))
        self.finish(os.path.join(out, PRODUCT))

    def finish(self, file):
        os.chmod(file, 0o755)
        self.run("strip", file)
        if self.macos:
            # Without a name of its own the signature takes the file's, and equal programs differ.
            self.run("codesign", "--force", "--sign", "-", "--identifier", IDENTIFIER, file)
            self.run("codesign", "--verify", "--strict", file)

    def places(self, source, out):
        """Every place that this build ran in, kept something in or took its tools from, by name. verify.check_places
        knows which names there have to be, and that the search of the program would find each of them."""
        if self.macos:
            tools = {"sdk": self.run("xcrun", "--show-sdk-path").strip(), "developer": self.run("xcode-select", "-p").strip(), "clang": self.run("/usr/bin/clang", "-print-resource-dir").strip()}
        else:
            install = re.search(r"^install: (.+)$", self.run("gcc", "-print-search-dirs"), re.M)
            tools = {"cc1": os.path.dirname(self.run("gcc", "-print-prog-name=cc1").strip()), "gcc": install and install.group(1)}
        found = {"work": self.work, "home": self.env["HOME"], "temporary": self.env["TMPDIR"], "settings": self.env["CABAL_CONFIG"], "tools": self.env["PATH"].split(":")[0],
                 "scripts": HERE, "downloads": self.downloads, "source": source, "output": out}
        record = {"build " + name: place(path) for name, path in found.items()}
        record.update({"compiler " + name: place(path) for name, path in tools.items()})
        record.update({"starter " + name: both for name, both in starter().items()})
        return record

    def tools(self):
        """The versions of what built this, as the tools state them."""
        first = lambda *argv: self.run(*argv).splitlines()[0]
        found = {"ghc": first("ghc", "--version"), "cabal": first("cabal", "--version"), "c": first("/usr/bin/clang" if self.macos else "gcc", "--version")}
        if self.macos:
            found["macos"] = first("sw_vers", "-productVersion")
            found["sdk"] = first("xcrun", "--show-sdk-version")
        else:
            found["alpine"] = read_text("/etc/alpine-release").strip()
            installed = {}
            for line in read_text("/lib/apk/db/installed" if os.path.exists("/lib/apk/db/installed") else "/usr/lib/apk/db/installed").split("\n\n"):
                fields = dict(l.split(":", 1) for l in line.splitlines() if re.match(r"[PV]:", l))
                if fields:
                    installed[fields["P"]] = fields["V"]
            found["alpine-packages"] = installed
        return found


def place(path):
    """A directory or file of a build, as it was given and as what it is a link to."""
    require(path and os.path.isabs(path), "a place of the build has no whole path: %r" % path)
    return [os.path.normpath(path), os.path.realpath(path)]


def starter():
    """Home and temporary directory of the process that starts something, whatever the build itself is given."""
    return {"home": place(os.path.expanduser("~")), "temporary": place(tempfile.gettempdir())}


def check_tools(tools, target):
    """The record of what built an archive is whole, and the pinned tools are the pinned ones."""
    require(isinstance(tools, dict), "nothing says what built this")
    system = target.split("-")[0]
    names = {"ghc", "cabal", "c"} | ({"macos", "sdk"} if system == "macos" else {"alpine", "alpine-packages"})
    require(set(tools) == names and all(tools.values()), "the record of the tools is not whole: %s" % ", ".join(sorted(set(tools) ^ names) or sorted(k for k in names if not tools[k])))
    require(str(tools["ghc"]).endswith(" version " + pins.GHC_VERSION), "another GHC: %s" % tools["ghc"])
    require(str(tools["cabal"]).split()[:3] == ["cabal-install", "version", pins.CABAL_VERSION], "another cabal: %s" % tools["cabal"])
    if system == "linux":
        installed = tools["alpine-packages"]
        require(isinstance(installed, dict) and set(pins.ALPINE_PACKAGES) | set(pins.ALPINE_REVIEWED) <= set(installed), "the record of Alpine's packages is not whole")
        for package, upstream in pins.ALPINE_REVIEWED.items():
            require(re.fullmatch(re.escape(upstream) + r"-r\d+", installed[package]), "Alpine's %s is %s; the licence of %s was read" % (package, installed[package], upstream))


# ------------------------------------------------------------------ commands

def network_is_denied():
    """Without a network a question ends at once, by address as well as by name. One that only takes long was sent."""
    for where in (("192.0.2.1", 9), ("hackage.haskell.org", 443)):  # the first is reserved for documentation
        try:
            socket.create_connection(where, 5).close()
            return False
        except socket.timeout:
            return False
        except OSError:
            pass
    return True


def build(target, downloads, source, out, work, gmp, no_network, again, owner, jobs):
    require(target == host_target(), "a build of %s was asked for on %s; every build is native" % (target, host_target()))
    require(not no_network or network_is_denied(), "the network can be reached; this build was to run without it")
    packages = lock.read_lock()
    check_inputs(target, downloads, packages)
    require(not os.path.exists(work), "%s exists; a build starts from nothing" % work)
    require(not os.listdir(out), "%s is not empty" % out)
    os.mkdir(work, 0o700)
    write_text(os.path.join(work, OWNER), owner)
    b = Build(target, downloads, work, jobs)
    try:
        steps(b, source, out, gmp, no_network, again)
    finally:
        if os.path.exists(b.log):
            shutil.copy(b.log, os.path.join(out, "build.log"))


def steps(b, source, out, gmp, no_network, again):
    for name in ("home", "tmp", "cabal", "source"):
        os.mkdir(os.path.join(b.work, name))
    shutil.copytree(os.path.join(b.downloads, "packages"), os.path.join(b.work, "packages"))
    b.run("tar", "-xf", source, "-C", b.source, "--strip-components=1")
    given = gmp or os.path.join(b.downloads, pins.GMP_SOURCE)
    with concurrent.futures.ThreadPoolExecutor(1) as beside:
        # GMP needs only the C compiler. One thread makes both, one after the other, beside GHC and the packages.
        first = beside.submit(b.big_numbers, given, "gmp")
        second = beside.submit(b.big_numbers, again, "gmp-again") if again else None
        b.compiler()
        planned = b.plan("program")
        b.use(first.result())
        b.program(planned, out, tests=True)
        record = {
            "target": b.target, "network_denied": network_is_denied() if no_network else None, "tools": b.tools(), "places": b.places(source, out),
            "gmp_source_sha256": sha256_file(given), "source_archive_sha256": sha256_file(source),
        }
        if again:
            os.mkdir(os.path.join(out, "relinked"))
            b.use(second.result())
            b.program(b.plan("again"), os.path.join(out, "relinked"), tests=False)
        # Last, with the checksum of everything that the build leaves: check.py holds what it finds against this.
        write_json(os.path.join(out, "build-info.json"), dict(record, sha256={name: sha256_file(os.path.join(out, name)) for name in left(out)}))


def left(out):
    """The files that a build left, but its log, which goes on, and its record."""
    found = (os.path.relpath(os.path.join(d, f), out) for d, _b, files in os.walk(out) for f in files)
    return sorted(f for f in found if f not in ("build.log", "build-info.json"))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("acquire", "build"))
    ap.add_argument("--downloads", required=True)
    ap.add_argument("--target", default=None)
    ap.add_argument("--source")
    ap.add_argument("--out")
    ap.add_argument("--work")
    ap.add_argument("--gmp")
    ap.add_argument("--relink")
    ap.add_argument("--owner", default="")
    ap.add_argument("--no-network", action="store_true")
    ap.add_argument("--jobs", type=int, default=JOBS)
    a = ap.parse_args()
    try:
        target = a.target or host_target()
        require(target in pins.GHC, "no such target: %s" % target)
        if a.command == "acquire":
            return acquire(target, a.downloads)
        require(a.out and a.source, "build needs --source and --out")
        os.makedirs(a.out, exist_ok=True)
        work = os.path.abspath(a.work) if a.work else WORK[target.split("-")[0]]
        whole = lambda path: path and os.path.abspath(path)
        build(target, a.downloads, whole(a.source), whole(a.out), work, whole(a.gmp), a.no_network, whole(a.relink), a.owner, a.jobs)
    except Refused as e:
        sys.exit("build: %s" % e)


if __name__ == "__main__":
    main()
