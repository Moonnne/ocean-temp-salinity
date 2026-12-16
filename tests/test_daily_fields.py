import asyncio
import tempfile
import unittest
import warnings
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import xarray as xr

from server.datasets import service
from server.datasets.field_types import FIELD_TYPES
from server.datasets.field_types.base import FieldType
from server.datasets.preprocess import preprocess, validate_upload, write_day


class DailyFieldTests(unittest.TestCase):
    def test_explicit_coordinate_byte_orders_round_trip(self):
        for order in ("<", ">"):
            with self.subTest(order=order):
                self.check_coordinate_round_trip(np.dtype("f4").newbyteorder(order))

    def check_coordinate_round_trip(self, dtype):
        coords = dict(time=[np.datetime64("2026-12-11")], depth=[0.49],
                      latitude=np.array([-80., 12.25], dtype=dtype),
                      longitude=np.array([-180., 40.5], dtype=dtype))
        field = xr.DataArray(np.arange(4, dtype=dtype).reshape(1, 1, 2, 2),
                             dims=tuple(coords), coords=coords, name="so")
        # The default xarray index normalizes an explicit native-endian marker.
        field = field.drop_vars("latitude").assign_coords(
            xr.Coordinates({"latitude": ("latitude", coords["latitude"])}, indexes={}))
        self.assertEqual(field.latitude.dtype.byteorder, dtype.byteorder)
        with tempfile.TemporaryDirectory() as tmp, warnings.catch_warnings():
            warnings.filterwarnings("error", message="endian-ness.*")
            path = Path(tmp) / "day.nc"
            write_day(path, field, None, appendable_depth=True)
            with xr.open_dataset(path) as ds:
                np.testing.assert_array_equal(ds.so.values, field.values)
                for key in coords:
                    np.testing.assert_array_equal(ds[key].values, field[key].values)

    def test_startup_publishes_raw_without_postgres_and_idle_skips_unchanged_inputs(self):
        from server.datasets import preprocess as pipeline
        from server.main import app, lifespan

        async def start_once():
            async with lifespan(app):
                pass

        coords = dict(time=[np.datetime64("2026-12-01")], depth=[1.],
                      latitude=[0., 1.], longitude=[0., 1.])
        ds = xr.Dataset({"so": (tuple(coords), np.ones((1, 1, 2, 2)))}, coords=coords)
        with (tempfile.TemporaryDirectory() as tmp,
              patch.object(service, "DATA", Path(tmp)),
              patch.object(service, "RAW", Path(tmp) / "raw"),
              patch.object(service, "SOURCE", Path(tmp) / "source"),
              patch.object(service, "GLOBAL_LAT", np.array([0., 1.])),
              patch.object(service, "GLOBAL_LON", np.array([0., 1.])),
              patch.dict(pipeline._seen_inputs, clear=True),
              patch("server.main.startup_settings", return_value=SimpleNamespace(
                  upload=SimpleNamespace(max_concurrent=2, reserve_mib=0),
                  cache=SimpleNamespace(min_mib=0, max_mib=1, idle_seconds=1),
                  forecasting=SimpleNamespace(enabled=False),
                  copernicus=SimpleNamespace(auto_sync=False))),
              patch("sqlalchemy.engine.Engine.connect", side_effect=AssertionError("Unexpected DB access")),
              patch.object(pipeline, "preprocess", wraps=pipeline.preprocess) as process_file):
            folder = service.RAW / "global-salinity"
            folder.mkdir(parents=True)
            incoming = folder / "example"
            ds.to_netcdf(incoming)
            asyncio.run(start_once())
            self.assertEqual(service.current_grid(folder.name).depths, [1.])
            self.assertFalse(incoming.exists())
            pipeline.process_pending(one=True)
            process_file.assert_called_once_with(incoming, folder.name, reserve_mib=0)
            ds.assign_coords(depth=[2.]).to_netcdf(folder / "supplement.nc")
            pipeline.process_pending(one=True)
            self.assertEqual(service.current_grid(folder.name).depths, [1., 2.])
            conflict = folder / "different-data"
            (ds + 1).to_netcdf(conflict)
            pipeline.process_pending(one=True)
            self.assertTrue(conflict.is_file())
            invalid = folder / "broken.nc"
            invalid.write_bytes(b"not a NetCDF")
            pipeline.process_pending(one=True)
            self.assertTrue(invalid.exists())

    def test_declared_category_is_verified_and_only_its_variable_is_published(self):
        extra = FieldType("test-oxygen", "o2")
        coords = dict(time=[np.datetime64("2026-12-01")], depth=[1.],
                      latitude=[0., 1.], longitude=[0., 1.])
        values = np.ones((1, 1, 2, 2), dtype="float32")
        ds = xr.Dataset({"o2": (tuple(coords), values), "thetao": (tuple(coords), values * 3)},
                        coords=coords)
        with (tempfile.TemporaryDirectory() as tmp, patch.dict(FIELD_TYPES, {extra.dataset_id: extra}),
              patch.object(service, "SOURCE", Path(tmp) / "source"),
              patch.object(service, "GLOBAL_LAT", np.array([0., 1.])),
              patch.object(service, "GLOBAL_LON", np.array([0., 1.]))):
            incoming = Path(tmp) / "salinity.nc"
            ds.to_netcdf(incoming)
            for check in (validate_upload, preprocess):
                with self.assertRaisesRegex(ValueError, "Missing variable so"):
                    check(incoming, "global-salinity")
            validate_upload(incoming, extra.dataset_id)
            published, = preprocess(incoming, extra.dataset_id)
            with xr.open_dataset(published) as daily:
                self.assertEqual(list(daily.data_vars), ["o2"])
            grid = service.current_grid(extra.dataset_id)
            self.assertEqual(grid.variable, "o2")
            np.testing.assert_array_equal(np.frombuffer(service.block_bytes(grid, 0, 0, 1, 0, 0), "<f4"),
                                          np.ones(4))

    def test_split_and_select_day_specific_depths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "global-temperature"
            source = root / "download_123.nc"
            coords = dict(time=np.array(["2026-12-01", "2026-12-02"], dtype="datetime64[D]"),
                          depth=[1.0, 2.0], latitude=[1.0, 0.0], longitude=[0.0, 1.0])
            values = np.arange(16, dtype="float32").reshape(2, 2, 2, 2)
            ds = xr.Dataset({"thetao": (tuple(coords), values)}, coords=coords)
            ds.to_netcdf(source)
            third = ds.isel(time=[0], depth=[0]).assign_coords(time=[np.datetime64("2026-12-03")])
            single = root / "another.nc"
            third.to_netcdf(single)
            with self.assertRaisesRegex(ValueError, "global"):
                validate_upload(source, folder.name)
            with (patch.object(service, "SOURCE", root),
                  patch.object(service, "GLOBAL_LAT", np.array([0, 1])),
                  patch.object(service, "GLOBAL_LON", np.array([0, 1]))):
                days = preprocess(source, folder.name)
                self.assertEqual([p.name for p in days], [
                    "cmems_mod_glo_phy-thetao_anfc_0.083deg_P1D-m_2026_12_01.nc",
                    "cmems_mod_glo_phy-thetao_anfc_0.083deg_P1D-m_2026_12_02.nc",
                ])
                salt = root / "unrelated_upload_name.nc"
                third.rename({"thetao": "so"}).to_netcdf(salt)
                self.assertEqual(preprocess(salt, "global-salinity"), [
                    root / "global-salinity" / "cmems_mod_glo_phy-so_anfc_0.083deg_P1D-m_2026_12_03.nc"
                ])
                version = service.source_version(days[0])
                self.assertEqual(days, preprocess(source, folder.name))
                self.assertEqual(version, service.source_version(days[0]))
                third_day, = preprocess(single, folder.name)
                latest = service.current_grid(folder.name)
                self.assertEqual(latest.depths, [1.0])
                self.assertEqual(len(latest.available_times), 3)
                earlier = service.current_grid(folder.name, latest.available_times[1])
                self.assertEqual(earlier.depths, [1.0, 2.0])
                self.assertNotEqual(earlier.version, latest.version)
                raw = service.block_bytes(earlier, 0, 1, 1, 0, 0)
                np.testing.assert_array_equal(np.frombuffer(raw, "<f4"), [12, 13, 14, 15])
                self.assertEqual(len(service.block_bytes(latest, 0, 0, 3, 0, 0)), 4)
                supplement = third.assign_coords(depth=[4.0])
                supplement.to_netcdf(single)
                self.assertEqual(preprocess(single, folder.name), [third_day])
                self.assertEqual(service.current_grid(folder.name).depths, [1.0, 4.0])
                (supplement + 1).to_netcdf(single)
                with self.assertRaisesRegex(ValueError, "Conflicting"):
                    preprocess(single, folder.name)

    def test_missing_or_ambiguous_coordinates_are_not_published(self):
        coords = dict(time=[np.datetime64("2020-01-01")], depth=[0.49, 2.],
                      latitude=[0., 1.], longitude=[0., 1.])
        ds = xr.Dataset({"thetao": (tuple(coords), np.ones((1, 2, 2, 2)))}, coords=coords)
        with (patch.object(service, "GLOBAL_LAT", np.array([0., 1.])),
              patch.object(service, "GLOBAL_LON", np.array([0., 1.]))):
            for invalid in (ds.drop_vars("depth"), ds.assign_coords(depth=[-1., 2.]),
                            ds.assign_coords(depth=[0.49, 0.49001]),
                            ds.assign_coords(depth=("depth", [1., 2.], {"positive": "up"})),
                            ds.assign(thetao=ds.thetao.assign_attrs(units="K"))):
                with self.assertRaises(ValueError):
                    service.validate_field(invalid, "thetao")

    def test_layer_tolerance_boundary_and_future_source(self):
        from datetime import date
        from server.datasets.timeseries import point_series

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        key = "global-salinity"
        coords = dict(time=[np.datetime64("2020-01-01")], depth=[0.494025],
                      latitude=[0., 1.], longitude=np.array([125., 125.+1/12], dtype="f4"))
        ds = xr.Dataset({"so": (tuple(coords), np.arange(4.).reshape(1, 1, 2, 2), {"units": "1e-3"})},
                        coords=coords)
        with (patch.object(service, "DATA", root), patch.object(service, "SOURCE", root / "source"),
              patch.object(service, "GLOBAL_LAT", np.array([0., 1.])),
              patch.object(service, "GLOBAL_LON", np.array([125., 125.+1/12]))):
            for kind in ("f4", "f8"):
                path = root / f"{kind}.nc"
                ds.assign_coords(depth=np.array([0.494025], dtype=kind)).to_netcdf(path)
                preprocess(path, key)
            grid = service.current_grid(key)
            self.assertEqual(len(grid.depths), 1)
            x = 125.0416692
            col = np.searchsorted(grid.lon, x, side="right") - 1
            self.assertEqual(col, 1)
            point = point_series(key, date(2020, 1, 1), x, 0, 0.494025)
            self.assertEqual(point["baseline"]["value"], 1.)
            future = root / "future.nc"
            ds.assign_coords(time=[np.datetime64("2100-01-01")]).to_netcdf(future)
            for action in (preprocess, validate_upload):
                with self.assertRaisesRegex(ValueError, "Future"):
                    action(future, key)
