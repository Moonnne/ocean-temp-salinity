import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import numpy as np
import xarray as xr
import yaml
from pydantic import ValidationError

from server.api.datasets import timeseries
from server.config import CONFIG_TEMPLATE, CopernicusSettings
from server.datasets import service
from server.datasets.forecast_storage import ensure_forecast_directories
from server.datasets.sync import expire_forecasts, synchronize


class SyncTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name, value in dict(DATA=root, RAW=root/"raw", SOURCE=root/"source",
                                GLOBAL_LAT=np.array([0., 1.]), GLOBAL_LON=np.array([0., 1.])).items():
            self.enterContext(patch.object(service, name, value))
        self.today = datetime.now(UTC).date()
        self.key = "global-salinity"
        defaults = yaml.safe_load(CONFIG_TEMPLATE.read_bytes())["copernicus"]
        self.config = CopernicusSettings.model_validate({
            **defaults, "username": "example", "password": "example",
            "variables": {self.key: "example-remote"}})
        self.offset = 0
        self.offline = False
        self.open = self.enterContext(patch("copernicusmarine.open_dataset", side_effect=self.remote))

    def remote(self, **kwargs):
        if self.offline:
            raise ConnectionError
        self.assertEqual(kwargs["variables"], ["so"])
        days = [self.today+timedelta(days=d) for d in [-2, 0, 1, 7]]
        coords = dict(time=np.array(days, dtype="datetime64[ns]"), depth=[0.49, 2., 195., 1222.],
                      latitude=[1., 0.], longitude=[0., 1.])
        data = np.arange(64, dtype="float32").reshape(4, 4, 2, 2)+self.offset
        return xr.Dataset({"so": (tuple(coords), data, {"units": "1e-3"})}, coords=coords)

    def test_sync_refresh_expiry_and_sparse_series(self):
        self.config.history_lookback_days = 7
        self.config.sync_forecasts = True
        synchronize(self.config)
        grid = service.current_grid(self.key)
        self.assertEqual(grid.depths, [0.49, 195., 1222.])
        result = timeseries(self.key, self.today, 0., 1., 195.).model_dump(mode="json")["data"]
        self.assertEqual(result["baseline"]["value"], 24.)
        self.assertEqual(result["history"]["values"], [None]*5+[8., None])
        self.assertEqual(result["forecast"]["series"][0]["values"], [40.]+[None]*5+[56.])
        root = service.DATA / "forecasts"
        batch = root / "copernicusmarine" / self.key / "operational" / self.today.isoformat()
        path = sorted(batch.glob("*.nc"))[0]
        first = path.stat().st_mtime_ns
        synchronize(self.config)
        self.assertEqual(path.stat().st_mtime_ns, first)
        os.utime(path, (100000, 100000))
        self.offset = 100
        expired = batch / f"cmems_forecast_{self.today:%Y_%m_%d}.nc"
        expired.touch()
        unrelated = batch / "manual.nc"
        unrelated.touch()
        synchronize(self.config)
        self.assertFalse(expired.exists())
        self.assertTrue(unrelated.exists())
        updated = timeseries(self.key, self.today, 0., 1., 195.).data
        self.assertEqual(updated["baseline"]["value"], 24.)
        self.assertEqual(updated["forecast"]["series"][0]["values"][0], 140.)
        ensure_forecast_directories()
        with xr.open_dataset(path) as sample:
            for category in ("algorithm", "model"):
                self.assertTrue((root / category / "global-temperature").is_dir())
                other = root / category / self.key / "test" / self.today.isoformat()
                other.mkdir(parents=True)
                sample.assign_attrs(run_time=self.today.isoformat()+"T00:00:00+00:00").to_netcdf(other/path.name)
                (other / expired.name).touch()
        expire_forecasts(self.today)
        self.assertTrue((other / expired.name).exists())
        both = timeseries(self.key, self.today, 0., 1., 195.).data["forecast"]["series"]
        self.assertEqual([s["provider"] for s in both], ["copernicus", "algorithm", "model"])
        self.assertIsNotNone(both[1]["run_time"])
        self.assertEqual(both[2]["values"], [140.] + [None]*6)
        self.offline = True
        self.assertEqual(synchronize(self.config), 1)
        self.assertEqual(timeseries(self.key, self.today, 0., 1., 195.).data["forecast"]["series"], both)

    def test_preexisting_official_snapshot_is_read_without_duplicate_series(self):
        self.config.sync_forecasts = True
        synchronize(self.config)
        root = service.DATA / "forecasts"
        batch = self.today.isoformat()
        current = root / "copernicusmarine" / self.key / "operational" / batch
        previous = root / "copernicus/operational" / batch / self.key
        previous.mkdir(parents=True)
        for path in current.glob("*.nc"):
            path.rename(previous / path.name)
        def series():
            return timeseries(self.key, self.today, 0., 1., 195.).data["forecast"]["series"]
        original = series()
        self.assertEqual([(s["provider"], s["values"][0]) for s in original], [("copernicus", 40.)])
        self.offset = 100
        synchronize(self.config)
        self.assertEqual([(s["provider"], s["values"][0]) for s in series()], [("copernicus", 140.)])

    def test_backfill_and_missing_layer(self):
        day = self.today - timedelta(days=2)
        self.config.sync_forecasts = True
        self.config.depths_m = [0]
        synchronize(self.config, requested=day)
        self.assertFalse(list((service.DATA / "forecasts").rglob("*.nc")))
        self.assertEqual(timeseries(self.key, day, 0., 0., 195.).data["baseline"]["value"], None)
        self.config.depths_m = [0, 200]
        synchronize(self.config, requested=day)
        self.assertEqual(service.current_grid(self.key).depths, [0.49, 195.])

    def test_today_only_and_as_of_snapshot(self):
        synchronize(self.config)
        args = self.open.call_args.kwargs
        self.assertEqual(args["start_datetime"], self.today.isoformat())
        self.assertEqual(args["end_datetime"], f"{self.today}T23:59:59")
        self.assertFalse(list((service.DATA / "forecasts").rglob("*.nc")))
        result = timeseries(self.key, self.today, 0., 1., 195.).data
        self.assertEqual(result["cell"]["factor"], 1)
        self.assertEqual(result["history"]["values"], [None] * 7)
        self.assertEqual(result["baseline"]["value"], 24.)
        self.assertEqual(len(result["forecast"]["dates"]), 7)
        self.assertEqual(result["forecast"]["series"], [])

        self.config.sync_forecasts = True
        synchronize(self.config)
        self.assertEqual(self.open.call_args.kwargs["end_datetime"],
                         f"{self.today + timedelta(days=7)}T23:59:59")
        yesterday = self.today - timedelta(days=1)
        self.assertEqual(timeseries(self.key, yesterday, 0., 1., 195.).data["forecast"]["series"], [])

    def test_points_and_inclusive_ranges(self):
        settings = self.config.model_dump()
        settings["depths_m"] = [0, {"min_m": 2, "max_m": 195}, 200, 1200]
        synchronize(CopernicusSettings.model_validate(settings))
        self.assertEqual(service.current_grid(self.key).depths, [0.49, 2., 195., 1222.])
        settings["depths_m"] = [{"min_m": 3, "max_m": 194}]
        with patch("server.datasets.sync.sync_day") as download:
            synchronize(CopernicusSettings.model_validate(settings))
            download.assert_not_called()
        for selection in ([], [-1], [{"min_m": 2}], [{"min_m": 5, "max_m": 2}],
                          [{"min_m": 0, "max_m": float("inf")}]):
            with self.subTest(selection=selection), self.assertRaises(ValidationError):
                CopernicusSettings.model_validate({**settings, "depths_m": selection})

    def test_partial_remote_read_recovers_on_next_pass(self):
        original_load = xr.DataArray.load

        def load(array, **kwargs):
            if array.name == "so" and array.depth.values.tolist() == [195.]:
                raise OSError("unavailable remote chunk")
            return original_load(array, **kwargs)

        with patch.object(xr.DataArray, "load", load):
            synchronize(self.config, requested=self.today)
        self.assertEqual(service.current_grid(self.key).depths, [0.49, 1222.])
        synchronize(self.config, requested=self.today)
        self.assertEqual(service.current_grid(self.key).depths, [0.49, 195., 1222.])
