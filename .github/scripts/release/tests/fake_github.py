"""A GitHub on this machine: enough of its REST API for the release scripts, over real HTTP, with faults on demand."""

import hashlib
import http.server
import json
import re
import sys
import threading
import urllib.parse

from common import sha256_bytes


class FakeGitHub:
    def __init__(self, repo="o/r"):
        self.repo = repo
        self.refs, self.tags, self.releases, self.data = {}, {}, [], {}
        self.said, self.line_end = {}, "\n"   # what a tag object says besides what it names
        self.log = []       # (method, path, had a token)
        self.fault = {}     # (method, regular expression) -> function(handler, number of this call) -> True when it answered
        self.before = None  # called with (method, path) before each answer: somebody else at work
        self.next_id = 100
        hub = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def answer(self, status, body=b"", headers=()):
                body = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                for k, v in headers:
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def handle_one(self, method):
                data = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                hub.log.append((method, self.path, "Authorization" in self.headers))
                if hub.before:
                    hub.before(method, self.path)
                for (m, pattern), fault in hub.fault.items():
                    if m == method and re.search(pattern, self.path):
                        if fault(self, sum(1 for l in hub.log if l[0] == m and re.search(pattern, l[1]))):
                            return
                hub.serve(self, method, data)

            def do_GET(self):
                self.handle_one("GET")

            def do_POST(self):
                self.handle_one("POST")

        class Server(http.server.ThreadingHTTPServer):
            def handle_error(self, request, client_address):
                # A client that hangs up is part of some tests.
                if not isinstance(sys.exc_info()[1], ConnectionError):
                    super().handle_error(request, client_address)

        self.server = Server(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self.server.server_port
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    # ---- what is there

    def tag(self, name, commit, annotated=True):
        if annotated:
            self.refs[name] = {"type": "tag", "sha": self.tag_object(name, commit)}
        else:
            self.refs[name] = {"type": "commit", "sha": commit}

    def tag_object(self, name, commit):
        sha = hashlib.sha1(("tag %s of %s" % (name, commit)).encode()).hexdigest()
        self.tags[sha] = {"type": "commit", "sha": commit}
        return sha

    def release(self, tag, draft=True, **more):
        self.next_id += 1
        r = dict({"id": self.next_id, "tag_name": tag, "draft": draft, "prerelease": False, "immutable": False, "assets": [], "published_at": None if draft else "2026-12-23T00:00:00Z", "author": {"login": "somebody"}}, **more)
        self.releases.append(r)
        return r

    def asset(self, release, name, data, **more):
        self.next_id += 1
        a = dict({"id": self.next_id, "name": name, "size": len(data), "state": "uploaded", "digest": "sha256:" + sha256_bytes(data)}, **more)
        self.data[a["id"]] = data
        release["assets"].append(a)
        return a

    # ---- answers

    def serve(self, h, method, data):
        url = urllib.parse.urlsplit(h.path)
        query = urllib.parse.parse_qs(url.query)
        base = "/repos/%s/" % self.repo
        if url.path.startswith("/storage/"):
            return h.answer(200, self.data[int(url.path.rsplit("/", 1)[1])])
        if not url.path.startswith(base):
            return h.answer(404, {"message": "Not Found"})
        path = url.path[len(base):]
        found = re.fullmatch(r"git/ref/tags/(.+)", path)
        if found and found.group(1) in self.refs:
            return h.answer(200, {"ref": "refs/tags/" + found.group(1), "object": self.refs[found.group(1)]})
        found = re.fullmatch(r"git/tags/(\w+)", path)
        if found and found.group(1) in self.tags:
            return h.answer(200, {"object": self.tags[found.group(1)]})
        if path == "releases":
            size, page = int(query["per_page"][0]), int(query["page"][0])
            return h.answer(200, self.releases[size * (page - 1):size * page])
        found = re.fullmatch(r"releases/tags/(.+)", path)
        if found:
            public = [r for r in self.releases if r["tag_name"] == found.group(1) and not r["draft"]]
            return h.answer(200, public[0]) if public else h.answer(404, {"message": "Not Found"})
        found = re.fullmatch(r"releases/(\d+)", path)
        for r in self.releases:
            if found and r["id"] == int(found.group(1)):
                return h.answer(200, r)
        found = re.fullmatch(r"releases/(\d+)/assets", path)
        if found and method == "POST":
            release = next(r for r in self.releases if r["id"] == int(found.group(1)))
            name = query["name"][0]
            if any(a["name"] == name for a in release["assets"]):
                return h.answer(422, {"message": "already_exists"})
            return h.answer(201, self.asset(release, name, data))
        found = re.fullmatch(r"releases/assets/(\d+)", path)
        if found and int(found.group(1)) in self.data:
            return h.answer(302, b"", [("Location", "%s/storage/%s" % (self.url, found.group(1)))])
        return h.answer(404, {"message": "Not Found"})
