"""Run a pytest file many times, each in a fresh process, and count failures.

usage: python run_many.py RUNS TESTFILE HOGS [--informational]

HOGS busy-loop processes run alongside, to perturb thread scheduling.
Exits 1 if any run failed, unless --informational is given.
"""
import subprocess
import sys
import time


def main():
    runs, test, hogs = int(sys.argv[1]), sys.argv[2], int(sys.argv[3])
    informational = "--informational" in sys.argv[4:]
    hog_procs = [
        subprocess.Popen([sys.executable, "-c", "while True: pass"])
        for _ in range(hogs)
    ]
    fails = 0
    start = time.monotonic()
    try:
        for i in range(1, runs + 1):
            proc = subprocess.run(
                [sys.executable, "-m", "pytest", "-p", "no:cacheprovider",
                 "-q", test],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                universal_newlines=True,
            )
            if proc.returncode != 0:
                fails += 1
                for line in proc.stdout.splitlines():
                    if line.startswith(("FAILED", "E  ", "ERROR")):
                        print("run %d: %s" % (i, line), flush=True)
    finally:
        for hog in hog_procs:
            hog.kill()
    print("RESULT %s: %d of %d runs failed (%d CPU hogs, %.0f s)"
          % (test, fails, runs, hogs, time.monotonic() - start), flush=True)
    sys.exit(1 if fails and not informational else 0)


if __name__ == "__main__":
    main()
