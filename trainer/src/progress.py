"""Live metrics for the standalone Copernicus downloader, scoped to this process."""
from collections import deque
from contextlib import contextmanager
import os
from threading import Event, Lock, Thread
from time import monotonic

from tqdm import tqdm


def size(value):
    for unit in ("B", "KiB", "MiB", "GiB"):
        if value < 1024 or unit == "GiB":
            return f"{value:.1f}{unit}"
        value /= 1024


class CountedBody:
    """The Toolbox normally reads the whole S3 object in one blocking read."""
    def __init__(self, body, add):
        self.body = body
        self.add = add

    def __getattr__(self, name):
        return getattr(self.body, name)

    def read(self, amt=None):
        if amt is not None:
            chunk = self.body.read(amt)
            self.add(len(chunk))
            return chunk
        chunks = []
        while chunk := self.body.read(65536):
            self.add(len(chunk))
            chunks.append(chunk)
        return b"".join(chunks)


@contextmanager
def meter_s3(meter):
    # Each Toolbox Zarr store creates its own boto3 session. Attach only for
    # the lifetime of this CLI run. Do not log object URLs, keys or headers.
    try:
        from copernicusmarine.core_functions import sessions
    except ImportError:
        sessions = None
    factory = getattr(sessions, "get_configured_boto3_session", None)
    if os.environ.get("TRAINER_S3_METER") == "0":
        yield
        return
    if not callable(factory):
        tqdm.write("S3 counters unavailable with this Toolbox version.")
        yield
        return

    def observe(parsed, **kwargs):
        if not isinstance(parsed, dict):
            return
        if callable(getattr(parsed.get("Body"), "read", None)):
            parsed["Body"] = CountedBody(parsed["Body"], meter.add)
        meta = parsed.get("ResponseMetadata")
        if isinstance(meta, dict) and isinstance(meta.get("RetryAttempts"), int):
            with meter.lock:
                meter.retries += meta["RetryAttempts"]

    def create(*args, **kwargs):
        result = factory(*args, **kwargs)
        try:
            result[0].meta.events.register("after-call.s3.GetObject", observe)
        except (AttributeError, IndexError, KeyError, TypeError, ValueError):
            tqdm.write("S3 counters unavailable. Continuing without transfer statistics.")
        return result

    sessions.get_configured_boto3_session = create
    try:
        yield
    finally:
        sessions.get_configured_boto3_session = factory


class Progress:
    def __init__(self, total, pending):
        self.total = total
        self.done = self.initial = total - pending
        self.lock = Lock()
        self.stop = Event()
        self.received = self.retries = 0
        self.started = self.phase_start = monotonic()
        self.phase = "Connecting"
        self.samples = deque([(self.started, 0)])
        self.intervals = deque(maxlen=30)
        self.last_done = None

    def add(self, amount):
        with self.lock:
            self.received += amount

    def stage(self, name):
        with self.lock:
            self.phase = name
            self.phase_start = monotonic()

    def complete(self, message):
        with self.lock:
            now = monotonic()
            if self.last_done is not None:
                self.intervals.append(now - self.last_done)
            self.last_done = now
            self.done += 1
            done = self.done
        tqdm.write(f"[{done}/{self.total}] {message}")

    def display(self):
        with self.lock:
            now = monotonic()
            self.samples.append((now, self.received))
            while len(self.samples) > 2 and self.samples[1][0] <= now - 5:
                self.samples.popleft()
            when, before = self.samples[0]
            speed = size((self.received-before) / max(now-when, 0.01)) + "/s"
            eta = "--"
            if self.done == self.total:
                eta = "0:00"
            elif len(self.intervals) >= 2:
                remaining = (self.total-self.done)*sum(self.intervals)/len(self.intervals)
                eta = tqdm.format_interval(remaining)
            self.bar.n = self.done
            self.bar.postfix = (f"{self.phase} {now-self.phase_start:.0f}s | S3 {speed} "
                                f"{size(self.received)} | retry {self.retries} | ETA {eta}")
        self.bar.refresh()

    def watch(self):
        while not self.stop.wait(1):
            self.display()

    @contextmanager
    def running(self):
        with meter_s3(self), tqdm(total=self.total, initial=self.initial, ascii=True,
                                  bar_format="{n_fmt}/{total_fmt} {percentage:5.1f}%|{bar:12}|{postfix}") as self.bar:
            worker = Thread(target=self.watch, daemon=True)
            worker.start()
            try:
                yield
            finally:
                self.stop.set()
                worker.join()
                self.display()
        elapsed = monotonic() - self.started
        print(f"Run: {self.done-self.initial} new variable-days in {tqdm.format_interval(elapsed)}; "
              f"S3 received {size(self.received)}, average {size(self.received/max(elapsed, 0.01))}/s.")
