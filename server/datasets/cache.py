"""Per-process LRU for immutable binary payloads, including HTTP variants."""

from collections import OrderedDict
from concurrent.futures import Future
from threading import Lock
from time import monotonic


class BlockCache:
    def __init__(self, minimum, maximum, idle_seconds):
        self.minimum = minimum
        self.maximum = maximum
        self.idle = idle_seconds
        self.size = 0
        self.hits = self.misses = 0
        self._entries = OrderedDict()
        self._running = {}
        self._lock = Lock()

    def _evict(self):
        _, (_, data) = self._entries.popitem(last=False)
        self.size -= len(data)

    def trim(self):
        """Shrink toward the idle target, then release even the last cold block."""
        with self._lock:
            now = monotonic()
            while self._entries:
                age = now - next(iter(self._entries.values()))[0]
                if age < self.idle or (self.size <= self.minimum and age < 5 * self.idle):
                    break
                self._evict()

    def clear(self):
        with self._lock:
            self._entries.clear()
            self.hits = self.misses = 0
            self.size = 0

    def get(self, key, load, *, spare_only=False, retain=True):
        # Concurrent misses share one result. Never hold the LRU lock during I/O.
        with self._lock:
            entry = self._entries.pop(key, None)
            if entry is not None and monotonic() - entry[0] >= 5 * self.idle:
                self.size -= len(entry[1])
                entry = None
            if entry is not None:
                self.hits += 1
                self._entries[key] = (monotonic(), entry[1])
                return entry[1]
            future = self._running.get(key)
            owner = future is None
            if owner:
                self.misses += 1
                future = self._running[key] = Future()
        if not owner:
            return future.result()
        try:
            data = load()
            with self._lock:
                room = self.size + len(data) <= self.maximum and len(self._entries) < 8192
                if retain and 0 < len(data) <= self.maximum and (room or not spare_only):
                    # Cap key overhead even with many tiny point samples.
                    while self.size + len(data) > self.maximum or len(self._entries) >= 8192:
                        self._evict()
                    self._entries[key] = (monotonic(), data)
                    self.size += len(data)
            future.set_result(data)
            return data
        except BaseException as exc:
            future.set_exception(exc)
            raise
        finally:
            with self._lock:
                del self._running[key]
