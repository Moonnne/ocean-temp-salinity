import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import numpy as np
import xarray as xr
import yaml
from netCDF4 import Dataset
from pydantic import ValidationError

from fastapi import HTTPException

from server.api.datasets import datasets, forecasts, published_grid, selection, timeseries
from server.config import CONFIG_TEMPLATE, CopernicusSettings
from server.datasets import service
from server.datasets.forecast_storage import ensure_forecast_directories
from server.datasets.preprocess import process_pending, publish_days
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
            **defaults, "history_lookback_days": 0, "username": "example", "password": "example",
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
        batch = root / "copernicusmarine" / self.key / "operational"
        path = sorted(batch.glob("*.nc"))[0]
        first = path.stat().st_mtime_ns
        synchronize(self.config)
        self.assertEqual(path.stat().st_mtime_ns, first)
        os.utime(path, (100000, 100000))
        self.offset = 100
        expired = batch / service.daily_name("so", self.today)
        expired.touch()
        unrelated = batch / "manual.nc"
        unrelated.touch()
        synchronize(self.config)
        self.assertTrue(expired.exists())  # An unpublished file outside the batch is untouched.
        self.assertTrue(unrelated.exists())
        updated = timeseries(self.key, self.today, 0., 1., 195.).data
        self.assertEqual(updated["baseline"]["value"], 24.)
        self.assertEqual(updated["forecast"]["series"][0]["values"][0], 140.)
        ensure_forecast_directories()
        with xr.open_dataset(path) as sample:
            for category in ("algorithm", "model"):
                self.assertTrue((root / category / "global-temperature").is_dir())
                other = root / category / self.key / "test"
                other.mkdir(parents=True)
                sample.assign_attrs(run_time=self.today.isoformat()+"T00:00:00+00:00").to_netcdf(other/"result.nc")
                (other / expired.name).touch()
        process_pending()
        expire_forecasts(self.today)
        self.assertTrue((other / expired.name).exists())
        both = timeseries(self.key, self.today, 0., 1., 195.).data["forecast"]["series"]
        self.assertEqual([s["provider"] for s in both], ["copernicus", "algorithm", "model"])
        self.assertNotIn("run_time", both[1])
        self.assertEqual(both[2]["values"], [140.] + [None]*6)
        self.offline = True
        self.assertEqual(synchronize(self.config), 1)
        self.assertEqual(timeseries(self.key, self.today, 0., 1., 195.).data["forecast"]["series"], both)

    def snapshot(self, category, batch, valid, *, late=False, run=None):
        folder = service.DATA / "forecasts" / category / self.key / "test"
        path = service.DATA / "incoming.nc"
        with self.remote(variables=["so"]) as ds:
            stamp = valid if late else batch
            attrs = dict(available_at=f"{stamp}T00:00:00+00:00")
            if run is not None:
                attrs["run_time"] = run
            ds.isel(time=[2]).assign_coords(time=[np.datetime64(valid, "ns")]).assign_attrs(attrs).to_netcdf(path)
        return publish_days(path, self.key, folder, issue_day=batch)[0]

    def test_forecast_only_map_and_version_isolation(self):
        day = self.today + timedelta(days=1)
        for category in ("algorithm", "model"):
            self.snapshot(category, self.today, day)
        self.assertEqual(datasets().data, [])
        entries = forecasts(self.key, method="test").data
        self.assertEqual(len(entries), 2)
        stamp = f"{day}T00:00:00Z"
        grids = []
        for item in entries:
            self.assertEqual(forecasts(provider=item["provider"]).data, [item])
            grid = published_grid(self.key, stamp, item["forecast_id"])
            self.assertEqual(grid.metadata()["times"], [stamp])
            self.assertEqual(grid.metadata()["version"], item["versions"][stamp])
            self.assertEqual(grid.metadata()["data_type"], "forecast")
            grid_selection = selection(grid, grid.public_version, stamp, 2)
            self.assertEqual(grid_selection.depth_index, 2)
            block = service.block_bytes(grid, 0, 2, 1, 0, 0)
            self.assertEqual(np.frombuffer(block, dtype="<f4").tolist(), [40., 41., 42., 43.])
            comparison = timeseries(self.key, self.today, 0, 1, 195, item["forecast_id"]).data["comparison"]
            self.assertIsNone(comparison["mae"])
            self.assertEqual(comparison["rows"][0]["prediction"], 40.)
            grids.append(grid)
        with self.assertRaises(HTTPException) as error:
            selection(grids[0], grids[1].public_version, stamp, 2)
        self.assertEqual(error.exception.status_code, 409)
        current = grids[0]
        identifier = current.forecast["forecast_id"]
        os.utime(current.path, (100000, 100000))
        with self.assertRaises(HTTPException) as stale:
            selection(published_grid(self.key, stamp, identifier), current.public_version, stamp, 2)
        self.assertEqual(stale.exception.status_code, 409)
        fresh = published_grid(self.key, stamp, identifier)
        self.assertNotEqual(fresh.public_version, current.public_version)
        for key, identifier in ((self.key, "../bad"), ("global-temperature", entries[0]["forecast_id"])):
            with self.assertRaises(HTTPException) as error:
                published_grid(key, stamp, identifier)
            self.assertEqual(error.exception.status_code, 404)

    def test_different_issue_times_share_one_series(self):
        yesterday = self.today - timedelta(days=1)
        for lead in (1, 2):
            self.snapshot("model", self.today, self.today + timedelta(days=lead),
                          run=f"{yesterday}T0{lead}:00:00Z")
        first, = forecasts(self.key, "model").data
        line, = timeseries(self.key, self.today, 0, 1, 195).data["forecast"]["series"]
        self.assertEqual(line["forecast_id"], first["forecast_id"])
        self.assertEqual(line["values"], [40., 40.] + [None] * 5)
        self.assertNotIn("batch_date", first)
        self.assertEqual(len(first["times"]), 2)
        for stamp in first["times"]:
            self.assertEqual(published_grid(self.key, stamp, first["forecast_id"]).selected_time, stamp)
        comparison = timeseries(self.key, self.today, 0, 1, 200, first["forecast_id"]).data["comparison"]
        self.assertIsNone(comparison["rows"][0]["prediction"])
        self.assertEqual(comparison["count"], 0)
        self.assertIsNone(comparison["rmse"])

    def test_rollover_keeps_today_and_replaces_future(self):
        yesterday = self.today - timedelta(days=1)
        tomorrow = self.today + timedelta(days=1)
        def issue(day, valid):
            return self.snapshot("algorithm", day, valid, run=f"{day}T00:00:00Z")
        preserved = issue(yesterday, self.today)
        stamp = preserved.stat().st_mtime_ns
        target = issue(yesterday, tomorrow)
        initial, = forecasts(self.key).data
        self.offset = 100
        self.assertEqual(issue(self.today, tomorrow), target)
        current, = forecasts(self.key).data
        self.assertEqual(current["forecast_id"], initial["forecast_id"])
        self.assertNotEqual(current["versions"], initial["versions"])
        self.assertEqual(len(current["times"]), 2)
        self.assertEqual(preserved.stat().st_mtime_ns, stamp)
        self.assertEqual(timeseries(self.key, self.today, 0, 1, 195).data["forecast"]["series"][0]["values"][0], 140.)
        with self.assertRaises(ValueError):
            issue(yesterday, tomorrow)

    def test_retention_by_valid_day_and_historical_comparison(self):
        week = timedelta(days=7)
        boundary = self.today - week
        past = self.today - timedelta(days=2)
        for category in ("algorithm", "model", "copernicusmarine"):
            old = self.snapshot(category, boundary - week, boundary - timedelta(days=1))
            retained = self.snapshot(category, boundary - week, boundary)
            self.assertEqual(forecasts(self.key).data[0]["times"],
                             [f"{boundary}T00:00:00Z"])
            expire_forecasts(self.today)
            self.assertFalse(old.exists())
            self.assertTrue(retained.exists())
        self.config.history_lookback_days = 7
        synchronize(self.config)
        for late in (True, False):
            batch = past - timedelta(days=1 + int(late))
            self.snapshot("model", batch, past, late=late, run=f"{batch}T00:00:00Z")
            item, = forecasts(self.key, "model", "test").data
            result = timeseries(self.key, self.today, 0, 1, 195, item["forecast_id"]).data
            comparison = result["comparison"]
            row = next(r for r in comparison["rows"] if r["time"].startswith(str(past)))
            self.assertEqual(row["reference"], 8.)
            self.assertEqual(comparison["count"], 0 if late else 1)
            self.assertEqual(comparison["mae"], None if late else 32.)
            self.assertEqual(comparison["rmse"], None if late else 32.)
            self.assertEqual(row["on_time"], not late)
            archive = result["forecast_history"]
            self.assertEqual(archive["dates"], [boundary + timedelta(days=i) for i in range(8)])
            self.assertEqual({r["provider"] for r in archive["series"]}, {"model", "algorithm", "copernicus"})
            model = next(r for r in archive["series"] if r["provider"] == "model")
            self.assertEqual(model["values"][5], None if late else 40.)
            self.assertIsNone(model["values"][-1])
        self.assertNotIn("comparison", timeseries(self.key, self.today, 0, 1, 195).data)

    def test_all_producers_publish_compressed_daily_fields(self):
        self.config.sync_forecasts = True
        synchronize(self.config)
        root = service.DATA / "forecasts"
        tomorrow = self.today + timedelta(days=1)
        name = service.daily_name("so", tomorrow)
        paths = [service.SOURCE / self.key / service.daily_name("so", self.today),
                 root / "copernicusmarine" / self.key / "operational" / name]
        with self.remote(variables=["so"]) as remote:
            incoming = remote.isel(time=[2, 3], depth=[0, 2])
            incoming["so"].values[1, 1, 0, 0] = np.nan
            for category in ("model", "algorithm"):
                folder = root / category / self.key / "test"
                folder.mkdir(parents=True)
                incoming.to_netcdf(folder / "two-days.nc")
                process_pending()
                self.assertFalse((folder / "two-days.nc").exists())
                for index, offset in enumerate((1, 7)):
                    daily = folder / service.daily_name("so", self.today + timedelta(days=offset))
                    with xr.open_dataset(daily) as ds:
                        expected = incoming.isel(time=[index]).sortby("latitude")
                        xr.testing.assert_equal(ds.so, expected.so)
                        self.assertIn("available_at", ds.attrs)
                    paths.append(daily)
            out = root / "model" / self.key / "test"
            invalid = out / "wrong-day.nc"
            remote.isel(time=[0, 2]).to_netcdf(invalid)
            process_pending()
            self.assertTrue(invalid.exists())
        for path in paths:
            with Dataset(path) as nc:
                filters = nc["so"].filters()
                self.assertTrue(filters["zlib"] and filters["shuffle"])
                self.assertEqual(filters["complevel"], 1)
                self.assertEqual(nc["so"].chunking(), [1, 1, 2, 2])

    def test_official_refreshes_on_utc_day_change_before_interval(self):
        self.config.sync_forecasts = True
        self.config.forecast_refresh_hours = 24
        synchronize(self.config)
        current, = forecasts(self.key).data
        tomorrow = self.today + timedelta(days=1)
        path = service.DATA / "forecasts/copernicusmarine" / self.key / "operational" / service.daily_name("so", tomorrow)
        before = datetime.combine(self.today, datetime.min.time(), UTC).timestamp() - 1
        os.utime(path, (before, before))
        self.offset = 100
        synchronize(self.config)
        self.assertEqual(forecasts(self.key).data[0]["forecast_id"], current["forecast_id"])
        self.assertEqual(timeseries(self.key, self.today, 0., 1., 195.).data["forecast"]["series"][0]["values"][0], 140.)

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

    def test_generated_temperature_in_place_and_layer_supplement(self):
        key = "global-temperature"
        folder = service.DATA / "forecasts/algorithm" / key / "test"
        folder.mkdir(parents=True)
        first = self.today + timedelta(days=1)
        target = folder / service.daily_name("thetao", first)
        with self.remote(variables=["so"]) as ds:
            field = ds.so.isel(time=[2, 3]).rename("thetao").assign_attrs(units="degrees_C")
            field.isel(depth=[0]).to_netcdf(target)
            process_pending()
            with Dataset(target) as nc:
                self.assertEqual(len(nc["time"]), 1)
                self.assertEqual(nc["thetao"].units, "degrees_C")
                self.assertTrue(nc["thetao"].filters()["zlib"])
                self.assertTrue(nc["thetao"].filters()["shuffle"])
            incoming = folder / "supplement.nc"
            field.isel(time=[0], depth=[2]).to_netcdf(incoming)
            process_pending()
            self.assertFalse(incoming.exists())
            version = target.stat().st_mtime_ns
            with xr.open_dataset(target) as daily:
                xr.testing.assert_equal(daily.thetao, field.isel(time=[0], depth=[0, 2]).sortby("latitude"))
            field.isel(time=[0], depth=[2]).to_netcdf(incoming)
            process_pending()
            self.assertEqual(target.stat().st_mtime_ns, version)
            self.assertFalse(incoming.exists())
            (field.isel(time=[0], depth=[2]) + 100).assign_attrs(units="degrees_C").to_netcdf(incoming)
            process_pending()
            self.assertTrue(incoming.is_file())
            self.assertEqual(target.stat().st_mtime_ns, version)
        self.assertEqual(timeseries(key, self.today, 0., 1., 195.).data["forecast"]["series"][0]["values"][0], 40.)

    def test_today_only_and_rolling_series(self):
        synchronize(self.config)
        args = self.open.call_args.kwargs
        self.assertEqual((args["service"], args["chunk_size_limit"]), ("geoseries", 1))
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
        identifier = forecasts(self.key).data[0]["forecast_id"]
        past = timeseries(self.key, yesterday, 0., 1., 195., identifier).data
        self.assertEqual(past["source_after"]["values"], [24.] + [None] * 6)
        line, = past["forecast"]["series"]
        self.assertEqual(line["values"], [None, 40.] + [None] * 5)
        self.assertEqual(len(past["comparison"]["rows"]), 1)

    def test_model_history_precedes_official_forecasts_and_manual_dates_stay_exact(self):
        self.config.sync_forecasts = True
        events = []
        window = {self.key: 6}

        def downloaded(remote, key, remote_id, day, *args, **kwargs):
            events.append((day - self.today).days)
            return "complete"

        with patch("server.datasets.sync.sync_day", side_effect=downloaded):
            synchronize(self.config, model_lookback=window, source_done=events.append)
            self.assertEqual(events, [0, -1, -2, -3, -4, -5, -6, self.key, *range(1, 8)])
            events.clear()
            synchronize(self.config, self.today - timedelta(days=2), model_lookback=window)
            self.assertEqual(events, [-2])
            self.assertEqual(self.config.history_lookback_days, 0)

    def test_complete_source_window_skips_remote_until_selection_changes(self):
        synchronize(self.config)
        synchronize(self.config)
        self.assertEqual(self.open.call_count, 1)
        self.config.depths_m = [0, 2]
        synchronize(self.config)
        self.assertEqual(self.open.call_count, 2)
        self.assertIn(2., service.current_grid(self.key).depths)
        synchronize(self.config, requested=self.today)
        self.assertEqual(self.open.call_count, 3)

    def test_native_read_concurrency_and_depth_selection(self):
        from server.datasets.sync import load_native
        self.config.download_workers = 4
        with patch("server.datasets.sync.load_native", wraps=load_native) as read:
            self.assertEqual(synchronize(self.config), 0)
        self.assertEqual([call.args[1] for call in read.call_args_list], [4, 4, 4])
        self.assertEqual([call.args[0].shape for call in read.call_args_list], [(1, 1, 2, 2)] * 3)
        for invalid in (True, 0, 11):
            with self.assertRaises(ValidationError):
                CopernicusSettings.model_validate({**self.config.model_dump(), "download_workers": invalid})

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
            self.assertGreater(synchronize(self.config, requested=self.today), 0)
        self.assertEqual(service.current_grid(self.key).depths, [0.49, 1222.])
        synchronize(self.config, requested=self.today)
        self.assertEqual(service.current_grid(self.key).depths, [0.49, 195., 1222.])

    def test_late_supplement_preserves_published_layer(self):
        synchronize(self.config)
        batch = self.today - timedelta(days=1)
        folder = service.DATA / "forecasts/model" / self.key / "late"
        with self.remote(variables=["so"]) as remote:
            for z, available in enumerate((batch, self.today)):
                path = service.DATA / f"layer-{z}.nc"
                remote.isel(time=[1], depth=[z]).assign_attrs(
                    available_at=f"{available}T00:00:00Z").to_netcdf(path)
                publish_days(path, self.key, folder, issue_day=batch)
                entry, = forecasts(self.key).data
                past = timeseries(self.key, batch, 0, 1, 0.49, entry["forecast_id"]).data
                self.assertEqual(past["comparison"]["count"], 0)
                daily = past["comparison"]["daily"]
                self.assertEqual(daily[batch.isoformat()]["count"], 0)
                self.assertEqual(daily[self.today.isoformat()]["count"], 1)
                self.assertEqual(daily[self.today.isoformat()]["rmse"], 0)
                self.assertEqual(past["forecast"]["series"][0]["values"][0], 16)
                first = timeseries(self.key, self.today, 0, 1, 0.49, entry["forecast_id"]).data
                self.assertEqual(first["comparison"]["count"], 1)
                self.assertEqual(first["comparison"]["mae"], 0)
                self.assertEqual(first["comparison"]["rmse"], 0)
                self.assertEqual(first["comparison"]["rows"][0]["available_at"], f"{batch}T00:00:00+00:00")
                grid = published_grid(self.key, entry["times"][0], entry["forecast_id"])
                self.assertEqual(grid.metadata()["layer_available_at"],
                                 [f"{day}T00:00:00+00:00" for day in (batch, self.today)[:z+1]])
                self.assertEqual(first["forecast_history"]["series"][0]["values"][-1], 16)
        late = timeseries(self.key, batch, 0, 1, 2, entry["forecast_id"]).data
        self.assertEqual(late["forecast"]["series"], [])
        self.assertFalse(late["comparison"]["rows"][0]["on_time"])
        self.assertEqual(late["comparison"]["count"], 0)

    def test_smaller_refresh_keeps_previous_depths(self):
        self.config.sync_forecasts = True
        synchronize(self.config)
        item, = forecasts(self.key).data
        stamp = item["times"][0]
        grid = published_grid(self.key, stamp, item["forecast_id"])
        os.utime(grid.path, (100000, 100000))
        self.config.depths_m = [0]
        self.offset = 100
        synchronize(self.config)
        refreshed = published_grid(self.key, stamp, item["forecast_id"])
        self.assertEqual(refreshed.depths, grid.depths)
        self.assertNotEqual(grid.version, refreshed.version)
        for index, expected in enumerate((132, 40, 44)):
            value = service.read_cells(refreshed.path, "so", True, 0, index, 1, 0)
            self.assertEqual(value, expected)

    def test_catalog_reuses_unchanged_headers_and_rechecks_changed_files(self):
        from server.datasets import forecast_catalog as fc

        day = self.today + timedelta(days=1)
        first = self.snapshot("model", self.today, day)
        self.snapshot("algorithm", self.today, day)
        with patch.object(fc, "forecast_info", wraps=fc.forecast_info) as read:
            entries = fc.list_series()
            self.assertEqual(read.call_count, 2)
            self.assertEqual(entries, fc.list_series())
            fc.catalog.read(force=True)
            self.assertEqual(read.call_count, 2)
            os.utime(first, (100000, 100000))
            fc.catalog.read(force=True)
            self.assertEqual(read.call_count, 3)
            self.assertNotEqual(entries, fc.list_series())

    def test_missing_day_and_empty_plane_have_distinct_retry_behaviour(self):
        def blank(**kwargs):
            result = self.remote(**kwargs)
            result.so.values[:, 2] = np.nan
            return result

        self.open.side_effect = blank
        self.assertGreater(synchronize(self.config), 0)
        self.assertEqual(service.current_grid(self.key).depths, [0.49, 1222.])
        self.assertGreater(synchronize(self.config), 0)
        self.assertEqual(self.open.call_count, 1)
        self.open.side_effect = self.remote
        self.assertEqual(synchronize(self.config, requested=self.today), 0)
        self.assertEqual(self.open.call_count, 2)
        self.assertGreater(synchronize(self.config, requested=self.today - timedelta(days=1)), 0)

    def test_all_empty_day_is_deferred_without_creating_a_daily_file(self):
        def blank(**kwargs):
            result = self.remote(**kwargs)
            result.so.values[:] = np.nan
            return result

        self.open.side_effect = blank
        self.assertGreater(synchronize(self.config), 0)
        self.assertGreater(synchronize(self.config), 0)
        self.assertEqual(self.open.call_count, 1)
        self.assertFalse(service.daily_files(self.key))
        self.open.side_effect = self.remote
        self.assertEqual(synchronize(self.config, requested=self.today), 0)
        self.assertEqual(service.current_grid(self.key).origins, ("copernicus",))
