"""Verifies a published release from outside: what anybody can download and install, on this platform.

  python3 published.py look    --repo OWNER/NAME --tag vX.Y.Z --commit SHA --manifest SHA256 --out FILE
      the state of the release on GitHub: public, for that commit, exactly the files of the kept manifest
  python3 published.py install --repo OWNER/NAME --tag vX.Y.Z --commit SHA --manifest SHA256 --state-of-release FILE
                               --source CHECKOUT --tools DIR --evidence DIR [--waive-age]
      installs by the documented commands, by hand and with mise, and checks what they install

MANIFEST is the checksum of SHA256SUMS that was kept before the release was published. Everything is measured
against it, so files that merely agree with each other do not pass. `install` has no token and builds nothing.

mise offers a release to a command that names no version only some time after its publication. Until then it refuses
the command or, when there is an older release, installs that one without a word. While that is so, the route is
"pending", with the time it ends, and the verdict is "incomplete", not "passed". --waive-age allows the
limit to be lifted for that one command, in a rehearsal repository only. The command runs as written first. Only when
it does not get this release for its age does it run once more without the limit, and the result says so."""

import argparse
import datetime
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time

import archive
import binary
import collect
import documented
import github
import live
import package
import pins
import runtime
import verify
from common import PRODUCT, TARGETS, Refused, fetch, host_target, read_text, require, sha256_file, write_json, write_text

UTC = datetime.timezone.utc
AGE_LIMIT = re.compile(r"no versions found for (\S+) matching minimum_release_age \((\d+)h\): it hid \d+ releases?, the newest being (\S+) \(released ")
WAIVED = "MISE_MINIMUM_RELEASE_AGE=0s"
LIMIT_WAIT = 20 * 60


# ------------------------------------------------------------------ calculations

def instant(text):
    require(isinstance(text, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", text), "no time of publication: %r" % (text,))
    try:
        return datetime.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        raise Refused("no time of publication: %r" % text)


def too_young(status, output, repo, version, published_at, now):
    """When the client itself refused the command because of this release's age: the time when that ends.
    None when the command succeeded. Any other failure is a refusal here."""
    published = instant(published_at)
    require(published <= now + datetime.timedelta(minutes=10), "the release is published in the future: %s" % published_at)
    if status == 0:
        return None
    said = AGE_LIMIT.search(" ".join(output.split()))
    require(said, "mise failed, and not because of the age of the release:\n%s" % output[-1500:])
    require(said.group(1) == "github:" + repo and said.group(3) == version, "mise holds back %s of %s, not %s" % (said.group(3), said.group(1), version))
    ends = published + datetime.timedelta(hours=int(said.group(2)))
    require(now < ends, "mise holds the release back although it is older than %s hours (published %s)" % (said.group(2), published_at))
    return ends


def passed_over(selected, chosen, version, target, published_at, now):
    """When the command without a version installed an older release because this one is still too young for the client:
    the time when that ends. None when it is anything else, which is then judged like every installation."""
    ends = instant(published_at) + datetime.timedelta(hours=pins.MISE_AGE_HOURS)
    number = lambda v: tuple(map(int, v.split("."))) if re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", v) else None
    older = number(chosen) is not None and number(chosen) < number(version)
    return ends if now < ends and older and selected == [package.asset_name("v" + chosen, target)] else None


ROUTES = ("by hand", "mise, fixed version", "mise, no version")


def verdict(routes, wanted):
    """"passed" only when every route ran as it is written; "incomplete" while something is pending or was waived. A route
    that passed has to show that it installed `wanted`: the archive for this system and the program in it."""
    require(set(routes) == set(ROUTES), "not every route was tried")
    failed = ["%s: %s" % (name, routes[name].get("why")) for name in ROUTES if routes[name]["state"] in ("failed", "not run")]
    require(not failed, "\n".join(failed))
    other = [name for name in ROUTES if routes[name]["state"].startswith("passed") and (not wanted or routes[name].get("installed") != wanted)]
    require(not other, "nothing shows that the program of the archive was installed: %s" % ", ".join(other))
    states = [r["state"] for r in routes.values()]
    require(all(s in ("passed", "pending", "passed, not as written") for s in states) and [routes[k]["state"] for k in ROUTES[:2]] == ["passed"] * 2, "a route failed")
    return "passed" if set(states) == {"passed"} else "incomplete"


# ------------------------------------------------------------------ the release on GitHub

def look(hub, tag, commit, manifest):
    hub.require_commit(tag, commit)
    release = hub.get("releases/tags/" + tag)
    names = sorted([package.asset_name(tag, t) for t in TARGETS] + ["SHA256SUMS"])
    digests = {a.get("name"): str(a.get("digest")).replace("sha256:", "", 1) for a in release.get("assets") or []}
    require(sorted(digests) == names, "the release holds %s" % (", ".join(sorted(map(str, digests))) or "nothing"))
    github.check_release(release, tag, release.get("id"), digests, draft=False)
    require(digests["SHA256SUMS"] == manifest, "SHA256SUMS on GitHub is %s, not the kept one, %s" % (digests["SHA256SUMS"], manifest))
    instant(release.get("published_at"))
    return {"id": release["id"], "tag": tag, "commit": commit, "published_at": release["published_at"], "digests": digests, "latest": hub.get("releases/latest").get("tag_name")}


# ------------------------------------------------------------------ installing

def contents(tree):
    """{path: (mode, checksum)} of every file of a tree, and its directories. Nothing is left out: mise puts nothing into
    the directory of a version, and its own note lies beside it (seen with mise 2026.12.16)."""
    held = {f: (m, sha256_file(os.path.join(tree, f))) for f, m in verify.entries(tree).items()}
    return dict(held, **{d + "/": "directory" for d in verify.directories(tree)})


def shell(command, home, path, env, cwd):
    """A command in an environment made from nothing: no token, no login, no configuration of anybody."""
    clean = dict({"HOME": home, "PATH": path, "TZ": "UTC", "NO_COLOR": "1", "TERM": "dumb"}, **env)
    p = subprocess.run(["/bin/bash", "-eo", "pipefail", "-c", command], env=clean, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=900)
    return p.returncode, p.stdout.decode("utf-8", "replace")


class Session:
    """A shell that takes the blocks of a guide one after the other, as a reader pastes them. Between two blocks the
    caller can look at what the first one left, before the next one uses it."""

    def __init__(self, home, path, cwd, say, limit=900):
        self.say, self.limit = say, limit
        self.shell = subprocess.Popen(["/bin/bash", "--noprofile", "--norc"], env={"HOME": home, "PATH": path, "TZ": "UTC", "TERM": "dumb"}, cwd=cwd,
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.number = 0

    def paste(self, block):
        self.number += 1
        mark = "end-of-block-%d-%s" % (self.number, secrets.token_hex(8))
        self.shell.stdin.write(("%s\nprintf '\\n%%s %%d\\n' %s $?\n" % (block.rstrip("\n"), mark)).encode("utf-8"))
        self.shell.stdin.flush()
        watch = threading.Timer(self.limit, self.shell.kill)
        watch.start()
        output, status = [], None
        try:
            for line in self.shell.stdout:
                text = line.decode("utf-8", "replace")
                if text.startswith(mark + " "):
                    status = int(text.split()[1])
                    break
                output.append(text)
        finally:
            watch.cancel()
        self.say("block %d: exit status %s" % (self.number, status), block + "\n" + "".join(output))
        require(status == 0, "the documented commands ended with status %s:\n%s\n%s" % (status, block, "".join(output)[-1500:]))

    def close(self):
        self.shell.stdin.close()
        self.shell.stdout.close()
        try:
            self.shell.wait(10)
        except subprocess.TimeoutExpired:
            self.shell.kill()
            self.shell.wait()


class Install:
    def __init__(self, a, scratch, release, say):
        self.repo, self.tag, self.version, self.target = a.repo, a.tag, a.tag[1:], host_target()
        self.source, self.manifest, self.scratch, self.release, self.say = a.source, a.manifest, scratch, release, say
        self.tools, self.evidence = os.path.abspath(a.tools), os.path.abspath(a.evidence)
        self.trusted, self.waived = None, False

    def documented(self, where):
        return [documented.for_repository(b, self.repo) if documented.REPOSITORY in b else b for b in documented.commands(read_text(os.path.join(self.source, where[0])), where[1])]

    def one_command(self, where):
        blocks = self.documented(where)
        require(len(blocks) == 1 and len(blocks[0].splitlines()) == 1, "%s has more than one command under %r" % where)
        return blocks[0]

    def fresh(self, name):
        home = os.path.join(self.scratch, name)
        os.makedirs(os.path.join(home, "here"))
        return home

    def compare(self, tree, name):
        """An installed tree is, file for file, the trusted archive. Nothing of it has run yet."""
        require(self.trusted, "there is nothing to compare with")
        require(os.path.isdir(tree), "%s installed nothing at %s" % (name, tree))
        found = contents(tree)
        different = sorted(f for f in set(found) | set(self.trusted) if found.get(f) != self.trusted.get(f))
        require(not different, "%s installed something else than the archive: %s" % (name, ", ".join(different[:5])))

    def wanted(self):
        """What every route has to install: the archive for this system, and the program that the trusted one holds."""
        return self.trusted and {"selected": package.asset_name(self.tag, self.target), "for": self.target, "program": self.trusted[verify.PROGRAM][1]}

    def installed(self, tree, selected):
        """What a route installed, read from the installed files themselves and before any of them runs: the archive that
        was selected, the system and CPU that the program is for, and its checksum."""
        verify.check_program(tree, self.target)
        p = binary.read_program(os.path.join(tree, verify.PROGRAM))
        found = {"selected": selected, "for": "%s-%s" % (p.system, p.cpu), "program": sha256_file(os.path.join(tree, verify.PROGRAM))}
        require(found == self.wanted(), "the installed program is not that of the archive for %s: %s" % (self.target, json.dumps(found, sort_keys=True)))
        return found

    def try_out(self, tree, name, ask_providers=False):
        """The checks of runtime.py on a copy of a compared tree, and once, for all routes, the live checks. One route
        is enough for those: every installed program was compared with the same archive before."""
        base = os.path.join(self.scratch, "check " + name)
        os.makedirs(base)
        copy = os.path.join(base, "tree")
        shutil.copytree(tree, copy)
        for place, image in runtime.places(self.target):
            inside = os.path.join(base, place)
            os.makedirs(inside)
            with runtime.Place(place, image, base) as p:
                runtime.check_commands(p, inside, copy, self.version)
                runtime.check_trust(p, inside, copy)
        return live.check(copy, self.source, base, os.path.join(self.evidence, "live.json")) if ask_providers else None

    def works(self, command, home):
        answer = subprocess.run([command, "--version"], env={"HOME": home, "PATH": "/usr/bin:/bin"}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        require((answer.returncode, answer.stdout) == (0, b"shisan %s\n" % self.version.encode()), "%s --version: %r" % (command, answer))

    def by_hand(self):
        """The guide's blocks: get and compare; unpack; link; run. What was downloaded is compared with the kept
        checksum before it is unpacked, and what was unpacked with the archive before any of it runs."""
        blocks = self.documented(documented.BY_HAND)
        require(len(blocks) == 4, "the guide installs by hand in %d blocks, not in four" % len(blocks))
        get, unpack, link, show = blocks
        require("curl " in get and "tar " not in get and "/bin/shisan" not in get, "the first block does more than get the files and compare them")
        require("tar " in unpack and "--version" not in get + unpack + link and "--version" in show, "a block before the last one runs the program")
        require(re.search(r"^version=%s$" % re.escape(self.version), get, re.M), "the guide at this commit is not for %s" % self.version)
        home = self.fresh("by hand")
        here, name = os.path.join(home, "here"), package.asset_name(self.tag, self.target)
        session = Session(home, "/usr/bin:/bin:/usr/sbin:/sbin", here, self.say)
        try:
            session.paste(get)
            digest = self.trust(here, name)
            session.paste(unpack)
            installed = os.path.join(home, ".local/opt/shisan-" + self.version)
            self.compare(installed, "by hand")
            found = self.installed(installed, name)
            session.paste(link)
            command = os.path.join(home, ".local/bin/shisan")
            require(os.path.realpath(command) == os.path.realpath(os.path.join(installed, verify.PROGRAM)), "the guide links %s" % os.path.realpath(command))
            session.paste(show)
        finally:
            session.close()
        self.works(command, home)
        reached = self.try_out(installed, "by hand", ask_providers=True)
        return {"state": "passed", "command": "\n".join(blocks), "sha256": digest, "installed": found, "live": reached}

    def trust(self, here, name):
        """The files as they were downloaded are the ones that were kept before the publication. Only then is the
        archive unpacked, for the comparison of everything that is installed."""
        sums, file = os.path.join(here, "SHA256SUMS"), os.path.join(here, name)
        require(os.path.isfile(sums) and os.path.isfile(file), "the documented commands left no %s and SHA256SUMS" % name)
        require(sha256_file(sums) == self.manifest, "SHA256SUMS downloads as another file than the kept one")
        digest = collect.read_manifest(read_text(sums), self.tag)[name]
        require(sha256_file(file) == digest, "%s downloads as another file than the kept checksums say" % name)
        tree = os.path.join(self.scratch, "trusted")
        archive.unpack(file, tree)
        verify.check_program(tree, self.target)
        self.trusted = contents(tree)
        return digest

    def mise(self, name, command, env):
        """One documented mise command in fresh state. Waits once when GitHub limits questions without a login."""
        for attempt in (1, 2):
            home = self.fresh("%s %d" % (name, attempt))
            status, output = shell(command, home, self.tools + ":/usr/bin:/bin", env, os.path.join(home, "here"))
            self.say("%s, attempt %d: %s: exit status %d" % (name, attempt, " ".join(["%s=%s" % kv for kv in env.items()] + [command.strip()]), status), output)
            if status == 0 or attempt == 2 or not re.search(r"rate limit", output, re.I):
                return home, status, output
            wait = self.limit_ends()
            self.say("GitHub's limit for questions without a login; waiting %d s" % wait, "")
            time.sleep(wait)

    def limit_ends(self):
        _status, _headers, body = github.GitHub(self.repo, None).request("GET", "https://api.github.com/rate_limit", token=False)
        try:
            wait = int(json.loads(body)["resources"]["core"]["reset"] - time.time()) + 5
        except (ValueError, KeyError, TypeError):
            raise Refused("GitHub limits questions without a login and does not say until when")
        require(wait <= LIMIT_WAIT, "GitHub limits questions without a login for another %d s" % wait)
        return max(wait, 1)

    def ask_mise(self, home, *question):
        env = {"HOME": home, "PATH": self.tools + ":/usr/bin:/bin", "NO_COLOR": "1"}
        p = subprocess.run([os.path.join(self.tools, "mise"), *question], env=env, cwd=os.path.join(home, "here"), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        said = p.stdout.decode("utf-8", "replace")
        require(p.returncode == 0, "mise %s ended with status %d: %s%s" % (" ".join(question), p.returncode, said[-600:], p.stderr.decode("utf-8", "replace")[-600:]))
        return said

    def chosen_by_mise(self, home, output):
        """What mise says that it did: the files that it names, the release that it chose, and where that is installed."""
        selected = sorted(set(re.findall(r"(?<![\w/.-])%s-v[\w.-]+\.tar\.gz(?![\w.-])" % PRODUCT, output)))
        listed = self.ask_mise(home, "ls", "--json")
        try:
            (tool, versions), = json.loads(listed).items()
            one, = versions
            place, version, there = one["install_path"], one["version"], one["installed"]
        except (ValueError, KeyError, TypeError, AttributeError):
            raise Refused("mise lists something else than one tool in one version: %r" % listed[-600:])
        require(tool.split("[")[0] == "github:" + self.repo, "mise installed %s" % tool)
        require(isinstance(version, str) and there is True, "mise chose the release %s and did not install it" % version)
        return selected, version, place

    def installed_by_mise(self, home, name, output):
        """What mise says that it selected and installed is compared with the trusted archive before any of it runs.
        Returns the record of it."""
        selected, version, place = self.chosen_by_mise(home, output)
        require(selected == [package.asset_name(self.tag, self.target)], "mise selected %s, not %s" % (", ".join(selected) or "no file that it names", package.asset_name(self.tag, self.target)))
        require(version == self.version, "mise chose the release %s, not %s" % (version, self.version))
        installed = os.path.realpath(place)
        require(installed.startswith(os.path.realpath(home) + os.sep), "mise installed outside of its own directory: %s" % installed)
        self.compare(installed, name)
        found = self.installed(installed, selected[0])
        which = self.ask_mise(home, "which", "shisan").strip()
        require(which and os.path.realpath(which) == os.path.join(installed, verify.PROGRAM), "mise finds shisan at %r" % which)
        self.works(which, home)
        self.try_out(installed, name)
        return found

    def pinned(self):
        command = self.one_command(documented.PINNED)
        require(command.strip().endswith("@" + self.version), "the guide at this commit is not for %s: %s" % (self.version, command))
        home, status, output = self.mise("mise pinned", command, {})
        require(status == 0, "mise failed:\n%s" % output[-1500:])
        return {"state": "passed", "command": command, "installed": self.installed_by_mise(home, "mise pinned", output)}

    def unpinned(self, waive):
        command = self.one_command(documented.UNPINNED)
        require("@" not in command, "the README's command names a version: %s" % command)
        home, status, output = self.mise("mise unpinned", command, {})
        now, instead = datetime.datetime.now(UTC), {}
        ends = too_young(status, output, self.repo, self.version, self.release["published_at"], now)
        if status == 0:
            selected, version, _place = self.chosen_by_mise(home, output)
            ends = passed_over(selected, version, self.version, self.target, self.release["published_at"], now)
            if ends is None:
                return {"state": "passed", "command": command, "installed": self.installed_by_mise(home, "mise unpinned", output)}
            instead = {"installed instead": version}
        until = ends.strftime("%Y-%m-%dT%H:%M:%SZ")
        if not waive:
            return dict(instead, state="pending", command=command, until=until, then="run this verification again after that time, without a waiver")
        key, value = WAIVED.split("=")
        self.waived = True  # from here on, whatever comes of it
        home, status, output = self.mise("mise unpinned, NOT AS WRITTEN", command, {key: value})
        require(status == 0, "mise failed:\n%s" % output[-1500:])
        return {"state": "passed, not as written", "command": command, "waived with": WAIVED, "as written from": until, "installed": self.installed_by_mise(home, "mise unpinned waived", output)}


def install(a, evidence):
    i, scratch = None, None
    # Every route has its record before anything is tried. It is written also when an error or a signal that reaches this
    # process ends the verification. A job that is cancelled or killed may leave none, and then nothing was verified.
    routes = {name: {"state": "not run", "why": "the verification ended before this was tried"} for name in ROUTES}
    result = {"repository": a.repo, "tag": a.tag, "commit": a.commit, "manifest_sha256": a.manifest, "target": None, "mise": pins.MISE_VERSION, "settings": "none of the client's settings changed", "routes": routes, "verdict": "failed"}

    def try_route(name, route):
        routes[name] = {"state": "failed", "why": "the verification ended while this ran"}
        try:
            routes[name] = route()
        except Exception as e:
            routes[name] = {"state": "failed", "why": github.words(e)}
    try:
        require(not a.waive_age or documented.may_waive(a.repo), "the age limit is not waived for %s" % a.repo)
        require(not [k for k in os.environ if re.search(r"TOKEN|SECRET|PASSWORD", k) and os.environ[k]], "the environment has a token; public files are fetched without one")
        target = result["target"] = host_target()
        with open(os.path.join(evidence, "commands.txt"), "w", encoding="utf-8") as log:
            def say(what, text):
                log.write("== %s\n%s\n" % (what, text.rstrip()))
                log.flush()
            release = json.loads(read_text(a.state_of_release))
            require((release.get("tag"), release.get("commit")) == (a.tag, a.commit) and release["digests"]["SHA256SUMS"] == a.manifest, "%s is about another release" % a.state_of_release)
            result["published_at"] = release["published_at"]
            package.check_source(a.source, a.commit)
            mise = os.path.join(a.tools, "mise")
            fetch(pins.MISE[target][:1], pins.MISE[target][1], mise, os.path.join(evidence, "acquisitions.jsonl"))
            os.chmod(mise, 0o755)
            runtime.fetch_images(target, os.path.join(evidence, "images.jsonl"))
            scratch = os.path.realpath(tempfile.mkdtemp(prefix="shisan-published-", dir=os.environ.get("RUNNER_TEMP")))
            i = Install(a, scratch, release, say)
            try_route("by hand", i.by_hand)
            for name, route in (("mise, fixed version", i.pinned), ("mise, no version", lambda: i.unpinned(a.waive_age))):
                if i.trusted:
                    try_route(name, route)
                else:
                    routes[name]["why"] = "no download was found to be the kept archive, so there is nothing to compare with"
            result["verdict"] = verdict(routes, i.wanted())
    except Exception as e:
        result["failure"] = github.words(e)
        if not i:
            # What kept every route from being tried is the reason of each.
            for r in routes.values():
                r["why"] = result["failure"]
        raise Refused(result["failure"]) from e
    finally:
        if i and i.waived:
            # Used, and not merely allowed: mise may have needed no waiver.
            result["settings"] = "%s for one command: %s" % (WAIVED, routes["mise, no version"]["state"])
        write_json(os.path.join(evidence, "public.json"), result)
        if scratch:
            shutil.rmtree(scratch, ignore_errors=True)
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("look", "install"))
    for name in ("repo", "tag", "commit", "manifest"):
        ap.add_argument("--" + name, required=True)
    for name in ("out", "state-of-release", "source", "tools", "evidence"):
        ap.add_argument("--" + name)
    ap.add_argument("--waive-age", action="store_true")
    a = ap.parse_args()
    try:
        require(re.fullmatch(r"[0-9a-f]{40}", a.commit) and re.fullmatch(r"[0-9a-f]{64}", a.manifest), "a full commit and the checksum of SHA256SUMS are needed")
        if a.what == "look":
            write_json(a.out, look(github.GitHub(a.repo, os.environ.get("GH_TOKEN")), a.tag, a.commit, a.manifest))
            print(read_text(a.out))
            return
        require(a.state_of_release and a.source and a.tools and a.evidence, "install needs --state-of-release, --source, --tools and --evidence")
        os.makedirs(a.evidence, exist_ok=True)
        github.end_by_exception()
        result = install(a, a.evidence)
        print(json.dumps(result, indent=2))
        print("VERDICT: %s" % result["verdict"].upper())
    except Refused as e:
        if a.evidence:
            write_text(os.path.join(a.evidence, "failure.txt"), "%s\n" % e)
        sys.exit("published: %s" % e)


if __name__ == "__main__":
    main()
