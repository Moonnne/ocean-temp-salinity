"""In-process HTTP contracts, without a socket, local credentials or a live database."""

import asyncio
import importlib
import json
import re
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np
import xarray as xr
import yaml

from server import config
from server.datasets import service
from server.datasets.preprocess import process_pending
from server.datasets.register import scan_sources
from server.datasets.repository import replace_index


class ContractTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = root
        for name, value in dict(DATA=root, RAW=root/"raw", SOURCE=root/"source",
                                GLOBAL_LAT=np.arange(2.), GLOBAL_LON=np.arange(2.)).items():
            self.enterContext(patch.object(service, name, value))
        self.enterContext(patch.object(config, "CONFIG_FILE", root / "config.yaml"))
        settings = config.Settings.model_validate(yaml.safe_load(config.CONFIG_TEMPLATE.read_bytes()))
        settings.upload.reserve_mib = 0
        main = importlib.import_module("server.main")
        self.app = main.app
        self.enterContext(patch.object(main, "startup_settings", return_value=settings))
        await self.enterAsyncContext(main.lifespan(self.app))
        self.state = self.app.state

    async def call(self, url, *, headers=(), data=None, raw=False):
        path, _, query = url.partition("?")
        scope = dict(type="http", http_version="1.1", method="GET" if data is None else "POST",
                     path=path, query_string=query.encode(), scheme="http", server=("localhost", 80),
                     headers=list(headers))
        chunks = iter([(data[:13], True), (data[13:], False)]) if data is not None else iter(())
        messages = []

        async def receive():
            chunk = next(chunks, None)
            if chunk is None:
                await asyncio.Event().wait()
            return dict(type="http.request", body=chunk[0], more_body=chunk[1])

        async def send(message):
            messages.append(message)

        await self.app(scope, receive, send)
        body = b"".join(m.get("body", b"") for m in messages)
        result = body if raw else json.loads(body) if body else None
        return messages[0]["status"], dict(messages[0]["headers"]), result

    def test_dashboard_without_node_uses_portable_build(self):
        from server import dashboard

        with patch.object(dashboard, "DIST", self.root), patch.object(dashboard.shutil, "which", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "prebuilt"):
                dashboard.build_dashboard()
            (self.root / "index.html").write_text("portable", encoding="utf-8")
            (self.root / "assets").mkdir()
            with patch.object(dashboard.subprocess, "run") as run:
                dashboard.build_dashboard()
                run.assert_not_called()

    async def test_dashboard_states_and_static_assets(self):
        from server import dashboard

        dist = self.root / "dist"
        self.enterContext(patch.object(dashboard, "DIST", dist))
        self.enterContext(patch.object(dashboard, "files", dashboard.StaticFiles(directory=dist, check_dir=False)))
        self.assertEqual((await self.call("/dashboard", raw=True))[0], 503)
        (dist / "assets").mkdir(parents=True)
        (dist / "index.html").write_bytes(b"<html>map</html>")
        (dist / "assets/map-123.js").write_bytes(b"export {}")
        activity = self.state.last_request
        with patch.object(self.state, "dashboard", "building", create=True):
            code, headers, page = await self.call("/dashboard", raw=True)
            self.assertEqual(code, 503)
            self.assertIn(b"refresh", page)
            self.assertIn(b"retry-after", headers)
            self.assertEqual((await self.call("/api/v1/openapi.json"))[0], 200)
            self.state.dashboard = "failed"
            self.assertEqual((await self.call("/dashboard/", raw=True))[0], 503)
            self.state.dashboard = "ready"
            for path in ("/dashboard", "/dashboard/", "/dashboard/index.html"):
                code, headers, page = await self.call(path, raw=True)
                self.assertEqual((code, page), (200, b"<html>map</html>"))
                self.assertEqual(headers[b"cache-control"], b"no-cache")
            url = "/dashboard/assets/map-123.js"
            code, headers, body = await self.call(url, raw=True)
            self.assertEqual((code, body), (200, b"export {}"))
            self.assertIn(b"immutable", headers[b"cache-control"])
            code, _, _ = await self.call(url, headers=[(b"if-none-match", headers[b"etag"])], raw=True)
            self.assertEqual(code, 304)
            for path in ("/dashboard/osm/missing.bin.gz", "/dashboard/unknown", "/dashboard/package.json"):
                self.assertEqual((await self.call(path, raw=True))[0], 404)
        self.assertEqual(self.state.last_request, activity)
        self.assertEqual((await self.call("/api/gui"))[0], 404)
        status, headers, _ = await self.call("/")
        self.assertEqual((status, headers[b"location"]), (307, b"/dashboard"))

    async def test_routes_and_openapi_errors(self):
        for path in ("/docs", "/redoc", "/docs/oauth2-redirect"):
            status, _, result = await self.call(path)
            self.assertEqual(status, 404)
            self.assertEqual(result["code"], 1000)
        _, _, spec = await self.call("/api/v1/openapi.json")
        routes = spec["paths"]
        doc = (Path(__file__).resolve().parents[1] / "API.md").read_text(encoding="utf-8")
        listed = re.findall(r"^\| (GET|POST) \| `(/api/v1/[^`]+)`", doc, re.MULTILINE)
        self.assertCountEqual(listed, [(method.upper(), url) for url, ops in routes.items() for method in ops])
        for path in ("/field", "/field/block", "/field/timeseries", "/datasets/{dataset_id}/metadata"):
            responses = routes["/api/v1" + path]["get"]["responses"]
            self.assertTrue({"404", "409", "422", "500", "503"} <= responses.keys())
        responses = routes["/api/v1/datasets/uploads"]["post"]["responses"]
        self.assertTrue({"202", "400", "408", "413", "415", "429", "503"} <= responses.keys())
        self.assertFalse(config.CONFIG_FILE.exists())

    async def test_health_uses_startup_settings_without_reading_config_again(self):
        with patch("server.api.health.check_connection") as probe:
            status, _, result = await self.call("/api/v1/health")
            self.assertEqual((status, result["data"]), (200, {"status": "ok"}))
            probe.assert_called_once_with(self.state.settings)
            self.assertFalse(config.CONFIG_FILE.exists())

    async def test_empty_source_directory_still_exposes_allowed_types(self):
        _, _, published = await self.call("/api/v1/datasets")
        _, _, allowed = await self.call("/api/v1/datasets/types")
        self.assertEqual(published["data"], [])
        self.assertEqual({item["variable"] for item in allowed["data"]}, {"thetao", "so"})

    async def test_directory_polling_does_not_reset_the_forecast_timer(self):
        self.state.last_request = 123.
        for url in ("/api/v1/forecasts", "/api/v1/datasets", "/api/v1/datasets/types",
                    "/api/v1/datasets/global-temperature/metadata?include_grid=false",
                    "/api/v1/datasets/uploads/00000000-0000-0000-0000-000000000000"):
            await self.call(url)
            self.assertEqual(self.state.last_request, 123.)
        await self.call("/api/v1/datasets/global-temperature/metadata")
        self.assertNotEqual(self.state.last_request, 123.)
        self.state.last_request = 123.
        await self.call("/api/v1/field/block")
        self.assertNotEqual(self.state.last_request, 123.)
        self.assertEqual(self.state.requests, 0)

    async def test_source_tag_changes_even_if_dataset_names_stay_the_same(self):
        folder = service.SOURCE / "global-temperature"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "test_2026_12_23.nc"
        path.write_bytes(b"v1")
        with patch.object(service, "file_times", return_value=("2026-12-23",)):
            url = "/api/v1/datasets"
            status, headers, original = await self.call(url)
            self.assertEqual(status, 200)
            check = [(b"if-none-match", headers[b"etag"])]
            self.assertEqual((await self.call(url, headers=check))[0], 304)
            path.write_bytes(b"replaced")
            status, updated, data = await self.call(url, headers=check)
            self.assertEqual((status, data), (200, original))
            self.assertNotEqual(updated[b"etag"], headers[b"etag"])

    async def test_conditional_directory(self):
        status, headers, data = await self.call("/api/v1/forecasts")
        self.assertEqual((status, data["data"]), (200, []))
        status, _, data = await self.call("/api/v1/forecasts", headers=[(b"if-none-match", headers[b"etag"])])
        self.assertEqual((status, data), (304, None))

    async def test_upload_limits_without_content_length_and_duplicate_fields(self):
        url = "/api/v1/datasets/uploads"
        headers = [(b"content-type", b"multipart/form-data; boundary=x")]
        self.state.settings.upload.max_mib = 1
        field = b'--x\r\nContent-Disposition: form-data; name="dataset_id"\r\n\r\nglobal-salinity\r\n'
        cases = ((field * 2 + b"--x\r\n", 400), (field + b"x" * (1 << 20), 413))
        for body, expected in cases:
            status, _, result = await self.call(url, headers=headers, data=body)
            self.assertEqual((status, result["code"]), (expected, 1000))
            self.assertFalse(list((self.root/"downloading").glob("*.part")))

    async def test_upload_limits_and_status(self):
        endpoint = "/api/v1/datasets/uploads"
        headers = [(b"content-type", b"multipart/form-data; boundary=upload")]
        self.state.settings.upload.max_mib = 1
        self.assertEqual((await self.call(endpoint, headers=headers + [(b"content-length", b"1048577")],
                                          data=b""))[0], 413)
        with patch.object(self.state, "upload_slots", asyncio.Semaphore(0)):
            self.assertEqual((await self.call(endpoint, headers=headers, data=b""))[0], 429)
        with patch("server.api.uploads.shutil.disk_usage", return_value=Mock(free=0)):
            self.assertEqual((await self.call(endpoint, headers=headers, data=b"test"))[0], 503)
        self.assertFalse(list((self.root/"downloading").glob("*.part")))

        coords = dict(time=[np.datetime64("2020-01-01")], depth=[1.], latitude=[0., 1.], longitude=[0., 1.])
        for expected, value in (("published", 1.), ("failed", 2.)):
            source = self.root / "input.nc"
            xr.Dataset({"so": (tuple(coords), np.full((1, 1, 2, 2), value), {"units": "1e-3"})},
                       coords=coords).to_netcdf(source)
            data = (b'--upload\r\nContent-Disposition: form-data; name="dataset_id"\r\n\r\nglobal-salinity'
                    b'\r\n--upload\r\nContent-Disposition: form-data; name="file"; filename="sample.nc"\r\n\r\n'
                    + source.read_bytes() + b'\r\n--upload--\r\n')
            status, _, result = await self.call(endpoint, headers=headers, data=data)
            self.assertEqual(status, 202)
            where = endpoint + "/" + result["data"]["upload_id"]
            self.assertEqual((await self.call(where))[2]["data"]["status"], "queued")
            process_pending()
            result = (await self.call(where))[2]["data"]
            self.assertEqual(result["status"], expected)
            self.assertEqual(bool(result["reason"]), expected == "failed")
        path = "/api/v1/datasets/global-salinity/metadata"
        full = (await self.call(path))[2]["data"]
        lean = (await self.call(path + "?include_grid=false"))[2]["data"]
        self.assertEqual(full["grid_id"], lean["grid_id"])
        self.assertIn("latitude_edges", full)
        self.assertNotIn("latitude_edges", lean)


class IndexTests(unittest.TestCase):
    def test_incomplete_scan_cannot_delete_index_rows(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(service, "SOURCE", Path(tmp)):
            conn = Mock()
            with self.assertRaises(FileNotFoundError):
                replace_index(conn, ["global-salinity"], scan_sources)
            (Path(tmp)/"global-salinity").mkdir()
            with self.assertRaises(ValueError):
                replace_index(conn, ["global-salinity"], scan_sources)
            self.assertFalse(any("DELETE" in str(call.args[0]) for call in conn.execute.call_args_list))

    def test_index_deletion_is_scoped_to_the_requested_dataset(self):
        conn = Mock()
        replace_index(conn, ["global-temperature"], lambda key: {"2020-01-01": {"id": key}})
        command, params = conn.execute.call_args.args
        self.assertIn("WHERE dataset_id=:id", str(command))
        self.assertEqual(params, {"id": "global-temperature", "days": ["2020-01-01"]})
