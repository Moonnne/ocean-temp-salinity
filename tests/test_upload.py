import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi import HTTPException
import numpy as np
from starlette.requests import Request
import xarray as xr

from types import SimpleNamespace

from server.api.uploads import upload
from server.datasets import service


class UploadTests(unittest.IsolatedAsyncioTestCase):
    async def test_stream_cleanup_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            directory = root / "downloading"
            directory.mkdir()
            other = directory / "other-upload.part"
            other.touch()
            async def transmit(events):
                async def receive():
                    event = next(events, None)
                    if event is None:
                        await asyncio.Event().wait()
                    if isinstance(event, BaseException):
                        raise event
                    return event
                headers = [(b"content-type", b"multipart/form-data; boundary=test-boundary")]
                limits = SimpleNamespace(max_mib=10, reserve_mib=0, timeout_seconds=15)
                state = SimpleNamespace(settings=SimpleNamespace(upload=limits), upload_slots=asyncio.Semaphore(1))
                request = Request(dict(type="http", headers=headers, app=SimpleNamespace(state=state)), receive)
                return await upload(request)

            file_header = (b'--test-boundary\r\nContent-Disposition: form-data; name="file"; '
                           b'filename="example"\r\nContent-Type: application/octet-stream\r\n\r\n')
            def field(name, value):
                return (f'--test-boundary\r\nContent-Disposition: form-data; name="{name}"'
                        f'\r\n\r\n{value}\r\n').encode()
            chunk = dict(type="http.request", body=file_header+b"partial", more_body=True)
            with patch.object(service, "DATA", root), patch.object(service, "RAW", root / "raw"):
                for event, status in [(dict(type="http.disconnect"), 400), (TimeoutError(), 408)]:
                    with self.assertRaises(HTTPException) as caught:
                        await transmit(iter([chunk, event]))
                    self.assertEqual(caught.exception.status_code, status)
                    self.assertEqual(list(directory.iterdir()), [other])
                with self.assertRaises(asyncio.CancelledError):
                    await transmit(iter([chunk, asyncio.CancelledError()]))
                coords = dict(time=[np.datetime64("2026-12-01")], depth=[1.0],
                              latitude=[0., 1.], longitude=[0., 1.])
                ds = xr.Dataset({"so": (tuple(coords), np.ones((1, 1, 2, 2)))}, coords=coords)
                fixture = root / "test.nc"
                ds.to_netcdf(fixture)
                prefix = file_header + fixture.read_bytes() + b"\r\n" + field("dataset_id", "global-salinity")
                end = b"--test-boundary--\r\n"
                def complete(body):
                    return dict(type="http.request", body=body, more_body=False)
                with self.assertRaises(HTTPException) as missing:
                    await transmit(iter([complete(file_header + fixture.read_bytes() + b"\r\n" + end)]))
                self.assertEqual(missing.exception.status_code, 422)
                body = prefix + field("filename", "全球 盐度.data")
                with self.assertRaises(HTTPException) as truncated:
                    await transmit(iter([complete(body)]))
                self.assertEqual(truncated.exception.status_code, 400)
                message = complete(body + end)
                with self.assertRaises(HTTPException) as caught:
                    await transmit(iter([message]))
                self.assertEqual(caught.exception.status_code, 422)
                self.assertFalse((root / "raw").exists())
                with (patch.object(service, "GLOBAL_LAT", np.array([0, 1])),
                      patch.object(service, "GLOBAL_LON", np.array([0, 1]))):
                    implicit = await transmit(iter([complete(prefix + end)]))
                    self.assertEqual(implicit.data["original_filename"], "example")
                    with self.assertRaises(HTTPException) as cancelled:
                        await transmit(iter([message, {"type": "http.disconnect"}]))
                    self.assertEqual(cancelled.exception.status_code, 400)
                    result = await transmit(iter([
                        dict(type="http.request", body=body[:120], more_body=True),
                        complete(body[120:] + end),
                    ]))
                self.assertEqual(result.data["original_filename"], "全球 盐度.data")
                destination = root / "raw/global-salinity" / result.data["filename"]
                self.assertEqual(destination.read_bytes(), fixture.read_bytes())
                self.assertEqual(list(directory.iterdir()), [other])
