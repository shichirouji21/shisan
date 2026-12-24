"""Reads a release on GitHub, and fills an empty draft. It never makes a tag or a release, never publishes,
replaces or deletes anything, and tries no write twice.

  python3 github.py commit  --repo OWNER/NAME --tag vX.Y.Z
      the commit of an annotated tag
  python3 github.py draft   --repo OWNER/NAME --tag vX.Y.Z --commit SHA
      the id of the tag's one draft, if it is empty
  python3 github.py attach  --repo OWNER/NAME --tag vX.Y.Z --commit SHA --id ID --bundle DIR
      sends the files of the bundle to that draft, reads all of them back and compares
  python3 github.py inspect --repo OWNER/NAME --tag vX.Y.Z --commit SHA --id ID --bundle DIR [--published]
      compares a filled draft, or with --published the public release, with the bundle; writes nothing

The token is GH_TOKEN. GitHub shows drafts only in the list of releases, and only to who may write."""

import argparse
import contextlib
import http.client
import json
import os
import re
import signal
import sys
import urllib.error
import urllib.parse
import urllib.request

import collect
from common import Refused, require, sha256_bytes, sha256_file

PAGES = 50


class NoAnswer(Refused):
    """GitHub did not say what was asked. This says nothing about what is there."""


@contextlib.contextmanager
def understood():
    """An answer in another form than GitHub's is a refusal like any other, and not a crash that says nothing."""
    try:
        yield
    except (KeyError, TypeError, AttributeError, IndexError, ValueError) as e:
        raise NoAnswer("GitHub answers in a form that is not known here: %s %s" % (type(e).__name__, e))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args):
        return None


class GitHub:
    """GitHub's REST API. The token goes to the API and to the upload address, and nowhere a redirect leads."""

    def __init__(self, repo, token, api="https://api.github.com", uploads="https://uploads.github.com"):
        require(re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+", repo or ""), "not a repository: %r" % repo)
        self.repo, self.token, self.api, self.uploads = repo, token, api, uploads
        self.opener = urllib.request.build_opener(NoRedirect)

    def request(self, method, url, accept="application/vnd.github+json", data=None, token=True, content="application/octet-stream"):
        headers = {"Accept": accept, "User-Agent": "shisan-release", "X-GitHub-Api-Version": "2022-11-28"}
        if token and self.token:
            headers["Authorization"] = "Bearer " + self.token
        if data is not None:
            headers["Content-Type"] = content
        try:
            with self.opener.open(urllib.request.Request(url, data=data, headers=headers, method=method), timeout=300) as answer:
                return answer.status, answer.headers, answer.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()
        except (OSError, http.client.HTTPException) as e:
            raise NoAnswer("GitHub: %s %s: no answer (%s)" % (method, url, e))

    def get(self, path):
        url = "%s/repos/%s" % (self.api, self.repo) + ("/" + path if path else "")
        status, _headers, body = self.request("GET", url)
        if status != 200:
            raise NoAnswer("GitHub: GET %s answers %d: %s" % (path, status, body[:200].decode("utf-8", "replace")))
        try:
            return json.loads(body)
        except ValueError:
            raise NoAnswer("GitHub: GET %s answers something that is not JSON" % path)

    # ---- tags and releases

    def commit(self, tag):
        """The commit that an annotated tag names, through tags of tags if need be."""
        require(re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag), "not a release tag: %r" % tag)
        with understood():
            return self.peel(tag)

    def peel(self, tag):
        ref = self.get("git/ref/tags/" + tag)
        require(isinstance(ref, dict) and ref.get("ref") == "refs/tags/" + tag, "GitHub answers with another ref than %s" % tag)
        held = ref["object"]
        require(held["type"] == "tag", "%s is not an annotated tag" % tag)
        for _ in range(5):
            if held["type"] != "tag":
                break
            held = self.get("git/tags/" + held["sha"])["object"]
        require(held["type"] == "commit" and re.fullmatch(r"[0-9a-f]{40}", held["sha"]), "%s names a %s" % (tag, held["type"]))
        return held["sha"]

    def require_commit(self, tag, commit):
        now = self.commit(tag)
        require(now == commit, "%s names the commit %s, not %s" % (tag, now, commit))

    def releases(self):
        found = []
        for page in range(1, PAGES + 1):
            held = self.get("releases?per_page=100&page=%d" % page)
            require(isinstance(held, list), "GitHub's list of releases is no list")
            if not held:
                return found
            found += held
        raise Refused("the list of releases does not end")

    def draft(self, tag, commit):
        self.require_commit(tag, commit)
        with understood():
            matching = [r for r in self.releases() if r["tag_name"] == tag]
            require(len(matching) == 1, "%d releases for %s; exactly one is needed" % (len(matching), tag))
            check_release(matching[0], tag, matching[0]["id"], {}, draft=True)
            return matching[0]["id"]

    def release(self, release_id):
        require(re.fullmatch(r"[1-9][0-9]*", str(release_id)), "not the id of a release: %r" % release_id)
        return self.get("releases/%s" % release_id)

    def download(self, asset):
        """The bytes of an asset, from GitHub's storage without the token."""
        url = "%s/repos/%s/releases/assets/%d" % (self.api, self.repo, asset["id"])
        status, headers, body = self.request("GET", url, accept="application/octet-stream")
        for _ in range(5):
            if status not in (301, 302, 303, 307, 308):
                break
            url = urllib.parse.urljoin(url, headers.get("Location") or "")
            require(url.startswith("https://") or url.startswith(self.api + "/"), "%s is offered at %s" % (asset["name"], url.split("?")[0]))
            status, headers, body = self.request("GET", url, accept="*/*", token=False)
        require(status == 200, "%s cannot be downloaded: %d" % (asset["name"], status))
        return body

    # ---- the one that writes

    def attach(self, tag, commit, release_id, bundle, say=print):
        """Fills the empty draft. When an error or a signal that reaches this process ends it, it says which writes it
        began, and then what the draft holds. A cancelled job may say nothing: the runner signals the step's shell."""
        sent, tried = {}, []
        try:
            # Read and compared before the first write, so that nothing here can fail on the way.
            digests = files_of(bundle, tag)
            files = {name: read_bytes(os.path.join(bundle, name)) for name in sorted(digests)}
            changed = [name for name, data in files.items() if sha256_bytes(data) != digests[name]]
            require(not changed, "%s changed" % ", ".join(changed))
            with understood():
                require(str(self.draft(tag, commit)) == str(release_id), "the empty draft of %s is not %s" % (tag, release_id))
                for name, data in files.items():
                    # Again before each file: nobody else may be changing the release, and this is how it would show.
                    self.require_commit(tag, commit)
                    check_release(self.release(release_id), tag, release_id, sent, draft=True)
                    tried.append(name)
                    status, _headers, body = self.request("POST", "%s/repos/%s/releases/%s/assets?name=%s" % (self.uploads, self.repo, release_id, urllib.parse.quote(name)), data=data)
                    require(status == 201, "sending %s was answered with %d: %s" % (name, status, body[:200].decode("utf-8", "replace")))
                    sent[name] = digests[name]
                    say("attached %s" % name)
                self.compare(tag, commit, release_id, bundle, draft=True, say=say)
        except BaseException as e:
            writes = "Writes begun: %s; confirmed: %s." % (", ".join(tried), ", ".join(sorted(sent)) or "none") if tried else "No file was sent."
            told = "%s\n%s Nothing was tried again, and nothing was removed." % (words(e), writes)
            # A signal may come while GitHub is asked what the draft holds, so what is known here is said before that.
            print("github: stopped: %s" % told, file=sys.stderr, flush=True)
            held = self.holdings(release_id)
            if isinstance(e, Exception):
                raise Refused("%s\n%s" % (told, held)) from e
            print(held, file=sys.stderr, flush=True)
            raise

    def holdings(self, release_id):
        """What a release holds now, file by file, for whoever has to look at it. It never fails itself."""
        try:
            release = self.release(release_id)
            state = "draft" if release["draft"] else "PUBLISHED release"
            files = ["  %s, %s bytes, %s, %s" % (a.get("name"), a.get("size"), a.get("state"), a.get("digest")) for a in release["assets"]]
            return "The %s %s of %s holds %d files:\n%s" % (state, release_id, release.get("tag_name"), len(files), "\n".join(files) or "  nothing")
        except Exception as e:
            return "What the draft holds is not known: %s" % words(e)

    def compare(self, tag, commit, release_id, bundle, draft, say=print):
        digests = files_of(bundle, tag)
        self.require_commit(tag, commit)
        with understood():
            self.compare_files(tag, release_id, digests, draft, say)

    def compare_files(self, tag, release_id, digests, draft, say):
        release = self.release(release_id)
        check_release(release, tag, release_id, digests, draft)
        for asset in release["assets"]:
            got = sha256_bytes(self.download(asset))
            require(got == digests[asset["name"]], "%s downloads with the checksum %s, not %s" % (asset["name"], got, digests[asset["name"]]))
            say("the same after a download: %s  %s" % (got, asset["name"]))
        check_release(self.release(release_id), tag, release_id, digests, draft)


def words(error):
    """An error as a reader needs it: the words of a refusal, and of anything else its kind as well."""
    return str(error) if isinstance(error, Refused) else "%s: %s" % (type(error).__name__, error)


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def ended(number, _frame):
    """A signal that asks this program to end becomes an exception, so that it can still say or write what it knows."""
    raise SystemExit("ended by signal %d" % number)


def end_by_exception():
    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, ended)


def files_of(bundle, tag):
    """All files of a checked bundle, SHA256SUMS too, with their checksums."""
    digests = collect.check_bundle(bundle, tag)
    return dict(digests, SHA256SUMS=sha256_file(os.path.join(bundle, "SHA256SUMS")))


def check_release(release, tag, release_id, digests, draft):
    """Refuses a release that is not this one, in this state, with exactly these files."""
    require(isinstance(release, dict) and isinstance(release.get("assets"), list), "GitHub's answer is no release")
    require(str(release.get("id")) == str(release_id) and release.get("tag_name") == tag, "release %s is for %s" % (release.get("id"), release.get("tag_name")))
    require(release.get("draft") is draft, "the release of %s is %s" % (tag, "published; its files are final" if draft else "still a draft"))
    require(not draft or not release.get("immutable"), "the release of %s cannot be changed" % tag)
    require(not release.get("prerelease"), "the release of %s is a prerelease" % tag)
    names = [a["name"] for a in release["assets"]]
    require(sorted(names) == sorted(digests), "the release of %s holds %s; expected: %s" % (tag, ", ".join(sorted(names)) or "nothing", ", ".join(sorted(digests)) or "nothing"))
    for a in release["assets"]:
        require(a.get("state") == "uploaded" and a.get("digest") == "sha256:" + digests[a["name"]], "%s is %s with %s, not sha256:%s" % (a["name"], a.get("state"), a.get("digest"), digests[a["name"]]))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("commit", "draft", "attach", "inspect"))
    ap.add_argument("--repo", required=True)
    ap.add_argument("--tag", required=True)
    for name in ("commit", "id", "bundle"):
        ap.add_argument("--" + name, dest="given_" + name)
    ap.add_argument("--published", action="store_true")
    a = ap.parse_args()
    try:
        hub = GitHub(a.repo, os.environ.get("GH_TOKEN"))
        require(a.command == "commit" or re.fullmatch(r"[0-9a-f]{40}", a.given_commit or ""), "--commit needs a full commit")
        require(a.command in ("commit", "draft") or (a.given_id and a.given_bundle), "--id and --bundle are needed")
        if a.command == "commit":
            print(hub.commit(a.tag))
        elif a.command == "draft":
            print(hub.draft(a.tag, a.given_commit))
        elif a.command == "attach":
            end_by_exception()
            hub.attach(a.tag, a.given_commit, a.given_id, a.given_bundle)
            print("the draft of %s holds the bundle; it is not published" % a.tag)
        else:
            hub.compare(a.tag, a.given_commit, a.given_id, a.given_bundle, draft=not a.published)
            print("the %s of %s is the bundle" % ("public release" if a.published else "draft", a.tag))
    except Refused as e:
        sys.exit("github: refused: %s" % e)


if __name__ == "__main__":
    main()
