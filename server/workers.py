"""Single-process background work for the API, with cooperative shutdown."""

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime
import logging
from threading import Event
from time import monotonic

from server.datasets import service
from server.datasets.forecast_catalog import expire_forecasts
from server.datasets.forecast_storage import ensure_forecast_directories
from server.datasets.preprocess import process_pending
from server.datasets.sync import synchronize


log = logging.getLogger(__name__)


async def periodic(stop, interval, action, *, immediate=False):
    while not stop.is_set():
        if not immediate:
            try:
                await asyncio.wait_for(stop.wait(), timeout=interval)
                return
            except TimeoutError:
                pass
        immediate = False
        try:
            await action()
        except Exception as exc:
            # Keep independent jobs alive after a transient failure, without logging credentials.
            log.warning("job=%s failed=%s", action.__name__, type(exc).__name__)


@asynccontextmanager
async def background_tasks(state, config):
    ensure_forecast_directories()
    stop = asyncio.Event()
    stopping = Event()

    async def scan(one=False):
        start = monotonic()
        try:
            await asyncio.to_thread(process_pending, one=one)
        except OSError as exc:
            log.warning("job=preprocess failed=%s", type(exc).__name__)
        if not one:
            log.info("job=initial_scan elapsed_s=%.3f", monotonic() - start)

    async def cleanup():
        try:
            await asyncio.to_thread(expire_forecasts, datetime.now(UTC).date())
        except OSError as exc:
            log.warning("job=expire_forecasts failed=%s", type(exc).__name__)

    await scan()
    await cleanup()
    last_scan = monotonic()

    async def process_next():
        nonlocal last_scan
        now = monotonic()
        idle = not state.requests and now - state.last_request >= 5
        if idle or now - last_scan >= 10:
            await scan(one=True)
            last_scan = monotonic()

    async def trim():
        cache = service.BLOCKS
        cache.trim()
        log.debug("job=cache bytes=%d hits=%d loads=%d", cache.size, cache.hits, cache.misses)

    async def sync():
        start = monotonic()
        failures = await asyncio.to_thread(synchronize, config, stopping=stopping.is_set)
        log.info("job=sync incomplete=%d elapsed_s=%.3f", failures, monotonic() - start)

    async with asyncio.TaskGroup() as jobs:
        jobs.create_task(periodic(stop, 5, process_next))
        jobs.create_task(periodic(stop, 3600, cleanup))
        jobs.create_task(periodic(stop, min(5, service.BLOCKS.idle), trim))
        if config.auto_sync:
            jobs.create_task(periodic(stop, config.check_interval_minutes * 60, sync, immediate=True))
        try:
            yield
        finally:
            stopping.set()
            stop.set()
