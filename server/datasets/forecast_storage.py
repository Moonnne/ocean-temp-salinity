"""Directory layout shared by forecast synchronization and point queries."""

from datetime import UTC, datetime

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
    """Scan final files as well, since external producers may use canonical names."""
    for category in ("algorithm", "model"):
        for dataset in FIELD_TYPES:
            root = service.DATA / "forecasts" / category / dataset
            for path in sorted(root.glob("*/*.nc")):
                if not path.is_file() or path.resolve() != path.absolute():
                    continue
                yield dataset, path, datetime.now(UTC).date()
