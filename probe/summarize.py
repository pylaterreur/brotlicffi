"""Summarize the JSON lines written by timeline.py.

usage: python summarize.py TIMELINE.jsonl

Prints the first five failing runs with their event sequence, the failure
patterns, and when the first thread had taken the lock, counted from the
first thread to leave the barrier.
"""
import collections
import json
import sys


def first(events, who, what):
    for event in events:
        name, rest = event.split(":", 1)
        kind, at = rest.split("@")
        if name == who and kind == what:
            return float(at)
    return None


def quantile(values, p):
    return values[min(len(values) - 1, int(p * len(values)))]


def main():
    runs = fails = 0
    patterns = collections.Counter()
    delays = []
    with open(sys.argv[1]) as f:
        for line in f:
            if not line.startswith("{"):
                continue
            run = json.loads(line)
            runs += 1
            acquired = first(run["events"], "T1", "acq")
            if acquired is not None:
                delays.append(acquired)
            if not run["ok"]:
                fails += 1
                patterns[str(run["results"])] += 1
                if fails <= 5:
                    print("FAIL", run["results"], " ".join(run["events"]))
    delays.sort()
    print("RESULT timeline: %d of %d runs failed, results %s"
          % (fails, runs, dict(patterns)))
    if delays:
        print("T1 took the lock this many ms after the first thread left the"
              " barrier: p50 %.3f, p90 %.3f, p99 %.3f, max %.3f"
              % (quantile(delays, .5), quantile(delays, .9),
                 quantile(delays, .99), delays[-1]))


if __name__ == "__main__":
    main()
