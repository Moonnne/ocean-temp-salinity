"""Run local preprocessing or explicitly refresh the published-day PostgreSQL index."""

import argparse
import logging

from sqlalchemy import text

from server.config import startup_settings
from server.db import connect_database
from server.datasets import service
from server.datasets.field_types import FIELD_TYPES
from server.datasets.preprocess import process_pending

log = logging.getLogger(__name__)


def index_sources(conn, paths):
    indexed = set()
    for path in paths:
        dataset_id = path.parent.name
        version = service.source_version(path)
        try:
            times = service.file_times(path, version)
        except (KeyError, TypeError, ValueError, OSError) as exc:
            log.warning("Rejected published file %s: %s", path.name, exc)
            continue
        grid = service.prepare(path, version)
        indexed.add((dataset_id, times[0][:10]))
        conn.execute(text("""
            INSERT INTO dataset_days (dataset_id, day, source_path, version, depths_m)
            VALUES (:id, :day, :path, :version, :depths)
            ON CONFLICT (dataset_id, day) DO UPDATE SET source_path=excluded.source_path,
                version=excluded.version, depths_m=excluded.depths_m
        """), dict(id=dataset_id, day=times[0][:10], path=path.relative_to(service.DATA).as_posix(),
                   version=version, depths=grid.depths))
    return indexed


def refresh_published_index():
    with connect_database(startup_settings()) as conn, conn.begin(), service.IO_LOCK:
        conn.execute(text("SELECT pg_advisory_xact_lock(1762994601)"))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS dataset_days (
                dataset_id text NOT NULL, day date NOT NULL, source_path text NOT NULL,
                version text NOT NULL, depths_m double precision[] NOT NULL, PRIMARY KEY(dataset_id, day))
        """))
        indexed = index_sources(conn, (p for key in FIELD_TYPES for p in service.daily_files(key)))
        for row in conn.execute(text("SELECT dataset_id, day FROM dataset_days")).all():
            if (row.dataset_id, row.day.isoformat()) not in indexed:
                conn.execute(text("DELETE FROM dataset_days WHERE dataset_id=:id AND day=:day"),
                             dict(id=row.dataset_id, day=row.day))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index-source", action="store_true",
                        help="Refresh dataset_days from published source files.")
    if parser.parse_args().index_source:
        refresh_published_index()
    else:
        process_pending()
