"""A `docker` that only remembers. It gives ids like the real one and refuses to work with what it did not make."""

import json
import os
import stat
import sys

SCRIPT = '''#!%s
import hashlib, json, os, sys
state = %r
held = json.load(open(state))
argv = sys.argv[1:]
held["log"].append(argv)
def end(code, out=""):
    json.dump(held, open(state, "w"))
    sys.stdout.write(out)
    sys.exit(code)
what = argv[0]
for fault in held["faults"]:
    if argv[:len(fault)] == fault:
        end(1, "made to fail\\n")
new = hashlib.sha256(str(len(held["log"])).encode()).hexdigest()
if what == "pull":
    end(0)
if what == "create":
    held["containers"].append(new)
    end(0, new + "\\n")
if what == "commit":
    held["images"].append("sha256:" + new)
    end(0, "sha256:" + new + "\\n")
if what in ("start", "exec"):
    who = [a for a in argv[1:] if len(a) == 64]
    if not who or who[0] not in held["containers"]:
        end(1, "no such container\\n")
    if what == "exec" and argv[-1] == "/sys/class/net":
        end(0, held["network"] + "\\n")
    end(0)
if what == "rm":
    if argv[-1] not in held["containers"]:
        end(1, "no such container\\n")
    held["containers"].remove(argv[-1])
    end(0)
if what == "rmi":
    if argv[-1] not in held["images"]:
        end(1, "no such image\\n")
    held["images"].remove(argv[-1])
    end(0)
end(2, "not a command of this stand-in\\n")
'''


class FakeDocker:
    def __init__(self, directory, containers=(), images=(), faults=(), network="lo"):
        self.state = os.path.join(directory, "docker.json")
        with open(self.state, "w") as f:
            json.dump({"containers": list(containers), "images": list(images), "faults": [list(f) for f in faults], "network": network, "log": []}, f)
        path = os.path.join(directory, "docker")
        with open(path, "w") as f:
            f.write(SCRIPT % (sys.executable, self.state))
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)

    def __getattr__(self, name):
        with open(self.state) as f:
            return json.load(f)[name]
