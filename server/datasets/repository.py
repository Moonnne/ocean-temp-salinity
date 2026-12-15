"""Explicit PostgreSQL index refresh. Raw inputs never enter PostgreSQL."""

from sqlalchemy import text


def replace_index(conn, keys, scan):
    conn.execute(text("SELECT pg_advisory_xact_lock(1762994601)"))
    snapshots = {key: scan(key) for key in keys}
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS dataset_days (
            dataset_id text NOT NULL, day date NOT NULL, source_path text NOT NULL,
            version text NOT NULL, depths_m double precision[] NOT NULL, PRIMARY KEY(dataset_id, day))
    """))
    for key, rows in snapshots.items():
        conn.execute(text("""
            INSERT INTO dataset_days (dataset_id, day, source_path, version, depths_m)
            VALUES (:id, :day, :path, :version, :depths)
            ON CONFLICT (dataset_id, day) DO UPDATE SET source_path=excluded.source_path,
                version=excluded.version, depths_m=excluded.depths_m
        """), list(rows.values()))
        conn.execute(text("""
            DELETE FROM dataset_days WHERE dataset_id=:id AND NOT (day = ANY(CAST(:days AS date[])))
        """), dict(id=key, days=list(rows)))
