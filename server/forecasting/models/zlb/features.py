"""Feature order and scaling shared by the trainer and ONNX inference."""
import numpy as np

DEPTHS = (0.49402499198913574, 186.12559509277344, 1245.291015625)
SIZE = 128


def masked_history(values, stats):
    mean, scale = stats
    valid = np.isfinite(values)
    return np.where(valid, (values - mean) / scale, 0).astype(np.float32, copy=False), valid


def encode(values, day, depth, latitude, longitude, stats):
    phase = 2 * np.pi * (day.timetuple().tm_yday - 1) / 365.2425
    lon = np.deg2rad(longitude)
    x = np.empty((20, SIZE, SIZE), dtype=np.float32)
    x[:7], x[7:14] = masked_history(values, stats)
    x[14] = latitude[:, None] / 90
    x[15] = np.sin(lon)
    x[16] = np.cos(lon)
    x[17] = depth / 1500
    x[18] = np.sin(phase)
    x[19] = np.cos(phase)
    return x
