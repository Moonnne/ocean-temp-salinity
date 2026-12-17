"""Small, non-blocking host samples. Only the forecast worker sleeps between chunks."""

import ctypes
import logging
from pathlib import Path
import sys
from time import monotonic, sleep


log = logging.getLogger(__name__)


class _MemoryStatus(ctypes.Structure):
    _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32),
                ("total", ctypes.c_uint64), ("available", ctypes.c_uint64),
                ("rest", ctypes.c_uint64 * 5)]


def host_sample():
    """Return cumulative idle and total CPU ticks and available physical MiB."""
    if sys.platform == "win32":
        kernel = ctypes.windll.kernel32
        idle, system, user = (ctypes.c_uint64() for _ in range(3))
        status = _MemoryStatus()
        status.length = ctypes.sizeof(status)
        if not (kernel.GetSystemTimes(ctypes.byref(idle), ctypes.byref(system), ctypes.byref(user))
                and kernel.GlobalMemoryStatusEx(ctypes.byref(status))):
            raise ctypes.WinError()
        # Windows kernel time already includes idle time.
        return idle.value, system.value + user.value, status.available >> 20
    if sys.platform.startswith("linux"):
        with Path("/proc/stat").open(encoding="ascii") as source:
            ticks = list(map(int, source.readline().split()[1:9]))
        with Path("/proc/meminfo").open(encoding="ascii") as source:
            for line in source:
                if line.startswith("MemAvailable:"):
                    return ticks[3] + ticks[4], sum(ticks), int(line.split()[1]) >> 10
    raise OSError("No supported counters")


class LoadMonitor:
    """CPU and network contention reduce duty cycle. Only scarce RAM stops progress."""

    def __init__(self, settings):
        self.settings = settings
        self.previous = None
        self.next_sample = 0.
        self.last_step = None
        self.cpu = self.available = None
        self.mode = None

    def sample(self, now):
        if now < self.next_sample:
            return
        self.next_sample = now + 2
        try:
            idle, total, self.available = host_sample()
        except (OSError, ValueError, IndexError):
            self.previous = self.available = self.cpu = None
            self.next_sample = now + 60
            return
        if self.previous:
            last_idle, last_total = self.previous
            if total > last_total:
                busy = 100 * (1 - (idle - last_idle) / (total - last_total))
                self.cpu = min(100, max(0, busy))
        self.previous = idle, total

    def permit(self, syncing):
        now = monotonic()
        self.sample(now)
        if self.available is not None and self.available < self.settings.min_available_mib:
            mode = "low_memory"
        elif (syncing or (self.cpu is not None and self.cpu >= self.settings.cpu_soft_percent)
              or (self.available is not None and self.available < 2 * self.settings.min_available_mib)):
            mode = "paced"
        else:
            mode = "normal" if self.available is not None else "counters_unavailable"
        if self.mode != mode:
            self.mode = mode
            log.info("job=forecast mode=%s cpu_pct=%s available_mib=%s sync=%s",
                     mode, round(self.cpu, 1) if self.cpu is not None else None, self.available, syncing)
        if mode == "paced" and self.last_step is not None:
            # Yield roughly one third of each compute/sleep cycle, without
            # penalizing frequent checks or waiting indefinitely for a low CPU.
            sleep(min(0.1, (now - self.last_step) / 2))
        self.last_step = monotonic()
        return mode != "low_memory"
