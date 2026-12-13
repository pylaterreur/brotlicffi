"""Instrumented copy of test_decompressor_concurrency from main (6fa0ca8).

Same threads, barrier, sleeps and input as the test, plus a lock wrapper
that logs when each thread acquires (or fails to acquire) and releases
the decompressor's lock. Prints one JSON line per run.

usage: python timeline.py RUNS [INPUT_MIB]
"""
import json
import queue
import sys
import threading
import time

import brotlicffi

now = time.perf_counter_ns


class TracingLock:
    def __init__(self, lock, log):
        self._lock = lock
        self._log = log

    def acquire(self, blocking=True, timeout=-1):
        ok = self._lock.acquire(blocking, timeout)
        self._log.append(
            (now(), threading.current_thread().name, "acq" if ok else "busy"))
        return ok

    def release(self):
        self._log.append((now(), threading.current_thread().name, "rel"))
        self._lock.release()


def make_decompress_input(size):
    compressor = brotlicffi.Compressor(quality=1)
    prologue = compressor.process(b'b')
    prologue += compressor.flush()
    filler = compressor.process(b'c')
    filler += compressor.flush()
    epilogue = compressor.finish()
    return b''.join(
        [prologue] + [filler] * (size // len(filler)) + [epilogue])


def t1(compressed, decompressor, barrier, results, log):
    barrier.wait()
    log.append((now(), "T1", "go"))
    _ = decompressor.process(compressed)
    if decompressor.is_finished():
        results.put(1)


def make_other(name, call, value):
    def other(decompressor, barrier, results, log):
        barrier.wait()
        log.append((now(), name, "go"))
        time.sleep(.001)
        log.append((now(), name, "call"))
        try:
            call(decompressor)
        except brotlicffi.error:
            results.put(value)
    return other


OTHERS = [
    ("T2", lambda d: d.process(b''), 2),
    ("T3", lambda d: d.can_accept_more_data(), 3),
    ("T4", lambda d: d.is_finished(), 4),
]


def run_once(compressed):
    log = []
    decompressor = brotlicffi.Decompressor()
    decompressor.lock = TracingLock(decompressor.lock, log)
    results = queue.Queue()
    barrier = threading.Barrier(4)
    threads = [threading.Thread(
        name="T1", target=t1,
        args=(compressed, decompressor, barrier, results, log))]
    for name, call, value in OTHERS:
        threads.append(threading.Thread(
            name=name, target=make_other(name, call, value),
            args=(decompressor, barrier, results, log)))
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    got = sorted(results.queue)
    t0 = min(t for t, _, ev in log if ev == "go")
    events = [
        "%s:%s@%.3f" % (who, ev, (t - t0) / 1e6) for t, who, ev in sorted(log)]
    return got, events


def main():
    runs = int(sys.argv[1])
    mib = int(sys.argv[2]) if len(sys.argv) > 2 else 16
    compressed = make_decompress_input(mib * 1024 * 1024)
    for i in range(runs):
        got, events = run_once(compressed)
        print(json.dumps({"ok": got == [1, 2, 3, 4], "results": got,
                          "events": events}), flush=True)


if __name__ == "__main__":
    main()
