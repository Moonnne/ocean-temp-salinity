from .base import FieldType


TEMPERATURE = FieldType(
    dataset_id="global-temperature",
    variable="thetao",
    units=("degrees_C", "degree_C", "degC", "degree_Celsius", "degrees_Celsius", "Celsius", "°C"),
)
