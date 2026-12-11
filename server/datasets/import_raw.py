"""Import a local NetCDF file into its raw dataset directory."""

import argparse
from pathlib import Path
import shutil
from uuid import uuid4

from server.datasets import service
from server.datasets.field_types import FIELD_TYPES
from server.datasets.preprocess import validate_upload


def import_raw(source: Path, dataset_id: str):
    if dataset_id not in FIELD_TYPES or not source.is_file():
        raise ValueError("Expected a regular file and a known dataset")
    folder = service.RAW / dataset_id
    folder.mkdir(parents=True, exist_ok=True)
    if source.resolve().parent == folder.resolve():
        validate_upload(source, dataset_id)
        return source
    target = folder / f"{uuid4().hex}.nc"
    staging = service.DATA / "downloading" / target.with_suffix(".part").name
    staging.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copyfile(source, staging)
        validate_upload(staging, dataset_id)
        staging.replace(target)
    finally:
        staging.unlink(missing_ok=True)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("dataset_id", choices=list(FIELD_TYPES))
    args = parser.parse_args()
    print(import_raw(args.source, args.dataset_id))
