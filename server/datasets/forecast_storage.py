"""Directory layout shared by forecast synchronization and point queries."""

from collections import defaultdict
from datetime import timedelta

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


def forecast_batches(dataset, base, cutoff):
    """Group eligible snapshots by provider and method, newest first."""
    root = service.DATA / "forecasts"
    methods = defaultdict(list)
    for category, provider in PROVIDERS.items():
        for method in sorted((root / category / dataset).glob("*")):
            if method.is_dir():
                methods[provider, method.name].append((method, False))

    # Older installations stored <provider>/<method>/<batch>/<dataset>.
    for method in sorted(root.glob("*/*")):
        if method.name not in FIELD_TYPES and method.is_dir():
            methods[method.parent.name, method.name].append((method, True))

    for (provider, method), layouts in methods.items():
        batches = []
        for offset in range(7):
            day = base - timedelta(days=offset)
            if day > cutoff.date():
                continue
            for directory, legacy in layouts:
                folder = directory / day.isoformat()
                if legacy:
                    folder = folder / dataset
                if folder.is_dir():
                    batches.append((day, folder))
        yield provider, method, batches
