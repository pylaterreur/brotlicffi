"""Mutation check for test/test_multithreaded_sharing.py.

usage: python mutants.py OUT_DIR REPS

Copies the installed brotlicffi package (extension module included) to
OUT_DIR/<mutant>/brotlicffi/ for every mutant below, with a mutated _api.py,
runs the test file REPS times against each copy and checks the outcome.
Each replacement must match exactly the expected number of times inside the
named method, so a mutant can't silently be a no-op. Exits 1 if any outcome
differs from the expected one.
"""
import os
import re
import shutil
import subprocess
import sys

import brotlicffi

ACQ = "if not self.lock.acquire(blocking=False):"
REL = "self.lock.release()"


def method_span(src, cls, name):
    start = src.index("\nclass %s(" % cls)
    m = re.compile(r"\n    def %s\(" % re.escape(name)).search(src, start)
    end = re.compile(r"\n    (def |\w+ = )|\nclass ").search(src, m.end())
    return m.start(), (end.start() if end else len(src))


def in_method(cls, name, *pairs):
    def apply(src):
        a, b = method_span(src, cls, name)
        body = src[a:b]
        for old, new, count in pairs:
            assert body.count(old) == count, (cls, name, old, body.count(old))
            body = body.replace(old, new)
        return src[:a] + body + src[b:]
    return apply


def unguarded(cls, name):
    """The method neither checks nor takes the lock."""
    return in_method(cls, name, (ACQ, "if False:", 1), (REL, "pass", 1))


def everywhere(src):
    """No locking at all."""
    assert src.count("self.lock.acquire(blocking=False)") == 6
    assert src.count(REL) == 6
    return (src.replace("self.lock.acquire(blocking=False)", "True")
               .replace("if not True:", "if False:").replace(REL, "pass"))


MUTANTS = {
    "dec-is_finished-unguarded": unguarded("Decompressor", "is_finished"),
    "dec-can_accept_more_data-unguarded":
        unguarded("Decompressor", "can_accept_more_data"),
    "dec-decompress-unguarded": unguarded("Decompressor", "decompress"),
    # Takes the lock, but drops it before doing the work.
    "dec-decompress-early-release": in_method(
        "Decompressor", "decompress",
        ("        try:\n"
         "            chunks = self._decompress(data, output_buffer_limit)\n"
         "        finally:\n"
         "            self.lock.release()\n",
         "        self.lock.release()\n"
         "        chunks = self._decompress(data, output_buffer_limit)\n",
         1)),
    # A rejected call releases the lock that the other thread holds.
    "dec-decompress-rejection-releases": in_method(
        "Decompressor", "decompress",
        ("        if not self.lock.acquire(blocking=False):\n"
         "            raise error(\n"
         "                \"Concurrently sharing Decompressor instances is not"
         " allowed\")\n"
         "        try:\n"
         "            chunks",
         "        try:\n"
         "            if not self.lock.acquire(blocking=False):\n"
         "                raise error(\n"
         "                    \"Concurrently sharing Decompressor instances is"
         " not allowed\")\n"
         "            chunks",
         1)),
    "dec-decompress-blocking-acquire": in_method(
        "Decompressor", "decompress",
        (ACQ, "if not self.lock.acquire(blocking=True):", 1)),
    "comp-_compress-unguarded": unguarded("Compressor", "_compress"),
    "comp-_compress-early-release": in_method(
        "Compressor", "_compress",
        ("                \"Concurrently sharing Compressor objects is not"
         " allowed\")\n"
         "        try:\n",
         "                \"Concurrently sharing Compressor objects is not"
         " allowed\")\n"
         "        self.lock.release()\n"
         "        try:\n",
         1),
        ("        finally:\n            self.lock.release()\n",
         "        finally:\n            pass\n", 1)),
    # flush() and finish() go through _compress(), which checks the lock too.
    "comp-flush-unguarded": unguarded("Compressor", "flush"),
    "comp-finish-unguarded": unguarded("Compressor", "finish"),
    "no-locking": everywhere,
}


# Expected outcome of the test file against each mutant. flush() and finish()
# call _compress(), which checks the lock too, so removing their own check
# doesn't change what a concurrent call sees. With a blocking acquire the
# concurrent call waits for the paused thread, which waits for the test:
# the test hangs.
EXPECTED = dict.fromkeys(MUTANTS, "fail")
EXPECTED.update({
    "baseline": "pass",
    "comp-flush-unguarded": "pass",
    "comp-finish-unguarded": "pass",
    "dec-decompress-blocking-acquire": "timeout",
})


def run(path, timeout):
    env = dict(os.environ, PYTHONPATH=path)
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q",
             "test/test_multithreaded_sharing.py"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            universal_newlines=True, env=env, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return "timeout", ""
    asserts = [line.strip() for line in proc.stdout.splitlines()
               if line.startswith("E ") and "assert" in line]
    return ("pass" if proc.returncode == 0 else "fail"), " ".join(asserts)


def main():
    out, reps = sys.argv[1], int(sys.argv[2])
    src_pkg = os.path.dirname(brotlicffi.__file__)
    with open(os.path.join(src_pkg, "_api.py")) as f:
        src = f.read()
    ok = True
    for name in ["baseline"] + list(MUTANTS):
        dst = os.path.join(out, name)
        shutil.rmtree(dst, ignore_errors=True)
        shutil.copytree(src_pkg, os.path.join(dst, "brotlicffi"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        if name != "baseline":
            mutated = MUTANTS[name](src)
            assert mutated != src, name
            with open(os.path.join(dst, "brotlicffi", "_api.py"), "w") as f:
                f.write(mutated)
        expected = EXPECTED[name]
        n = 1 if expected == "timeout" else reps
        outcomes = [run(dst, 60) for _ in range(n)]
        good = all(outcome == expected for outcome, _ in outcomes)
        ok = ok and good
        print("%-36s expected %-7s got %-30s %s %s" % (
            name, expected, ",".join(o for o, _ in outcomes),
            "OK" if good else "UNEXPECTED",
            sorted({a for _, a in outcomes if a})), flush=True)
    print("RESULT mutants: %s" % ("all as expected" if ok else "UNEXPECTED"))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
