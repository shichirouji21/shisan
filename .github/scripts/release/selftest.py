"""Runs the tests of the release scripts, each file in a process of its own. Fails when a test fails or is skipped,
when a file has none, or when a file does not say how it ended."""

import ast
import concurrent.futures
import glob
import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


def one(name):
    sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
    result = unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.loadTestsFromName(name))
    print(json.dumps([result.testsRun, len(result.failures), len(result.errors), len(result.skipped)]))


def twice(path):
    """Tests of a file that Python drops without a word, because a later one of the same class has their name."""
    with open(path, encoding="utf-8") as f:
        classes = [c for c in ast.parse(f.read()).body if isinstance(c, ast.ClassDef)]
    held = [(c.name, d.name) for c in classes for d in c.body if isinstance(d, ast.FunctionDef)] + [(c.name, "") for c in classes]
    return sorted({"%s.%s" % h for h in held if held.count(h) > 1})


def main():
    dropped = [n for p in sorted(glob.glob(os.path.join(HERE, "tests", "*.py"))) for n in twice(p)]
    if dropped:
        sys.exit("selftest: there twice, so one of them never runs: %s" % ", ".join(dropped))
    names = sorted(os.path.basename(p)[:-3] for p in glob.glob(os.path.join(HERE, "tests", "test_*.py")))
    start = lambda name: subprocess.run([sys.executable, "-B", os.path.abspath(__file__), name], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    total, good = [0, 0, 0, 0], bool(names)
    with concurrent.futures.ThreadPoolExecutor(max(2, (os.cpu_count() or 2) // 2)) as pool:
        for name, p in zip(names, pool.map(start, names)):
            try:
                counts = json.loads(p.stdout.decode().splitlines()[-1])
            except (ValueError, IndexError):
                counts = [0, 0, 1, 0]
            fine = p.returncode == 0 and counts[0] > 0 and counts[1:] == [0, 0, 0]
            print("%-20s %3d tests%s" % (name, counts[0], "" if fine else "  NOT GOOD"))
            if not fine:
                sys.stderr.write(p.stderr.decode("utf-8", "replace"))
            total, good = [a + b for a, b in zip(total, counts)], good and fine
    print("selftest: %d tests, %d failures, %d errors, %d skipped" % tuple(total))
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(one(sys.argv[1]) if len(sys.argv) == 2 else main())
