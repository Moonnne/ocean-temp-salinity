"""Offline checks with packaged ONNX weights and isolated daily NC files."""
from datetime import UTC, datetime, timedelta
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
from server.datasets.preprocess import preprocess
from server.datasets.timeseries import point_series
from server.forecasting.models.zlb import DEPTHS, load_model
from server.forecasting.service import ForecastService


KEY = "global-salinity"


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

    def add(self, day, depths):
        coords = dict(time=[np.datetime64(self.today + timedelta(days=day), "s")],
                      depth=list(depths), latitude=service.GLOBAL_LAT, longitude=service.GLOBAL_LON)
        arr = np.full((1, len(depths), 141, 173), 34 + day * .02, dtype=np.float32)
        arr[:, :, 0, 0] = np.nan
        xr.Dataset({"so": (tuple(coords), arr, {"units": "1e-3"})}, coords=coords).to_netcdf(self.source)
        preprocess(self.source, KEY)

    def test_models_are_registered_separately(self):
        for names in (["persistence"], ["zlb-v1", "zlb-v1"], ["../bad"]):
            with self.assertRaises(ValidationError):
                ForecastSettings(**self.options, models={KEY: names})
        for key in (KEY, "global-temperature"):
            runner, stats = load_model(key)
            self.assertEqual(len(stats), 3)
            y, = runner.run(None, {"features": np.zeros((1, 20, 128, 128), np.float32)})
            self.assertEqual(y.shape, (1, 7, 128, 128))
            self.assertTrue(np.isfinite(y).all())

    def test_model_roundtrip_and_supplement(self):
        job = ForecastService(ForecastSettings(**self.options, models={KEY: ["zlb-v1"]}))
        for day in range(-5, 1):
            self.add(day, [*DEPTHS[:2], 5.])
        self.assertIsNone(job.run_once(lambda: True))
        self.add(-6, [DEPTHS[0], 5.])
        self.assertIsNone(job.run_once(lambda: False))
        last = job.run_once(lambda: True)
        self.assertIsNotNone(last)
        batch, = list_batches()
        self.assertEqual((batch["provider"], batch["method"]), ("model", "zlb-v1"))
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
        from server.forecasting.models.zlb import ZlbV1
        from server.forecasting.repository import frame_on, history_for

        for day in range(-6, 1):
            self.add(day, [DEPTHS[0]])
        frames = history_for(frame_on(KEY, self.today), 7)
        model = ZlbV1()
        self.assertIsNone(model.predict(frames, DEPTHS[0], [2], lambda: False))
        with patch("server.forecasting.models.zlb.load_model") as load:
            delta = np.zeros((1, 7, 128, 128), np.float32)
            delta[:, 1] = -100
            delta[:, 6] = 1
            load.return_value = (load, [(0, 2)])
            load.run.return_value = [delta]
            a, b = model.predict(frames, DEPTHS[0], [2, 7], lambda: True)
            self.assertTrue(np.isnan(a[0, 0]))
            np.testing.assert_allclose(a.flat[1:], 0)
            np.testing.assert_allclose(b.flat[1:], 36)
