"""HTTP upload adapter. File bytes go directly to one bounded staging file."""

import asyncio
import logging
import shutil
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from python_multipart import MultipartParser
from python_multipart.exceptions import MultipartParseError
from python_multipart.multipart import parse_options_header
from starlette.requests import ClientDisconnect

from server.api.responses import ApiResponse, errors, success
from server.api.schemas import UploadReceipt, UploadStatus
from server.datasets import uploads
from server.datasets.field_types import FIELD_TYPES
from server.datasets.preprocess import validate_upload


router = APIRouter(prefix="/datasets/uploads", tags=["Uploads"])


class UploadForm:
    """Handle our three form parts using python-multipart's public streaming callbacks."""

    def __init__(self, boundary, output):
        self.output = output
        self.fields = {}
        self.complete = False
        self.parser = MultipartParser(boundary, {
            "on_part_begin": self.begin, "on_header_field": self.header_field,
            "on_header_value": self.header_value, "on_header_end": self.header_end,
            "on_headers_finished": self.headers_finished, "on_part_data": self.data,
            "on_end": self.end,
        })

    def begin(self):
        self.header = self.value = b""
        self.options = {}

    def header_field(self, data, start, end):
        self.header += data[start:end]
        if len(self.header) > 256:
            raise HTTPException(400, "Invalid form header.")

    def header_value(self, data, start, end):
        self.value += data[start:end]
        if len(self.value) > 8192:
            raise HTTPException(400, "Invalid form header.")

    def header_end(self):
        if self.header.lower() == b"content-disposition":
            _, self.options = parse_options_header(self.value)
        self.header = self.value = b""

    def headers_finished(self):
        self.name = self.options.get(b"name")
        if self.name not in (b"dataset_id", b"filename", b"file") or self.name in self.fields:
            raise HTTPException(400, "Unexpected or duplicate form field.")
        if (self.name == b"file") != (b"filename" in self.options):
            raise HTTPException(422, "Expected a single file field.")
        self.fields[self.name] = self.options.get(b"filename", b"")

    def data(self, data, start, end):
        if self.name == b"file":
            self.output.write(memoryview(data)[start:end])
        else:
            self.fields[self.name] += data[start:end]
            if len(self.fields[self.name]) > 4096:
                raise HTTPException(413, "Text field too large.")

    def end(self):
        self.complete = True

    def result(self):
        self.parser.finalize()
        if not self.complete:
            raise HTTPException(400, "Incomplete multipart upload.")
        if not self.fields.get(b"dataset_id") or not self.output.tell():
            raise HTTPException(422, "Expected dataset_id and a nonempty file.")
        dataset = self.fields[b"dataset_id"].decode()
        if dataset not in FIELD_TYPES:
            raise HTTPException(404, "Unknown dataset.")
        return dataset, (self.fields.get(b"filename") or self.fields[b"file"]).decode()


async def run_io(fn, *args):
    # Wait for the active write/validation to release the file on Windows before cleanup.
    task = asyncio.create_task(asyncio.to_thread(fn, *args))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await task
        raise


async def receive_file(request, path, boundary, limits):
    limit = limits.max_mib << 20
    length = request.headers.get("content-length")
    if length and (len(length) > 20 or not length.isdecimal()):
        raise HTTPException(400, "Invalid content length.")
    expected = int(length) if length else None
    if expected is not None and expected > limit:
        raise HTTPException(413, "Upload exceeds configured limit.")
    stream = request.stream()
    received = next_check = 0
    with path.open("xb") as output:
        form = UploadForm(boundary, output)
        while True:
            try:
                chunk = await asyncio.wait_for(anext(stream), timeout=60)
            except StopAsyncIteration:
                break
            received += len(chunk)
            if received > limit:
                raise HTTPException(413, "Upload exceeds configured limit.")
            if received >= next_check:
                free = (await asyncio.to_thread(shutil.disk_usage, path.parent)).free
                budget = free - (limits.reserve_mib << 20) - len(chunk)
                if budget < 0 or (expected is not None and expected - received > budget):
                    raise HTTPException(503, "Insufficient staging space.")
                next_check = received + min(16 << 20, budget)
            if chunk:
                await run_io(form.parser.write, chunk)
        if expected is not None and expected != received:
            raise HTTPException(400, "Incomplete upload.")
        return form.result()


@router.post("", status_code=202, responses=errors(400, 404, 408, 413, 415, 429, 503),
             openapi_extra={"requestBody": {"required": True, "content": {
                 "multipart/form-data": {"schema": {"type": "object",
                    "required": ["dataset_id", "file"], "properties": {
                        "dataset_id": {"type": "string", "enum": list(FIELD_TYPES)},
                        "filename": {"type": "string"},
                        "file": {"type": "string", "format": "binary"}}}}}}})
async def upload(request: Request) -> ApiResponse[UploadReceipt]:
    media, options = parse_options_header(request.headers.get("content-type", ""))
    if media.lower() != b"multipart/form-data":
        raise HTTPException(415, "Expected multipart/form-data.")
    if not options.get(b"boundary"):
        raise HTTPException(400, "Missing boundary.")
    slots = request.app.state.upload_slots
    limits = request.app.state.settings.upload
    if slots.locked():
        raise HTTPException(429, "Upload capacity reached. Retry later.")
    async with slots:
        try:
            with uploads.staging_file() as path:
                async with asyncio.timeout(limits.timeout_seconds):
                    key, filename = await receive_file(request, path, options[b"boundary"], limits)
                try:
                    await run_io(validate_upload, path, key)
                except (ValueError, TypeError, KeyError, OSError, RuntimeError):
                    raise HTTPException(422, "Expected a compatible global NetCDF for today or earlier.") from None
                if await request.is_disconnected():
                    raise ClientDisconnect
                raw = uploads.enqueue(path, key, track=True)
                # Only a trusted authentication middleware may populate this ASGI state.
                actor = getattr(request.state, "operator_id", None) or "anonymous"
                logging.getLogger(__name__).info("job=upload id=%s dataset=%s operator=%r", raw.stem, key, actor)
                return success(dict(upload_id=raw.stem, dataset_id=key, filename=raw.name,
                                    original_filename=filename, status="queued"))
        except (MultipartParseError, UnicodeError, ClientDisconnect):
            raise HTTPException(400, "Invalid or incomplete multipart upload.") from None
        except TimeoutError:
            raise HTTPException(408, "Upload timed out.") from None
        except OSError:
            raise HTTPException(503, "Upload storage unavailable.") from None


@router.get("/{upload_id}", responses=errors(404))
def upload_status(upload_id: UUID) -> ApiResponse[UploadStatus]:
    result = uploads.status(upload_id.hex)
    if result is None:
        raise HTTPException(404, "Upload result unknown or expired.")
    return success(result)
