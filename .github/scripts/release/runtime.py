"""Runs an unpacked archive as a user would, away from its build and without a network.

Every run has an environment made from nothing, and the program is started by its absolute path. The network is denied by
the sandbox on macOS and by containers without one on Linux; each place shows that it holds. On Linux the archive runs in
the images of IMAGES, none of which has anything of the build. What needs the network is in live.py."""

import concurrent.futures
import os
import re
import shutil
import subprocess
import sys

import verify
from common import Refused, acquire_by, require, run, write_text

OFFLINE = "(version 1)(allow default)(deny network*)"
# For the tests that talk to a server of their own on this machine.
LOOPBACK = OFFLINE + '(allow network-bind network-inbound (local ip "localhost:*"))(allow network-outbound (remote ip "localhost:*"))'
# A current system with musl, and two old ones with glibc 2.28 and 2.23, by digest. The documentation names these.
IMAGES = {
    "alpine-3.23": "docker.io/library/alpine:3.23@sha256:469c9ea410b9215eaee7976ba6c0639039b444be8e5d638f7abbada189971eb2",
    "debian-10": "docker.io/library/debian:10@sha256:58ce6f1271ae1c8a2006ff7d3e54e9874d839f573d8009c20154ad0f2fb0a225",
    "ubuntu-16.04": "docker.io/library/ubuntu:16.04@sha256:1f1a2d56de1d604801a9671f301190704c25d604a416f59e03c04f5c6ffee0d6",
}
# Where the program looks for certificates when SSL_CERT_FILE is not set (certificateFiles in src/Shisan/Http.hs).
SYSTEM_STORES = ("/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt")
# A valid CA certificate that signed nothing. Its key was thrown away when it was made.
OTHER_CA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "other-ca.pem")


class Place:
    """Somewhere to run a command: this Mac without a network, or a container without one. The container is known by
    the id that Docker gave it, and it is gone when the place is left, also when entering it failed."""

    def __init__(self, name, image, shared, readable=None, rule=OFFLINE):
        self.name, self.image, self.shared, self.readable, self.rule, self.container = name, image, shared, readable, rule, None

    def __enter__(self):
        if self.image:
            mounts = ["-v", "%s:%s" % (self.shared, self.shared)]
            if self.readable:
                mounts += ["-v", "%s:%s:ro" % (self.readable, self.readable)]
            made = run(["docker", "create", "--init", "--network", "none", "--user", "%d:%d" % (os.getuid(), os.getgid())] + mounts + [self.image, "sleep", "1800"]).strip()
            require(re.fullmatch(r"[0-9a-f]{64}", made), "docker names no container: %r" % made)
            self.container = made
        try:
            if self.image:
                run(["docker", "start", self.container])
            self.no_network()
        except BaseException:
            self.leave(failed=True)
            raise
        return self

    def __exit__(self, kind, _value, _trace):
        self.leave(failed=kind is not None)

    def leave(self, failed):
        if self.container:
            p = subprocess.run(["docker", "rm", "--force", self.container], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            left, self.container = self.container, None
            if p.returncode != 0:
                said = "the container %s could not be removed: %s" % (left, p.stdout.decode("utf-8", "replace").strip())
                if not failed:
                    raise Refused(said)
                print(said, file=sys.stderr)  # the failure that came first is the one to report

    def command(self, env, argv, cwd):
        # Never through a search: the PATH of a test is part of the test.
        clean = ["/usr/bin/env", "-i"] + ["%s=%s" % kv for kv in sorted(env.items())] + list(argv)
        if self.image:
            return ["docker", "exec", "-w", cwd, self.container] + clean
        return ["/usr/bin/sandbox-exec", "-p", self.rule] + clean

    def run(self, env, argv, cwd=None, timeout=60):
        cwd = cwd or self.shared
        p = subprocess.run(self.command(env, argv, cwd), cwd=None if self.image else cwd, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")

    def no_network(self):
        if self.image:
            code, out, err = self.run({}, ["/bin/ls", "/sys/class/net"])
            require(code == 0 and out.split() == ["lo"], "the container %s has a network, or does not say: %r" % (self.name, (code, out, err)))
        else:
            # An address that is reserved for documentation: with the sandbox nothing may even ask for it.
            probe = "import socket\ntry: socket.create_connection(('192.0.2.1', 9), 5)\nexcept PermissionError: print('denied')\nexcept OSError as e: print(e)"
            code, out, err = self.run({"PATH": "/usr/bin:/bin"}, [sys.executable, "-I", "-c", probe])
            require(code == 0 and out.strip() == "denied", "the sandbox does not deny the network: %r" % ((code, out, err),))


def fetch_images(target, ledger):
    for _name, image in places(target):
        if image:
            acquire_by(["docker", "pull", "--quiet", image], ledger)


def places(target):
    return [("macos", None)] if target.startswith("macos-") else sorted(IMAGES.items())


# ------------------------------------------------------------------ a scene

# One coin that is entered by hand: only its price is asked for, so only the price provider is concerned.
ONE_PRICE = '[AVAX]\nmanual_amount = "100"\nprice_id = "avax-avalanche"\n'
NOT_CONTACTED = "! AVAX: CoinPaprika was not contacted: no trusted certificates found; set SSL_CERT_FILE to a CA bundle\n"
NOT_REACHED = "! AVAX: CoinPaprika could not be reached; check the connection and try again\n"


class Scene:
    """A home directory of its own, with a configuration when one is given."""

    def __init__(self, base, name, config=None):
        self.dir = os.path.join(base, name)
        self.home, self.bin = os.path.join(self.dir, "home"), os.path.join(self.dir, "bin")
        for d in (self.home, self.bin):
            os.makedirs(d)
        if config is not None:
            write_text(os.path.join(self.home, ".config/shisan/config.toml"), config)
        self.env = {"HOME": self.home, "PATH": self.bin, "LANG": "C", "LC_ALL": "C", "TZ": "UTC"}


# What has to run in every place, by name. A receipt lists what ran, and collect.py compares it with this.
COMMANDS = ("--version", "by PATH, through a link", "by a relative path", "without a PATH", "--help", "a wrong option", "no configuration", "a wrong configuration")
TRUST = ("the system's certificates", "SSL_CERT_FILE empty", "SSL_CERT_FILE names certificates", "SSL_CERT_FILE names no file", "SSL_CERT_FILE names an empty file", "SSL_CERT_FILE names a file without certificates")
RELINKED = ("the changed GMP runs", "the shipped program has none of it")
STAND_IN = ("a program of another version fails the tests of the executable",)
EXECUTABLE = "shisan.executable."


def all_of(done, wanted):
    require(tuple(done) == wanted, "not every check ran: %s" % ", ".join(sorted(set(wanted) ^ set(done)) or ["another order"]))
    return list(done)


def expect(what, got, wanted):
    require(got == wanted, "%s: %r, expected %r" % (what, got, wanted))


# ------------------------------------------------------------------ the checks of one place

def check_commands(place, base, tree, version):
    """Version, help, wrong arguments and configuration, by the ways to name the command."""
    program = os.path.join(tree, verify.PROGRAM)
    s = Scene(base, "commands")
    line = (0, "shisan %s\n" % version, "")
    os.symlink(program, os.path.join(s.bin, "shisan"))
    done = []

    def case(name, got, wanted):
        expect(name, got, wanted)
        done.append(name)
    case("--version", place.run(s.env, [program, "--version"]), line)
    case("by PATH, through a link", place.run(s.env, ["shisan", "--version"]), line)
    case("by a relative path", place.run(s.env, [verify.PROGRAM, "--version"], cwd=tree), line)
    case("without a PATH", place.run({k: v for k, v in s.env.items() if k != "PATH"}, [program, "--version"]), line)
    code, out, err = place.run(s.env, [program, "--help"])
    case("--help", (code, out.split("\n")[0], "Exit status: 0" in out, err), (0, "Usage: shisan [--rewards] [--currency CODE]", True, ""))
    code, out, err = place.run(s.env, [program, "--bogus"])
    case("a wrong option", (code, out, err.startswith("shisan: "), err.endswith("\nTry 'shisan --help'.\n")), (1, "", True, True))
    code, out, err = place.run(s.env, [program])
    case("no configuration", (code, out, err.startswith("shisan: ~/.config/shisan/config.toml: there is no such file")), (2, "", True))
    bad = Scene(base, "bad-config", '[BTC]\naddress = "nonsense"\n')
    code, out, err = place.run(bad.env, [program])
    case("a wrong configuration", (code, out, err.startswith("shisan: ~/.config/shisan/config.toml:2: [BTC] address")), (2, "", True))
    return all_of(done, COMMANDS)


def check_trust(place, base, tree):
    """Which certificates the program takes, shown by what it says without a network: with usable ones that the price
    provider could not be reached; without, that it was not contacted and why. A place without a store of its own shows
    that the program finds none there."""
    s = Scene(base, "trust", ONE_PRICE)
    program, done = os.path.join(tree, verify.PROGRAM), []
    paths = {n: os.path.join(s.dir, n) for n in ("good", "missing", "empty", "nonsense")}
    shutil.copy(OTHER_CA, paths["good"])
    write_text(paths["empty"], "")
    write_text(paths["nonsense"], "no certificate\n")
    has_store = any(place.run({}, ["/bin/grep", "-q", "BEGIN CERTIFICATE", f] if place.image else ["/usr/bin/grep", "-q", "BEGIN CERTIFICATE", f])[0] == 0 for f in SYSTEM_STORES)
    system = NOT_REACHED if has_store else NOT_CONTACTED

    cases = (("the system's certificates", system, {}), ("SSL_CERT_FILE empty", system, {"SSL_CERT_FILE": ""}), ("SSL_CERT_FILE names certificates", NOT_REACHED, {"SSL_CERT_FILE": paths["good"]}),
             ("SSL_CERT_FILE names no file", NOT_CONTACTED, {"SSL_CERT_FILE": paths["missing"]}), ("SSL_CERT_FILE names an empty file", NOT_CONTACTED, {"SSL_CERT_FILE": paths["empty"]}),
             ("SSL_CERT_FILE names a file without certificates", NOT_CONTACTED, {"SSL_CERT_FILE": paths["nonsense"]}))
    # Side by side: they only read, and without a network a name lookup can wait for seconds before it fails.
    with concurrent.futures.ThreadPoolExecutor(len(cases)) as pool:
        answers = list(pool.map(lambda c: place.run(dict(s.env, **c[2]), [program]), cases))
    for (what, wanted, _more), (code, out, err) in zip(cases, answers):
        require((code, err) == (3, "") and wanted in out and (NOT_REACHED + NOT_CONTACTED).replace(wanted, "") not in out, "%s in %s: exit status %d, %r, expected %r" % (what, place.name, code, (out + err)[-400:], wanted))
        done.append(what)
    return all_of(done, TRUST)


def suite_env(place, scene, program):
    # The locale is for the test program, which reads and writes UTF-8; it starts shisan itself under LANG=C.
    return {"HOME": scene.home, "TMPDIR": scene.dir, "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8" if place.image else "en_US.UTF-8", "SHISAN_EXE": program}


def check_suite(place, base, tree, suite, checkout, pattern):
    """The tests of this repository, with the archive's program as the program under test. Returns their names."""
    s = Scene(base, "suite")
    env = suite_env(place, s, os.path.join(tree, verify.PROGRAM))
    chosen = ["--pattern", pattern] if pattern else []
    code, out, err = place.run(env, [suite, "--list-tests"] + chosen, cwd=checkout)
    names = out.splitlines()
    require(code == 0 and names, "the test program lists no tests: %s" % err[-300:])
    code, out, err = place.run(env, [suite, "--color=never"] + chosen, cwd=checkout, timeout=600)
    require(code == 0 and re.search(r"^All %d tests passed" % len(names), out, re.M), "the test suite failed in %s:\n%s%s" % (place.name, out[-3000:], err[-1000:]))
    require(not re.search(r"\bSKIP", out), "the test suite skipped a test")
    require(len(set(names)) == len(names) and (not pattern or all(n.startswith(EXECUTABLE) for n in names)), "the test program lists other tests than were asked for")
    return names


def check_stand_in(place, base, suite, checkout, version):
    """The tests of the executable run the program that SHISAN_EXE names and no other: with one that reports another
    version in its place, the test of the version fails, for that reason."""
    s = Scene(base, "stand-in")
    program = os.path.join(s.bin, "shisan")
    write_text(program, "#!/bin/sh\necho 'shisan 0.0.0'\n")
    os.chmod(program, 0o755)
    code, out, _err = place.run(suite_env(place, s, program), [suite, "--color=never", "--pattern", "/executable.--version/"], cwd=checkout)
    require(code != 0 and re.search(r"--version: +FAIL", out) and "shisan 0.0.0" in out and "shisan %s" % version in out, "a stand-in passes for the program: %s" % out[-800:])
    return list(STAND_IN)


def check_all(tree, target, version, scratch, suite, checkout):
    """Every check, with the tree moved to a directory with an unusual name. Returns the names of what ran."""
    moved = os.path.join(scratch, "moved to caf\u00e9 a b")
    shutil.copytree(tree, moved)
    inside = os.path.join(scratch, "shisan-test")
    shutil.copy(suite, inside)

    def one(name, image):
        base = os.path.join(scratch, name)
        os.makedirs(base)
        with Place(name, image, scratch, checkout) as place:
            return {"commands": check_commands(place, base, moved, version), "trust": check_trust(place, base, moved),
                    "suite": check_suite(place, base, moved, inside, checkout, "/executable/"), "stand-in": check_stand_in(place, base, inside, checkout, version)}
    # Each place has its own container and directory, so they do not meet.
    there = places(target)
    with concurrent.futures.ThreadPoolExecutor(len(there)) as pool:
        waiting = {name: pool.submit(one, name, image) for name, image in there}
        return {name: w.result() for name, w in waiting.items()}
