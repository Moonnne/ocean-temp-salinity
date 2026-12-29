"""Single-process background work for the API, with cooperative shutdown."""

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime
import logging
from threading import Event
from time import monotonic

from server.assistant.memory import sessions
from server.datasets import service
from server.datasets.forecast_catalog import expire_forecasts
from server.datasets.forecast_storage import ensure_forecast_directories
from server.datasets.preprocess import process_pending
from server.datasets.sync import synchronize
from server.forecasting.load import LoadMonitor
from server.forecasting.models import MODELS
from server.forecasting.service import ForecastService


log = logging.getLogger(__name__)


def model_lookback(settings):
    if not settings.enabled or not settings.backfill_model_history or "copernicus" not in settings.allowed_sources:
        return {}
    lookback = {}
    for key, names in settings.models.items():
        for name in names:
            model = MODELS[name]
            for source in model.inputs(key):
                lookback[source] = max(lookback.get(source, 0), model.history_days - 1)
    return lookback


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
async def background_tasks(state, settings):
    config = settings.copernicus
    forecast = settings.forecasting
    reserve = settings.upload.reserve_mib
    pending = {key: Event() for key in config.variables} if config.auto_sync else {}

    def awaiting_source(key):
        return key in pending and pending[key].is_set()

    predictor = (ForecastService(forecast, reserve_mib=reserve, awaiting_source=awaiting_source)
                 if forecast.enabled else None)
    load = LoadMonitor(forecast)
    if predictor:
        load.sample(monotonic())
        log.info("job=forecast idle_seconds=%d methods=%s", forecast.idle_seconds,
                 [(key, method.name) for key, method, _ in predictor.methods])
    waiting = None
    syncing = Event()
    ensure_forecast_directories()
    stop = asyncio.Event()
    stopping = Event()

    async def scan(one=False):
        start = monotonic()
        try:
            await asyncio.to_thread(process_pending, one=one, reserve_mib=reserve)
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
        nonlocal last_scan, waiting
        now = monotonic()
        idle = not state.requests and now - state.last_request >= 5
        if idle or now - last_scan >= 10:
            await scan(one=True)
            last_scan = monotonic()
        if not predictor:
            return
        reason = None
        if not quiet():
            reason = "requests" if state.requests else "quiet_period"
        if reason and reason != waiting:
            log.info("job=forecast waiting=%s idle_seconds=%d", reason, forecast.idle_seconds)
        waiting = reason
        if not reason:
            await asyncio.to_thread(predictor.run_once, can_forecast)

    def quiet():
        return (not stopping.is_set() and not state.requests
                and monotonic() - state.last_request >= forecast.idle_seconds)

    def can_forecast():
        # Only called from the worker thread. Recheck activity after pacing.
        return quiet() and load.permit(syncing.is_set()) and quiet()

    async def trim():
        cache = service.BLOCKS
        cache.trim()
        sessions.trim(settings.assistant.session_ttl_seconds)
        log.debug("job=cache bytes=%d hits=%d loads=%d", cache.size, cache.hits, cache.misses)

    async def sync():
        start = monotonic()
        syncing.set()
        for event in pending.values():
            event.set()
        try:
            lookback = model_lookback(forecast)
            log.info("job=sync source_lookback_days=%s official_forecasts=%s",
                     {key: max(config.history_lookback_days, lookback.get(key, 0)) for key in pending},
                     config.sync_forecasts)
            failures = await asyncio.to_thread(
                synchronize, config, stopping=stopping.is_set, reserve_mib=reserve,
                model_lookback=lookback, source_done=lambda key: pending[key].clear())
        finally:
            for event in pending.values():
                event.clear()
            syncing.clear()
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
            if predictor:
                await asyncio.to_thread(predictor.close)
