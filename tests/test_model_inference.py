"""Offline checks with packaged ONNX weights and isolated daily NC files."""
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
from server.datasets import service
from server.datasets.forecast_catalog import list_batches, select_grid
from server.datasets.preprocess import preprocess, publish_days
from server.datasets.timeseries import point_series
from server.forecasting.models import MODELS, discover
from server.forecasting.models.inference import DEPTHS, load_model
from server.forecasting.service import ForecastService


MODEL_ID = next(iter(MODELS))
MODEL = MODELS[MODEL_ID]
KEY = "global-salinity"
OTHER = "global-temperature"


class ModelTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.today = datetime.now(UTC).date()
        self.source = root / "sample.nc"
        for name, value in dict(DATA=root, SOURCE=root / "source", RAW=root / "raw",
                                GLOBAL_LAT=np.linspace(-80, 90, 141),
                                GLOBAL_LON=np.linspace(-180, 180, 173, endpoint=False)).items():
            self.enterContext(patch.object(service, name, value))
        self.options = dict(enabled=True, idle_seconds=5, horizon_days=7, algorithms={})

    def add(self, day, depths, *, empty=False, hour=0, keys=(KEY, OTHER)):
        coords = dict(time=[np.datetime64(self.today + timedelta(days=day), "s") + np.timedelta64(hour, "h")],
                      depth=list(depths), latitude=service.GLOBAL_LAT, longitude=service.GLOBAL_LON)
        arr = np.full((1, len(depths), 141, 173), 34 + day * .02, dtype=np.float32)
        arr[:, :, 0, 0] = np.nan
        if empty:
            arr[:, 0] = np.nan
        for key in keys:
            var, units = ("so", "1e-3") if key == KEY else ("thetao", "degrees_C")
            values = arr if key == KEY else arr - 15
            xr.Dataset({var: (tuple(coords), values, {"units": units})}, coords=coords).to_netcdf(self.source)
            preprocess(self.source, key)

    def test_discovery_uses_release_id_and_rejects_mismatched_or_incomplete_bundles(self):
        folder = self.source.parent / "releases" / "ocean-demo"
        folder.mkdir(parents=True)
        doc = {"method": folder.name, "models": {KEY: {}, OTHER: {}}}
        manifest = folder / "manifest.json"
        manifest.write_text(json.dumps(doc), encoding="utf-8")
        with self.assertLogs("server.forecasting.models", level="WARNING"):
            self.assertFalse(discover(folder.parent))
        for key in doc["models"]:
            (folder / f"{key}.onnx").touch()
        releases = discover(folder.parent)
        self.assertEqual(releases[folder.name].name, folder.name)
        with patch.dict(MODELS, releases):
            cfg = ForecastSettings(**self.options, models={KEY: [folder.name]})
            self.assertIs(ForecastService(cfg).methods[0][1], releases[folder.name])
        doc["method"] = "another-model"
        manifest.write_text(json.dumps(doc), encoding="utf-8")
        with self.assertLogs("server.forecasting.models", level="WARNING"):
            self.assertFalse(discover(folder.parent))

    def test_models_are_registered_separately(self):
        for names in (["persistence"], ["unknown-model"], [MODEL_ID, MODEL_ID], ["../bad"]):
            with self.assertRaises(ValidationError):
                ForecastSettings(**self.options, models={KEY: names})
        for key in (KEY, "global-temperature"):
            runner, stats = load_model(MODEL.release, key)
            self.assertEqual(set(stats), {KEY, OTHER})
            y, = runner.run(None, {"features": np.zeros((1, 34, 128, 128), np.float32)})
            self.assertEqual(y.shape, (1, 7, 128, 128))
            self.assertTrue(np.isfinite(y).all())

    def test_missing_history_is_logged_once_and_recovery_is_automatic(self):
        for day in (-6, -5, -2, -1, 0):
            self.add(day, DEPTHS[:1])
        job = ForecastService(ForecastSettings(**self.options, models={KEY: [MODEL_ID]}))
        with self.assertLogs("server.forecasting.service", level="INFO") as logs:
            for _ in range(2):
                self.assertIsNone(job.run_once(lambda: True))
        self.assertEqual(len(logs.output), 1)
        self.assertIn("days=5/7", logs.output[0])
        for day in (-4, -3):
            self.assertIn(str(self.today + timedelta(days=day)), logs.output[0])
            self.add(day, DEPTHS[:1])
        self.assertIsNotNone(job.run_once(lambda: True))

    def test_model_can_publish_while_official_forecasts_are_still_downloading(self):
        import asyncio
        from threading import Event
        from types import SimpleNamespace
        from server import workers

        for day in range(-6, 1):
            self.add(day, DEPTHS[:1])
        settings = SimpleNamespace(
            upload=SimpleNamespace(reserve_mib=0),
            forecasting=ForecastSettings(**self.options, models={KEY: [MODEL_ID]}),
            copernicus=SimpleNamespace(auto_sync=True, variables={KEY: "test"}, sync_forecasts=True,
                                       check_interval_minutes=60, history_lookback_days=0))
        ready, finish = Event(), Event()
        tasks = {}

        async def capture(stop, interval, action, **kwargs):
            tasks[action.__name__] = action

        def sync(config, **kwargs):
            self.assertEqual(kwargs["model_lookback"], {KEY: 6, OTHER: 6})
            kwargs["source_done"](KEY)
            ready.set()
            self.assertTrue(finish.wait(15))
            return 0

        async def exercise():
            state = SimpleNamespace(requests=0, last_request=0.)
            async with workers.background_tasks(state, settings):
                await asyncio.sleep(0)
                download = asyncio.create_task(tasks["sync"]())
                try:
                    self.assertTrue(await asyncio.to_thread(ready.wait, 5))
                    await tasks["process_next"]()
                    self.assertFalse(download.done())
                    self.assertEqual(len(list_batches()[0]["times"]), 7)
                finally:
                    finish.set()
                    await download

        with (patch.object(workers, "periodic", capture), patch.object(workers, "synchronize", sync),
              patch("server.forecasting.load.host_sample", return_value=(0, 100, 1024))):
            asyncio.run(exercise())

    def test_model_roundtrip_and_supplement(self):
        job = ForecastService(ForecastSettings(**self.options, models={KEY: [MODEL_ID]}))
        for day in range(-5, 1):
            self.add(day, [*DEPTHS[:2], 5.])
        self.assertIsNone(job.run_once(lambda: True))
        self.add(-6, [DEPTHS[0], 5.])
        self.assertIsNone(job.run_once(lambda: False))
        last = job.run_once(lambda: True)
        self.assertIsNotNone(last)
        batch, = list_batches()
        self.assertEqual((batch["provider"], batch["method"]), ("model", MODEL_ID))
        self.assertEqual(len(batch["times"]), 7)
        grid = select_grid(KEY, batch["times"][0], batch["forecast_id"])
        self.assertEqual(grid.depths, [DEPTHS[0]])
        with h5py.File(last) as nc:
            first = nc["so"][0, 0]
            self.assertTrue(nc["so"].shuffle)
            self.assertEqual(nc["so"].compression, "gzip")
            self.assertEqual(np.isnan(first).sum(), 1)
            self.assertTrue(np.isnan(first[0, 0]))
        series, = point_series(KEY, self.today, 0, 0, DEPTHS[0])["forecast"]["series"]
        self.assertEqual(series["provider"], "model")
        self.assertTrue(np.isfinite(series["values"]).all())
        self.assertGreater(np.ptp(series["values"]), 0)
        self.assertIsNone(job.run_once(lambda: True))
        self.add(-6, [DEPTHS[1]])
        self.assertEqual(job.run_once(lambda: True), last)
        with h5py.File(last) as nc:
            np.testing.assert_equal(nc["so"][0, 0], first)
            np.testing.assert_allclose(nc["depth"][:], DEPTHS[:2])

    def test_partial_horizon_mask_and_nonnegative_salt(self):
        from server.forecasting.repository import frame_on

        for day in range(-6, 1):
            self.add(day, [DEPTHS[0]])
        model = MODEL
        frames = model.history(frame_on(KEY, self.today))
        self.assertIsNone(model.predict(frames, DEPTHS[0], [2], lambda: False))
        with patch("server.forecasting.models.inference.load_model") as load:
            delta = np.zeros((1, 7, 128, 128), np.float32)
            delta[:, 1] = -100
            delta[:, 6] = 1
            load.return_value = (load, {KEY: [(0, 2)], OTHER: [(0, 1)]})
            load.run.return_value = [delta]
            a, b = model.predict(frames, DEPTHS[0], [2, 7], lambda: True)
            features = load.run.call_args_list[0].args[1]["features"][0]
            self.assertEqual(features.shape, (34, 128, 128))
            self.assertAlmostEqual(float(features[6, 1, 1]), 17.)
            self.assertAlmostEqual(float(features[26, 1, 1]), 19.)
            self.assertTrue((features[27:, 1, 1] == 1).all())
            self.assertTrue((features[20:, 0, 0] == 0).all())
            self.assertTrue(np.isnan(a[0, 0]))
            np.testing.assert_allclose(a.flat[1:], 0)
            np.testing.assert_allclose(b.flat[1:], 36)

    def test_empty_surface_is_independent_and_repaired_without_republishing_depth(self):
        for day in range(-6, 1):
            self.add(day, DEPTHS[:2], empty=day == 0)
        for provider, name in (("models", MODEL_ID), ("algorithms", "recent_change")):
            options = dict(self.options, horizon_days=1)
            options[provider] = {KEY: [name]}
            job = ForecastService(ForecastSettings(**options))
            path = job.run_once(lambda: True)
            self.assertIsNotNone(path)
            with h5py.File(path) as nc:
                np.testing.assert_equal(nc["depth"][:], [DEPTHS[1]])
                original = nc["so"][0, 0]
                stamp = json.loads(nc.attrs["layer_available_at"])[0][0]
            self.assertIsNone(job.run_once(lambda: True))
            self.add(0, [DEPTHS[0]])
            self.assertEqual(job.run_once(lambda: True), path)
            with h5py.File(path) as nc:
                np.testing.assert_equal(nc["so"][0, 1], original)
                self.assertEqual(json.loads(nc.attrs["layer_available_at"])[0][1], stamp)
                self.assertTrue(np.isfinite(nc["so"][0, 0]).any())
            # Reproduce a historical, already timestamped empty plane.
            with h5py.File(path, "r+") as nc:
                nc["so"][0, 0] = np.nan
            self.assertEqual(job.run_once(lambda: True), path)
            with h5py.File(path) as nc:
                self.assertTrue(np.isfinite(nc["so"][0, 0]).any())
            if provider == "models":
                daily = service.SOURCE / KEY / service.daily_name("so", self.today)
                with h5py.File(daily, "r+") as nc:
                    nc["so"][0, 0] = np.nan

    def test_empty_history_and_missing_daily_stamp(self):
        from server.forecasting.repository import frame_on

        for day in range(-6, 1):
            self.add(day, DEPTHS[:2], empty=day == -3)
        job = ForecastService(ForecastSettings(**self.options, models={KEY: [MODEL_ID]}))
        with h5py.File(job.run_once(lambda: True)) as nc:
            np.testing.assert_equal(nc["depth"][:], [DEPTHS[1]])
        for hour in (6, 12):
            self.add(-7, DEPTHS[:1], hour=hour)
        self.assertIsNone(frame_on(KEY, self.today - timedelta(days=7)))

    def test_pause_resumes_without_duplicate_patches_and_groups_depths(self):
        for day in range(-6, 1):
            self.add(day, DEPTHS[:2])
        job = ForecastService(ForecastSettings(**self.options, models={KEY: [MODEL_ID]}))
        self.addCleanup(job.close)
        with patch("server.forecasting.models.inference.load_model") as load:
            load.return_value = load, {KEY: [(0, 1)] * 3, OTHER: [(0, 1)] * 3}
            load.run.return_value = [np.zeros((1, 7, 128, 128), np.float32)]
            self.assertIsNone(job.run_once(lambda: load.run.call_count < 1))
            self.assertEqual(load.run.call_count, 1)
            spool = job._active.spool
            self.assertFalse(list_batches())
            with patch("server.forecasting.publish.publish_days", wraps=publish_days) as writer:
                path = job.run_once(lambda: True)
            self.assertEqual(writer.call_count, 7)
            self.assertEqual(load.run.call_count, 8)
            self.assertTrue(spool.closed)
            with h5py.File(path) as nc:
                np.testing.assert_equal(nc["depth"][:], DEPTHS[:2])

    def test_interrupted_model_discards_changed_inputs(self):
        for day in range(-6, 1):
            self.add(day, DEPTHS[:1])
        job = ForecastService(ForecastSettings(**self.options, models={KEY: [MODEL_ID]}))
        self.addCleanup(job.close)
        with patch("server.forecasting.models.inference.load_model") as load:
            load.return_value = load, {KEY: [(0, 1)] * 3, OTHER: [(0, 1)] * 3}
            load.run.return_value = [np.zeros((1, 7, 128, 128), np.float32)]
            self.assertIsNone(job.run_once(lambda: load.run.call_count < 1))
            spool = job._active.spool
            self.add(-3, DEPTHS[1:2], keys=(OTHER,))
            self.assertIsNotNone(job.run_once(lambda: True))
            self.assertTrue(spool.closed)
            self.assertEqual(load.run.call_count, 5)

    def test_companion_day_and_depth_are_required(self):
        for day in range(-6, 1):
            self.add(day, DEPTHS[:2], keys=(KEY,))
            if day != -2:
                self.add(day, DEPTHS[:2], keys=(OTHER,))
        job = ForecastService(ForecastSettings(**self.options, models={KEY: [MODEL_ID]}))
        with self.assertLogs("server.forecasting.service", level="INFO") as logs:
            self.assertIsNone(job.run_once(lambda: True))
        self.assertIn("global-temperature days=6/7", logs.output[0])
        self.add(-2, DEPTHS[:1], keys=(OTHER,))
        with h5py.File(job.run_once(lambda: True)) as nc:
            np.testing.assert_allclose(nc["depth"][:], DEPTHS[:1])
            inputs = next(iter(json.loads(nc.attrs["layer_diagnostics"]).values()))["inputs"]
            self.assertEqual(len(inputs), 14)
            self.assertEqual({f["dataset_id"] for f in inputs}, {KEY, OTHER})

    def test_model_digest_checked_before_loading(self):
        load_model.cache_clear()
        with patch.object(Path, "read_bytes", return_value=b"damaged"):
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                load_model(MODEL.release, KEY)
