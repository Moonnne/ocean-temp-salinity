"""Directory layout shared by forecast synchronization and point queries."""

from datetime import date, timedelta

from server.datasets import service
from server.datasets.field_types import FIELD_TYPES


OFFICIAL_DIRECTORY = "copernicusmarine"
PROVIDERS = {OFFICIAL_DIRECTORY: "copernicus", "algorithm": "algorithm", "model": "model"}


def ensure_forecast_directories():
    for category in PROVIDERS:
        for dataset in FIELD_TYPES:
            (service.DATA / "forecasts" / category / dataset).mkdir(parents=True, exist_ok=True)


def official_method_dir(dataset):
    return service.DATA / "forecasts" / OFFICIAL_DIRECTORY / dataset / "operational"


def generated_inputs():
    """Find completed algorithm/model NCs in their existing method/batch directories."""
    root = service.DATA / "forecasts"
    for category in ("algorithm", "model"):
        for dataset in FIELD_TYPES:
            for path in sorted((root / category / dataset).glob("*/*/*.nc")):
                try:
                    batch = date.fromisoformat(path.parent.name)
                except ValueError:
                    continue
                if batch.isoformat() == path.parent.name and path.resolve() == path.absolute() and path.is_file():
                    yield dataset, path, batch


def forecast_batches(dataset, base, cutoff):
    """Group eligible snapshots by provider and method, newest first."""
    root = service.DATA / "forecasts"
    for category, provider in PROVIDERS.items():
        for method in sorted((root / category / dataset).glob("*")):
            if not method.is_dir():
                continue
            batches = []
            for offset in range(7):
                day = base - timedelta(days=offset)
                folder = method / day.isoformat()
                if day <= cutoff.date() and folder.is_dir():
                    batches.append((day, folder))
            yield provider, method.name, batches
