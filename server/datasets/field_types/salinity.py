from .base import FieldType


SALINITY = FieldType(
    dataset_id="global-salinity",
    variable="so",
    units=("1e-3", "1e-03", "0.001", "PSU", "psu", "1", "PSS-78"),
)
