from dataclasses import dataclass


@dataclass(frozen=True)
class FieldType:
    """Map a public dataset ID to its NetCDF data variable."""

    dataset_id: str
    variable: str
    units: tuple[str, ...] = ()
