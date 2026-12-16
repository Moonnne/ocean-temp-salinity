"""Local intake shared by the HTTP and CLI adapters. No database dependency."""

from collections import OrderedDict
from contextlib import contextmanager
from threading import Lock
from uuid import uuid4

from server.datasets import service

# Only final results are evicted. Pending files survive a service restart.
_recent = OrderedDict()
_active = {}
_lock = Lock()


@contextmanager
def staging_file():
    path = service.DATA / "downloading" / f"{uuid4().hex}.part"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        yield path
    finally:
        path.unlink(missing_ok=True)


def enqueue(staging, dataset_id, *, track=False):
    prefix = "" if track else "local-"
    target = service.RAW / dataset_id / f"{prefix}{staging.stem}.nc"
    target.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        staging.replace(target)
        if track:
            _active[target.stem] = (dataset_id, "queued")
    return target


def update(path, state, reason=None):
    with _lock:
        if path.stem not in _active or _active[path.stem][0] != path.parent.name:
            return
        if state in ("queued", "processing"):
            _active[path.stem] = (path.parent.name, state)
            return
        del _active[path.stem]
        _recent[path.stem] = dict(upload_id=path.stem, dataset_id=path.parent.name, status=state, reason=reason)
        if len(_recent) > 1024:
            _recent.popitem(last=False)


def status(token):
    with _lock:
        if token in _active:
            key, state = _active[token]
            return dict(upload_id=token, dataset_id=key, status=state, reason=None)
        return _recent.get(token)
