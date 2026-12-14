"""在配置了数据库时，把预测批次镜像到 PostgreSQL。"""

import json

from sqlalchemy import text

from server.config import startup_settings
from server.db import connect_database


def register_run(record: dict) -> None:
    """写入或更新一条批次记录；是否可用由调用方决定。"""
    with connect_database(startup_settings()) as connection, connection.begin():
        connection.execute(text("""
            CREATE TABLE IF NOT EXISTS forecast_runs (
                run_id text PRIMARY KEY, dataset_id text NOT NULL, variable text NOT NULL,
                model text NOT NULL, init_time timestamptz NOT NULL, horizon integer NOT NULL,
                status text NOT NULL, result_path text NOT NULL,
                metadata jsonb NOT NULL, created_at timestamptz NOT NULL
            )
        """))
        connection.execute(text("""
            INSERT INTO forecast_runs (run_id, dataset_id, variable, model, init_time, horizon,
                                       status, result_path, metadata, created_at)
            VALUES (:run_id, :dataset_id, :variable, :model, CAST(:init_time AS timestamptz),
                    :horizon, :status, :result_path, CAST(:metadata AS jsonb),
                    CAST(:created_at AS timestamptz))
            ON CONFLICT (run_id) DO UPDATE SET status = EXCLUDED.status,
                result_path = EXCLUDED.result_path, metadata = EXCLUDED.metadata
        """), dict(run_id=record["run_id"], dataset_id=record["dataset_id"],
                   variable=record["variable"], model=record["model"],
                   init_time=record["init_time"], horizon=record["horizon"],
                   status=record["status"], result_path=record["path"],
                   metadata=json.dumps(record, ensure_ascii=False),
                   created_at=record["created_at"]))
