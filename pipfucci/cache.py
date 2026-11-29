"""Results computed from an experiment (graphs, statistics), kept until the experiment changes.

A page asks for the same numbers again and again (opening Figures, going back to it, the
statistics under each figure); with big experiments each answer takes seconds. Answers are kept
under a fingerprint of everything they depend on: the results (a counter bumped whenever they are
saved or reclassified), the settings and the track flags of every experiment involved (the open
one and the ones added for comparison). Two requests for the same answer at the same time share
one computation, so warming the cache in the background never doubles the work.
"""
from __future__ import annotations

import hashlib
import json
import threading
from collections import OrderedDict


def exp_version(exp) -> str:
    """Changes whenever anything a graph or statistic could depend on changes."""
    h = hashlib.blake2b(digest_size=12)
    for part in (str(exp.folder), id(exp.cells), len(exp.cells) if exp.cells is not None else 0, id(exp.tracks),
                 getattr(exp, "data_ver", 0), getattr(exp, "class_ver", 0),
                 (exp.meta or {}).get("run", {}).get("finished")):
        h.update(str(part).encode())
        h.update(b"|")
    h.update(json.dumps(exp.settings.to_dict(), sort_keys=True, default=str).encode())
    h.update(json.dumps(exp.flags, sort_keys=True, default=str).encode())
    return h.hexdigest()


def version(exps) -> str:
    return "+".join(exp_version(e) for e in exps)


class Memo:
    """A small LRU of answers with single-flight: concurrent callers of one key wait for the first."""

    def __init__(self, size: int = 96):
        self.size = size
        self.lock = threading.Lock()
        self.items: OrderedDict = OrderedDict()
        self.flight: dict = {}
        self.hits = self.misses = 0

    def get(self, key, fn):
        while True:
            with self.lock:
                if key in self.items:
                    self.items.move_to_end(key)
                    self.hits += 1
                    return self.items[key]
                ev = self.flight.get(key)
                if ev is None:
                    ev = self.flight[key] = threading.Event()
                    break
            ev.wait()  # someone else is computing it: take their answer, or compute it if they failed
        try:
            val = fn()
        except BaseException:
            with self.lock:
                self.flight.pop(key, None)
            ev.set()
            raise
        with self.lock:
            self.misses += 1
            self.items[key] = val
            self.items.move_to_end(key)
            while len(self.items) > self.size:
                self.items.popitem(last=False)
            self.flight.pop(key, None)
        ev.set()
        return val

    def has(self, key) -> bool:
        with self.lock:
            return key in self.items

    def clear(self) -> None:
        with self.lock:
            self.items.clear()


MEMO = Memo()
