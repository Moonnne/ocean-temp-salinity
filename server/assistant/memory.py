"""Bounded, per-process conversation memory. IndexedDB owns persistent history."""

from collections import OrderedDict
from sys import getsizeof
from threading import Lock
from time import monotonic
from weakref import WeakValueDictionary

MAX_SESSIONS = 200
MAX_BYTES = 8 << 20


class Turn:
    """A pending completion cannot restore a cleared or superseded conversation."""


class SessionStore:
    def __init__(self, max_bytes=MAX_BYTES):
        self._entries = OrderedDict()
        self._pending = WeakValueDictionary()
        self._lock = Lock()
        self.max_bytes = max_bytes
        self.size = 0

    def _drop(self, session_id):
        entry = self._entries.pop(session_id, None)
        if entry:
            self.size -= entry[2]

    def _trim(self, now, ttl):
        while self._entries:
            first = next(iter(self._entries))
            if (len(self._entries) <= MAX_SESSIONS and self.size <= self.max_bytes
                    and now - self._entries[first][0] <= ttl):
                break
            self._drop(first)

    def trim(self, ttl):
        with self._lock:
            self._trim(monotonic(), ttl)

    def begin(self, session_id):
        with self._lock:
            turn = Turn()
            self._pending[session_id] = turn
            return turn

    def history(self, session_id, messages, ttl_seconds):
        if not session_id or messages <= 0:
            return []
        with self._lock:
            now = monotonic()
            self._trim(now, ttl_seconds)
            if session_id not in self._entries:
                return []
            _, turns, size = self._entries.pop(session_id)
            self._entries[session_id] = (now, turns, size)
            return turns[-messages:]

    def remember(self, session_id, turn, messages, ttl_seconds, *, restored=(), token=None):
        if not session_id or messages <= 0 or not turn:
            return
        with self._lock:
            if token is not None and self._pending.get(session_id) is not token:
                return
            now = monotonic()
            self._trim(now, ttl_seconds)
            _, turns, _ = self._entries.get(session_id, (now, restored, 0))
            self._drop(session_id)
            turns = [*turns, *turn][-messages:]
            size = getsizeof(turns) + sum(getsizeof(m) + getsizeof(m["content"]) for m in turns)
            self._entries[session_id] = (now, turns, size)
            self.size += size
            self._trim(now, ttl_seconds)

    def clear(self, session_id):
        with self._lock:
            self._pending.pop(session_id, None)
            self._drop(session_id)


sessions = SessionStore()
