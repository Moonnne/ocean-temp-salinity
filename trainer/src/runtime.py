"""Local workstation budgets, no extra dependencies."""
from contextlib import contextmanager
import ctypes
import os


def free_mib():
    if os.name == "nt":
        class Memory(ctypes.Structure):
            _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32),
                        ("total", ctypes.c_uint64), ("available", ctypes.c_uint64),
                        ("rest", ctypes.c_uint64 * 5)]
        mem = Memory()
        mem.length = ctypes.sizeof(mem)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
            return mem.available // 2**20
    if hasattr(os, "sysconf") and "SC_AVPHYS_PAGES" in os.sysconf_names:
        return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") // 2**20
    return 2048


def io_workers():
    return max(1, min(10, (os.cpu_count() or 4) - 2, (free_mib() - 1024) // 64))


@contextmanager
def exclusive(folder):
    # A process lock survives neither normal exit nor a hard crash.
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "trainer.lock").open("a+b") as f:
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SystemExit("Another job holds this directory lock.") from None
        yield
