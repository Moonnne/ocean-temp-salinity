"""Run with python -m tests.benchmark_forecasts. Uses only temporary 2x2 daily NC files."""

from datetime import timedelta
import os
import shutil
from time import perf_counter
from unittest.mock import patch

from server.datasets import forecast_catalog as fc
from tests.test_sync import SyncTests


def measure(paths):
    with (patch.object(fc, "catalog", fc.ForecastCatalog()),
          patch.object(fc, "forecast_info", wraps=fc.forecast_info) as opened):
        for mode in ("cold", "warm", "rescan", "one_changed"):
            if mode == "one_changed":
                os.utime(paths[-1], (100000, 100000))
            start = perf_counter()
            if mode in ("rescan", "one_changed"):
                fc.catalog.read(force=True)
            batches = fc.list_batches()
            elapsed = (perf_counter() - start) * 1000
            print(f"{len(paths):4} files {len(batches):3} batches {mode:12} {elapsed:9.3f} ms "
                  f"{opened.call_count:4} header reads")
            opened.reset_mock()


def main():
    fixture = SyncTests()
    try:
        fixture.setUp()
        today = fixture.today
        originals = [
            fixture.snapshot("model", today - timedelta(days=age), today + timedelta(days=lead - age))
            for age in range(15) for lead in range(1, 8) if lead - age >= -7
        ]
        paths = list(originals)
        for methods in range(2, 13):
            for source in originals:
                dest = source.parents[2] / f"model{methods}" / source.parent.name / source.name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, dest)
                paths.append(dest)
            if methods in (3, 6, 7, 12):
                measure(paths)
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    main()
