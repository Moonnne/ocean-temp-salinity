"""Run with python -m server.datasets.register to publish metadata to PostgreSQL."""

import json

from sqlalchemy import text

from server.config import startup_settings
from server.datasets.service import DATA, DATASET_ID, SOURCE, current_grid
from server.db import connect_database


def register():
    grid = current_grid()
    with connect_database(startup_settings()) as connection, connection.begin():
        connection.execute(text("""
            CREATE TABLE IF NOT EXISTS salinity_datasets (
                dataset_id text PRIMARY KEY, version text NOT NULL,
                source_path text NOT NULL, metadata jsonb NOT NULL
            )
        """))
        connection.execute(text("""
            INSERT INTO salinity_datasets (dataset_id, version, source_path, metadata)
            VALUES (:id, :version, :path, CAST(:metadata AS jsonb))
            ON CONFLICT (dataset_id) DO UPDATE SET version = EXCLUDED.version,
                source_path = EXCLUDED.source_path, metadata = EXCLUDED.metadata
        """), dict(id=DATASET_ID, version=grid.version, path=SOURCE.relative_to(DATA.parent).as_posix(),
                   metadata=json.dumps(grid.metadata())))


if __name__ == "__main__":
    register()
