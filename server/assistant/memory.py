"""有界的内存会话历史：让连续提问共享上文，不落库、不跨进程。"""

from collections import OrderedDict
from threading import Lock
from time import monotonic

MAX_SESSIONS = 200


class SessionStore:
    """按会话保存最近的问答，受条数、空闲时间和会话总数三重限制。"""

    def __init__(self):
        self._entries: OrderedDict[str, tuple[float, list[dict]]] = OrderedDict()
        self._lock = Lock()

    def history(self, session_id, messages, ttl_seconds):
        if not session_id or messages <= 0:
            return []
        with self._lock:
            item = self._entries.get(session_id)
            if item is None:
                return []
            seen, turns = item
            if monotonic() - seen > ttl_seconds:
                del self._entries[session_id]
                return []
            self._entries[session_id] = (monotonic(), turns)
            self._entries.move_to_end(session_id)
            return list(turns)

    def remember(self, session_id, turn, messages, ttl_seconds):
        if not session_id or messages <= 0 or not turn:
            return
        with self._lock:
            _, turns = self._entries.get(session_id, (0.0, []))
            self._entries[session_id] = (monotonic(), [*turns, *turn][-messages:])
            self._entries.move_to_end(session_id)
            while len(self._entries) > MAX_SESSIONS:
                self._entries.popitem(last=False)

    def clear(self, session_id):
        with self._lock:
            self._entries.pop(session_id, None)


sessions = SessionStore()
