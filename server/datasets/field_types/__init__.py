"""Registered NetCDF field types, keyed by their public dataset IDs."""

from .salinity import SALINITY
from .temperature import TEMPERATURE


FIELD_TYPES = {field.dataset_id: field for field in (SALINITY, TEMPERATURE)}
