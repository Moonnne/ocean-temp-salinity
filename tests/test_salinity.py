"""Regression checks against the approved global NetCDF fixture when present."""

import math
import unittest

import numpy as np
import xarray as xr

from server.datasets import service


class SamplingTests(unittest.TestCase):
    def test_scale_and_hysteresis(self):
        grid = service.Grid("test", [], [], "", np.linspace(-180, 180, 4321), np.array([90, -90]))
        for scale, previous, expected in [
            (0.5, None, 3), (0.25, None, 3), (0.05, None, 1),
            (1/6, None, 3), (0.15, 0.25, 3), (0.149999, 0.25, 1),
            (math.nextafter(11/60, 0), 0.05, 1), (11/60, 0.05, 3),
            (0.16, 0.25, 3), (0.14, 0.25, 1), (0.18, 0.05, 1), (0.19, 0.05, 3),
            (0.001, 0.6, 1), (2.0, 0.05, 3),
        ]:
            with self.subTest(scale=scale, previous=previous):
                self.assertEqual(grid.sampling_factor(scale, previous), expected)


@unittest.skipUnless(any(p.name.endswith("_2026_12_09.nc") for p in service.daily_files("global-salinity")),
                     "Global CMEMS sample is not available")
class GlobalSalinityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.grid = service.current_grid("global-salinity", "2026-12-09T00:00:00Z")

    def test_manifests_and_dateline(self):
        self.assertEqual(self.grid.metadata()["available_factors"], [1, 3])
        for factor, byte_count in [(1, 35268480), (3, 3922560)]:
            blocks = list(self.grid.blocks(factor, (-180, -90, 180, 90)))
            self.assertEqual(sum(b["width"] * b["height"] * 4 for b in blocks), byte_count)
            ids = lambda bbox: {(b["block_row"], b["block_col"]) for b in self.grid.blocks(factor, bbox)}
            self.assertEqual(ids((178, -2, -179, 2)), ids((178, -2, 180, 2)) | ids((-180, -2, -179, 2)))
            self.assertFalse(ids((-20, -89, 20, -85)))
            self.assertIn((0, 0), ids((179.98, 89.5, 180, 90)))

    def test_native_and_weighted_values_at_all_depths(self):
        grid = self.grid
        height, width = grid.shape
        with xr.open_dataset(grid.path, engine="netcdf4", cache=False) as ds:
            for z in range(len(grid.depths)):
                native = ds.so.isel(time=0, depth=z).values[::-1]
                if z == 0:
                    self.assertEqual(np.isfinite(native).sum(), 6135334)
                for f in service.FACTORS:
                    # Open ocean, coastal sample, highest latitude and partial southern edge.
                    checks = [(1139//f, 727//f), (870//f, 3650//f), (0, 0),
                              (math.ceil(height/f)-1, math.ceil(width/f)-1)]
                    for r, c in checks:
                        with self.subTest(depth=z, factor=f, row=r, col=c):
                            b = grid.block(f, r//service.BLOCK, c//service.BLOCK)
                            body = service.block_bytes(grid, 0, z, f, b["block_row"], b["block_col"])
                            result = np.frombuffer(body, dtype="<f4").reshape(b["height"], b["width"])
                            actual = result[r % service.BLOCK, c % service.BLOCK]
                            weighted_sum = area = 0.
                            for i in range(r*f, min((r+1)*f, height)):
                                for j in range(c*f, min((c+1)*f, width)):
                                    value = native[i, j]
                                    if np.isfinite(value):
                                        lat_band = math.sin(math.radians(grid.lat[i])) - math.sin(math.radians(grid.lat[i+1]))
                                        weight = lat_band * math.radians(grid.lon[j+1] - grid.lon[j])
                                        weighted_sum += float(value) * weight
                                        area += weight
                            if area:
                                self.assertAlmostEqual(float(actual), weighted_sum / area, delta=3e-6)
                            else:
                                self.assertTrue(np.isnan(actual))
