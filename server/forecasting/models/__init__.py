"""Only registered models can be scheduled. Loading the runtime is lazy."""
from .zlb import ZlbV2

MODELS = {ZlbV2.name: ZlbV2()}
