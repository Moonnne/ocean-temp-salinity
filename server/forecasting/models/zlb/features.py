"""The input contract shared by zlb v1 training and inference."""
import numpy as np

DEPTHS = (0.49402499198913574, 186.12559509277344, 1245.291015625)
SIZE = 128


def encode(values, day, depth, latitude, longitude, stats):
    mean, scale = stats
    valid = np.isfinite(values)
    phase = 2 * np.pi * (day.timetuple().tm_yday - 1) / 365.2425
    lon = np.deg2rad(longitude)
    x = np.empty((20, SIZE, SIZE), dtype=np.float32)
    x[:7] = np.where(valid, (values - mean) / scale, 0)
    x[7:14] = valid
    x[14] = latitude[:, None] / 90
    x[15] = np.sin(lon)
    x[16] = np.cos(lon)
    x[17] = depth / 1500
    x[18] = np.sin(phase)
    x[19] = np.cos(phase)
    return x
