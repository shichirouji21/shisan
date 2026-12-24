"""What the release scripts share: refusals, checksums, commands with their own exit status, verified downloads."""

import hashlib
import json
import os
import platform as _platform
import subprocess
import threading
import time

# The one list of what a release is for. Everything that counts, names or runs targets takes it from here, and
# tests/test_workflow.py holds the matrices of the workflow against it.
TARGETS = ("linux-arm64", "linux-x64", "macos-arm64")
PRODUCT = "shisan"


class Refused(Exception):
    """A required condition does not hold, or could not be observed. Nothing may go on after it."""


def require(condition, message):
    if not condition:
        raise Refused(message)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def write_text(path, text):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def write_json(path, value):
    write_text(path, json.dumps(value, indent=2, sort_keys=True) + "\n")


def host_target():
    systems = {"Darwin": "macos", "Linux": "linux"}
    cpus = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64", "amd64": "x64"}
    system, cpu = _platform.system(), _platform.machine()
    require(system in systems and cpu in cpus, "no release target for %s on %s" % (system, cpu))
    target = "%s-%s" % (systems[system], cpus[cpu])
    require(target in TARGETS, "%s is not a release target" % target)
    return target


def run(argv, env=None, cwd=None, log=None):
    """Runs a command to its end and returns its standard output. Any other exit status than 0 is a refusal
    that shows the end of what the command said; with a log, both streams go there as well."""
    p = subprocess.run(argv, env=env, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out, err = p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")
    if log:
        with open(log, "a", encoding="utf-8") as f:
            f.write("$ %s\n%s%s[exit status %d]\n" % (" ".join(argv), out, err, p.returncode))
    if p.returncode != 0:
        tail = "\n".join((out + err).strip().splitlines()[-40:])
        raise Refused("%s ended with status %d\n%s" % (" ".join(argv[:6]), p.returncode, tail))
    return out


LEDGER = threading.Lock()


def note(ledger, entry):
    """One line more in a ledger, whole, also when several files are fetched at a time."""
    with LEDGER, open(ledger, "a", encoding="utf-8") as f:
        f.write(json.dumps(dict({"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, **entry)) + "\n")


def acquire_by(argv, ledger, attempts=3, pause=10, sleep=time.sleep):
    """Runs a command that only fetches something which is checked by its name, like an image by its digest. It is
    tried at most `attempts` times, and every attempt is a line of the ledger."""
    for attempt in range(1, attempts + 1):
        p = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        note(ledger, {"command": argv, "attempt": attempt, "status": p.returncode})
        if p.returncode == 0:
            return
        if attempt < attempts:
            sleep(pause)
    raise Refused("%s failed %d times:\n%s" % (" ".join(argv[:4]), attempts, p.stdout.decode("utf-8", "replace")[-1500:]))


def fetch(urls, sha256, dest, ledger, attempts=3, pause=5, sleep=time.sleep):
    """Puts the file with this SHA-256 at dest, from the first address that serves it. A transport failure is
    tried again, at most `attempts` times for each address; other content than the pinned one is not. Every
    attempt is a line of the ledger."""
    if os.path.exists(dest):
        require(sha256_file(dest) == sha256, "%s is there with other content than its pin" % dest)
        return
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    part = dest + ".part"
    for url in urls:
        for attempt in range(1, attempts + 1):
            p = subprocess.run(["curl", "-q", "-fsSL", "--proto", "=https", "--connect-timeout", "30", "--max-time", "1800",
                                "-o", part, url], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            got = sha256_file(part) if p.returncode == 0 else None
            note(ledger, {"url": url, "attempt": attempt, "curl": p.returncode, "sha256": got, "pinned": sha256})
            if got == sha256:
                os.replace(part, dest)
                return
            if got is not None:
                break  # the address answers with something else: ask the next one
            if attempt < attempts:
                sleep(pause)
    if os.path.exists(part):
        os.remove(part)
    raise Refused("no address served %s with its pinned checksum %s" % (os.path.basename(dest), sha256))
