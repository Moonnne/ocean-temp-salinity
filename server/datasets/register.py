"""Run local preprocessing or explicitly refresh the published-day PostgreSQL index."""

import argparse

from server.config import startup_settings
from server.db import connect_database
from server.datasets import service
from server.datasets.field_types import FIELD_TYPES
from server.datasets.preprocess import process_pending
from server.datasets.repository import replace_index


def scan_sources(dataset_id):
    """Fail closed. An inaccessible or empty directory is not a removal request."""
    folder = service.SOURCE / dataset_id
    files = sorted(p for p in folder.iterdir() if p.suffix == ".nc")
    rows = {}
    for path in files:
        if not service.DAY_SUFFIX.search(path.name) or path.is_symlink():
            raise ValueError(f"Unexpected source file for {dataset_id}")
        version = service.source_version(path)
        grid = service.prepare(path, version)
        day = grid.times[0][:10]
        if day in rows:
            raise ValueError(f"Duplicate day for {dataset_id} on {day}")
        rows[day] = dict(id=dataset_id, day=day, path=path.relative_to(service.DATA).as_posix(),
                         version=version, depths=grid.depths)
    if not rows:
        raise ValueError(f"Empty source directory for {dataset_id}, retaining previous index")
    return rows


def refresh_published_index(dataset_id=None):
    keys = [dataset_id] if dataset_id else FIELD_TYPES
    if any(k not in FIELD_TYPES for k in keys):
        raise ValueError("Unknown dataset")
    with connect_database(startup_settings()) as conn, conn.begin():
        replace_index(conn, keys, scan_sources)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index-source", action="store_true", help="Refresh published daily indexes")
    parser.add_argument("--dataset", choices=list(FIELD_TYPES), help="Limit index refresh to a single dataset")
    args = parser.parse_args()
    if args.index_source:
        refresh_published_index(args.dataset)
    else:
        process_pending()
