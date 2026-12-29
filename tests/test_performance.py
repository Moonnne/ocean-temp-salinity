"""Cache limits, concurrent reads, publication and HTTP representation contracts."""

import gzip
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch

import numpy as np
from fastapi import HTTPException
from pydantic import ValidationError
from starlette.requests import Request
import xarray as xr

from server.api.datasets import Selection, accepts_gzip, field_block, manifest
from server.config import CacheSettings
from server.datasets import service
from server.datasets.cache import BlockCache
from server.datasets.preprocess import write_day
from server.datasets.sync import present_layers


class CacheTests(unittest.TestCase):
    def test_bounds_and_disable(self):
        for low, high, idle in [(-1, 1, 1), (5, 4, 1), (0, -1, 1), (0, 1, 0), (True, 1, 1)]:
            with self.assertRaises(ValidationError):
                CacheSettings(min_mib=low, max_mib=high, idle_seconds=idle)
        cache = BlockCache(0, 0, 10)
        cache.get("key", lambda: b"data")
        self.assertEqual(cache.size, 0)

    def test_lru_idle_and_expiry(self):
        cache = BlockCache(2, 4, 10)
        with patch("server.datasets.cache.monotonic", return_value=0) as clock:
            cache.get("a", lambda: b"aa")
            cache.get("b", lambda: b"bb")
            self.assertEqual(cache.get("a", self.fail), b"aa")
            cache.get("c", lambda: b"cc")
            self.assertEqual(cache.get("a", self.fail), b"aa")
            self.assertEqual(cache.get("b", lambda: b"BB"), b"BB")
            cache.get("oversize", lambda: b"12345")
            self.assertEqual(cache.size, 4)
            clock.return_value = 11
            cache.trim()
            self.assertEqual(cache.size, 2)
            self.assertEqual(cache.get("b", self.fail), b"BB")
            clock.return_value = 62
            cache.trim()
            self.assertEqual(cache.size, 0)

    def test_shared_load_failure_and_retry(self):
        cache = BlockCache(0, 100, 60)
        started, resume = Event(), Event()

        def read():
            started.set()
            self.assertTrue(resume.wait(3))
            return b"value"

        loader = Mock(side_effect=read)
        with ThreadPoolExecutor(4) as pool:
            futures = [pool.submit(cache.get, 1, loader) for _ in range(4)]
            self.assertTrue(started.wait(3))
            self.assertEqual(cache.get(2, lambda: b"independent"), b"independent")
            resume.set()
            self.assertEqual([f.result() for f in futures], [b"value"] * 4)
            loader.assert_called_once()
        with self.assertRaises(OSError):
            cache.get(3, Mock(side_effect=OSError))
        self.assertEqual(cache.get(3, lambda: b"ok"), b"ok")


class PublishedDataTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.key = "global-salinity"
        folder = root / self.key
        folder.mkdir()
        self.path = folder / "sample_2026_12_01.nc"
        lat, lon = np.arange(257.), np.arange(3.)
        for name, value in dict(SOURCE=root, GLOBAL_LAT=lat, GLOBAL_LON=lon,
                                BLOCKS=BlockCache(0, 100000, 60)).items():
            self.enterContext(patch.object(service, name, value))
        coords = dict(time=[np.datetime64("2026-12-01")], depth=[1., 2.], latitude=lat, longitude=lon)
        values = np.full((1, 2, len(lat), len(lon)), np.nan, dtype="float32")
        values[0, 0, -1, 1] = 34.
        self.field = xr.DataArray(values, dims=tuple(coords), coords=coords, name="so")
        write_day(self.path, self.field, None)
        self.grid = service.current_grid(self.key)

    def test_index_version_and_io_isolation(self):
        self.assertTrue(self.grid.direct)
        with patch.object(service, "daily_files", side_effect=AssertionError("redundant scan")):
            self.assertEqual(service.current_grid(self.key).version, self.grid.version)
        with ThreadPoolExecutor() as pool, service.IO_LOCK:
            data = pool.submit(service.block_bytes, self.grid, 0, 0, 1, 0, 0).result(timeout=3)
        self.assertEqual(np.frombuffer(data, "<f4")[1], 34.)
        with patch.object(service, "read_cells", side_effect=AssertionError("cache miss")):
            self.assertEqual(service.block_bytes(self.grid, 0, 0, 1, 0, 0), data)
        old = self.path.stat().st_mtime_ns
        write_day(self.path, self.field + 1, None)
        os.utime(self.path, ns=(old, old + 10**9))
        with self.assertRaises(service.SourceChanged):
            service.block_bytes(self.grid, 0, 0, 1, 0, 0)
        grid = service.current_grid(self.key)
        self.assertNotEqual(grid.version, self.grid.version)
        self.assertEqual(np.frombuffer(service.block_bytes(grid, 0, 0, 1, 0, 0), "<f4")[1], 35.)

    def test_atomic_replacement_invalidates_equal_size_and_timestamp(self):
        replacement = self.path.with_suffix(".part")
        before = self.path.stat()
        replacement.write_bytes(self.path.read_bytes())
        os.utime(replacement, ns=(before.st_atime_ns, before.st_mtime_ns))
        replacement.replace(self.path)
        self.assertNotEqual(service.source_version(self.path), self.grid.version)
        with self.assertRaises(service.SourceChanged):
            service.block_bytes(self.grid, 0, 0, 1, 0, 0)

    def test_point_samples_use_shared_cache_and_respect_disable(self):
        from server.datasets.timeseries import _sample

        args = self.grid, self.grid.times[0], 1., 1, 256
        with patch.object(service, "read_cells", wraps=service.read_cells) as read:
            self.assertEqual(_sample(*args), 34)
            self.assertEqual(_sample(*args), 34)
            self.assertEqual(read.call_count, 1)
            with patch.object(service, "BLOCKS", BlockCache(0, 0, 60)):
                _sample(*args)
                _sample(*args)
            self.assertEqual(read.call_count, 3)

    def test_empty_first_strip_and_missing_layer(self):
        stamp = self.field.time.values[0]
        self.assertEqual(present_layers(self.path, self.grid.version, "so", stamp, (1., 2.)), (1.,))

    def test_http_gzip_and_budget(self):
        self.assertFalse(accepts_gzip("gzip;q=0, *;q=1"))
        self.assertFalse(accepts_gzip("deflate"))
        self.assertTrue(accepts_gzip("br, GZip;q=0.8"))
        field = Selection(self.grid, 0, 0)
        request = Request(dict(type="http", headers=[(b"accept-encoding", b"gzip")]))
        response = field_block(request, field, 0, 0, 1)
        self.assertEqual(response.headers["content-encoding"], "gzip")
        self.assertEqual(response.headers["vary"], "Accept-Encoding")
        self.assertEqual(service.BLOCKS.size, len(response.body))
        with patch.object(service, "read_cells", side_effect=AssertionError("gzip cache miss")):
            self.assertEqual(field_block(request, field, 0, 0, 1).body, response.body)
        self.assertEqual(gzip.decompress(response.body), service.block_bytes(self.grid, 0, 0, 1, 0, 0))
        with self.assertRaises(HTTPException):
            field_block(request, field, 0, 0, 9)
        with patch.object(request, "url_for") as url:
            url.return_value.path = "/api/v1/field/block"
            normal = manifest(request, field, .01)
            preview = manifest(request, field, .01, max_native_blocks=1)
            self.assertEqual(normal.data["factor"], 1)
            self.assertEqual(preview.data["factor"], 3)
            self.assertEqual(preview.data["scale_factor"], 1)
