"""Offline regression coverage for automatic, local-only forecasts."""

from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import h5py
import numpy as np
from pydantic import ValidationError
import xarray as xr

from server.config import ForecastSettings
from server.datasets import service as grids
from server.datasets.cache import BlockCache
from server.datasets.forecast_catalog import list_series, select_grid
from server.datasets.preprocess import preprocess
from server.datasets.timeseries import point_series
from server.forecasting.algorithms import ALGORITHMS
from server.forecasting.contract import History
from server.forecasting.evaluation import Score
from server.forecasting.service import ForecastService


KEY = "global-salinity"


def settings(method="recent_change", days=7):
    return ForecastSettings(enabled=True, idle_seconds=15, horizon_days=days, algorithms={KEY: [method]})


class ForecastTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.today = datetime.now(UTC).date()
        for name, value in dict(DATA=self.root, RAW=self.root / "raw", SOURCE=self.root / "source",
                                GLOBAL_LAT=np.arange(5.), GLOBAL_LON=np.arange(6.), BLOCK=2,
                                BLOCKS=BlockCache(0, 1024**2, 60)).items():
            self.enterContext(patch.object(grids, name, value))

    def source(self, offset, depth, value):
        stamp = np.datetime64(self.today + timedelta(days=offset), "s")
        coords = dict(time=[stamp], depth=[depth], latitude=grids.GLOBAL_LAT, longitude=grids.GLOBAL_LON)
        data = np.full((1, 1, 5, 6), value, dtype="float32")
        data[0, 0, 4, 0] = np.nan
        ds = xr.Dataset({"so": (tuple(coords), data, {"units": "1e-3"})}, coords=coords)
        file = self.root / "input.nc"
        ds.to_netcdf(file)
        preprocess(file, KEY)

    def test_publication_roundtrip_and_restart(self):
        self.source(-3, 0.5, 30)
        self.source(0, 0.5, 33)
        job = ForecastService(settings(days=2))
        self.assertIsNone(job.run_once(lambda: False))
        self.assertEqual(list_series(), [])
        day = job.run_once(lambda: True)
        self.assertEqual(day.parent.name, "recent_change")
        first = day.stat().st_mtime_ns
        with h5py.File(day) as nc:
            self.assertTrue(nc["so"].shuffle)
            self.assertEqual(nc["so"].compression, "gzip")
            self.assertEqual(nc["so"].compression_opts, 1)
            self.assertEqual(nc["so"].shape, (1, 1, 5, 6))
            self.assertTrue(np.isnan(nc["so"][0, 0, 4, 0]))
            self.assertEqual(nc["so"][0, 0, 0, 0], 33.5)
        with patch("server.forecasting.publish.read_band", side_effect=AssertionError("recomputed slope")):
            second = ForecastService(settings(days=2)).run_once(lambda: True)
        self.assertNotEqual(day, second)
        self.assertIsNone(job.run_once(lambda: True))
        self.assertEqual(day.stat().st_mtime_ns, first)
        batch, = list_series()
        self.assertEqual(batch["provider"], "algorithm")
        self.assertEqual(len(batch["times"]), 2)
        grid = select_grid(KEY, batch["times"][0], batch["forecast_id"])
        self.assertEqual(grid.depths, [0.5])
        series, = point_series(KEY, self.today, 1, 1, 0.5)["forecast"]["series"]
        self.assertEqual(series["values"], [33.5, 33.375] + [None] * 5)
        self.assertFalse(list(self.root.rglob("*.json")))

    def test_missing_layers_are_supplemented_without_overwriting(self):
        self.source(0, 1., 32)
        job = ForecastService(settings(days=1))
        target = job.run_once(lambda: True)
        with h5py.File(target) as nc:
            before = nc.attrs["available_at"]
            previous = json.loads(nc.attrs["layer_diagnostics"])
            self.assertEqual(previous["1.0"]["fraction"], 1.0)
        self.source(0, 200., 35)
        self.assertEqual(job.run_once(lambda: True), target)
        with h5py.File(target) as nc:
            self.assertEqual(before, nc.attrs["available_at"])
            diagnostics = json.loads(nc.attrs["layer_diagnostics"])
            self.assertEqual(previous["1.0"], diagnostics["1.0"])
            self.assertEqual(diagnostics["200.0"]["fallback"], 29)
            np.testing.assert_equal(nc["so"][0, :, 0, 1], [32., 35.])

    def test_next_source_replaces_overlapping_forecast_without_new_series(self):
        self.source(-1, 1., 32)
        job = ForecastService(settings("persistence", days=2))
        tomorrow = job.run_once(lambda: True)
        initial, = list_series()
        self.source(0, 1., 34)
        self.assertEqual(job.run_once(lambda: True), tomorrow)
        current, = list_series()
        self.assertEqual(current["forecast_id"], initial["forecast_id"])
        self.assertNotEqual(current["versions"], initial["versions"])
        with h5py.File(tomorrow) as nc:
            self.assertEqual(float(nc["so"][0, 0, 1, 1]), 34.)
        self.assertNotEqual(job.run_once(lambda: True), tomorrow)
        self.assertIsNone(job.run_once(lambda: True))

    def test_gap_does_not_create_past_or_extended_forecasts(self):
        self.source(-2, 1., 32)
        job = ForecastService(settings("persistence", days=3))
        self.assertIsNotNone(job.run_once(lambda: True))
        self.assertIsNone(job.run_once(lambda: True))
        batch, = list_series()
        self.assertNotIn("batch_date", batch)
        self.assertEqual(batch["times"], [f"{self.today + timedelta(days=1)}T00:00:00Z"])

    def test_interrupted_calculation_leaves_no_staging_file(self):
        self.source(0, 1., 33)
        job = ForecastService(settings())
        checks = iter([True, True, True, False])
        self.assertIsNone(job.run_once(lambda: next(checks)))
        self.assertTrue((self.root / "downloading").exists())
        self.assertEqual(list(self.root.rglob("*.part")), [])
        self.assertEqual(list_series(), [])
        self.assertIsNotNone(job.run_once(lambda: True))

    def test_activation_and_no_public_algorithm_routes(self):
        from server.main import app
        self.assertFalse(any("forecasting" in path or "algorithm" in path for path in app.openapi()["paths"]))
        for invalid in ("../bad", "ar1", "missing"):
            with self.assertRaises(ValidationError):
                settings(invalid)
        with self.assertRaises(ValidationError):
            settings(days=8)
        disabled = settings()
        disabled.enabled = False
        self.source(0, 0.5, 33)
        self.assertIsNone(ForecastService(disabled).run_once(lambda: True))

    def test_actual_days_and_missing_cell_are_preserved(self):
        values = np.broadcast_to(np.array([30., 31., 34.])[:, None, None], (3, 5, 6)).copy()
        values[:, 0, 0] = np.nan
        values[0, 1, 1] = np.nan
        h = History(values, np.array([-4, -3, 0]), grids.GLOBAL_LAT, grids.GLOBAL_LON, 1., "so", "1e-3")
        result = ALGORITHMS["damped_trend"].predict(h, 1)
        self.assertTrue(np.isnan(result[0, 0]))
        self.assertEqual(result[1, 1], 34)
        self.assertAlmostEqual(result[2, 2], 34.5)
        self.assertAlmostEqual(ALGORITHMS["recent_change"].predict(h, 1)[2, 2], 34.5)
        score = Score()
        score.add(np.array([1., 2., np.nan]), np.array([0., 0., 4.]), np.array([1., 3., 1.]))
        self.assertAlmostEqual(score.metrics()["rmse"], np.sqrt(13 / 4))

    def test_background_fit_does_not_evict_map_blocks(self):
        cache = BlockCache(0, 8, 60)
        cache.get("map", lambda: b"12345678")
        self.assertEqual(cache.get("fit", lambda: b"abc", spare_only=True), b"abc")
        self.assertEqual(cache.get("map", self.fail), b"12345678")

    def test_scheduler_waits_for_quiet_period_and_runs_off_loop(self):
        import asyncio
        import threading
        from types import SimpleNamespace
        from server import workers

        self.source(0, 1., 33)
        options = SimpleNamespace(upload=SimpleNamespace(reserve_mib=0),
                                  copernicus=SimpleNamespace(auto_sync=False),
                                  forecasting=settings(days=1))
        state = SimpleNamespace(requests=1, last_request=0.)
        callbacks = {}

        async def capture(stop, interval, fn, **kwargs):
            callbacks[fn.__name__] = fn

        async def exercise():
            with patch.object(workers, "periodic", capture):
                async with workers.background_tasks(state, options):
                    await asyncio.sleep(0)
                    poll = callbacks["process_next"]
                    with patch.object(workers, "monotonic", return_value=100.):
                        await poll()
                        self.assertFalse(list_series())
                        state.requests = 0
                        state.last_request = 90.
                        await poll()
                        self.assertFalse(list_series())
                        main_thread = threading.get_ident()
                        original = ForecastService.run_once

                        def checked(job, idle):
                            self.assertNotEqual(threading.get_ident(), main_thread)
                            return original(job, idle)

                        with patch.object(ForecastService, "run_once", checked):
                            state.last_request = 85.
                            await poll()
                    self.assertEqual(len(list_series()), 1)

        asyncio.run(exercise())

    def test_unchanged_source_reuses_cache_and_changed_source_recomputes(self):
        self.source(-2, 1., 30)
        self.source(0, 1., 32)
        job = ForecastService(settings(days=2))
        first = job.run_once(lambda: True)
        self.source(-1, 1., 28)
        second = job.run_once(lambda: True)
        with h5py.File(first) as older, h5py.File(second) as newer:
            self.assertEqual(older["so"][0, 0, 0, 0], 32.5)
            self.assertEqual(newer["so"][0, 0, 0, 0], 33.5)

    def test_bands_match_full_grid_and_preserve_mask(self):
        from server.forecasting.publish import _predict_layer
        from server.forecasting.repository import frame_on, read_band

        with (patch.object(grids, "GLOBAL_LAT", np.arange(39.)),
              patch.object(grids, "GLOBAL_LON", np.arange(32.)),
              patch.object(grids, "BLOCK", 11)):
            frames = []
            for i in range(3):
                when = self.today - timedelta(days=2-i)
                coords = dict(time=[np.datetime64(when, "s")], depth=[5.],
                              latitude=grids.GLOBAL_LAT, longitude=grids.GLOBAL_LON)
                data = np.random.default_rng(i).random((1, 1, 39, 32), dtype="float32")
                data[0, 0, 5:12, 8] = np.nan
                file = self.root / "grid.nc"
                xr.Dataset({"so": (tuple(coords), data, {"units": "1e-3"})}, coords=coords).to_netcdf(file)
                preprocess(file, KEY)
                frames.append(frame_on(KEY, when))
            for model in ALGORITHMS.values():
                full = model.predict(read_band(frames, 5., slice(None)), 3)
                for _ in range(2):
                    result = _predict_layer(frames, model, 5., 3, lambda: True)
                    np.testing.assert_allclose(result, full, atol=1e-6, equal_nan=True)

    def test_shared_salt_floor_and_fallback_mask(self):
        prior = np.full((5, 6), 0.1)
        prior[1, 2] = np.nan
        base = np.full((5, 6), 0.002)
        base[0, 0] = np.nan
        method = ALGORITHMS["recent_change"]
        history = History(np.stack([prior, base]), np.array([-1, 0]), grids.GLOBAL_LAT,
                          grids.GLOBAL_LON, 1, "so", "1e-3")
        self.assertEqual(method.fallback_count(history, slice(None)), 1)
        with self.assertLogs("server.forecasting.contract", level="INFO") as records:
            result = method.predict(history, 1)
        self.assertIn("negative_salt_clipped=28", records.output[0])
        self.assertTrue(np.isnan(result[0, 0]))
        self.assertEqual(result[1, 2], base[1, 2])
        self.assertEqual(result[1, -1], 0)
        self.assertLess(method.project(base, method.fit(history), 1, "thetao")[1, -1], 0)

    def test_restrict_uploads_and_reject_low_disk_without_publication(self):
        from server.forecasting.repository import frame_on

        self.source(0, 1., 32)
        self.assertIsNotNone(frame_on(KEY, self.today, allowed=["local"]))
        upload = self.root / ("a" * 32 + ".nc")
        with xr.open_dataset(self.root / "input.nc") as ds:
            ds.assign_coords(depth=[2.]).assign_attrs(source_origins="copernicus").to_netcdf(upload)
        preprocess(upload, KEY)
        self.assertIsNone(frame_on(KEY, self.today, allowed=["local", "copernicus"]))
        self.assertEqual(frame_on(KEY, self.today).grid.origins, ("local", "upload"))
        job = ForecastService(settings(days=1))
        with patch("server.datasets.preprocess.shutil.disk_usage") as disk:
            disk.return_value.free = 0
            self.assertIsNone(job.run_once(lambda: True))
        self.assertFalse(list_series())
        self.assertFalse(list(self.root.rglob("*.part")))
