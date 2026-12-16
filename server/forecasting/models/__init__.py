"""Only registered models can be scheduled. Loading the runtime is lazy."""
from .zlb import ZlbV1

MODELS = {ZlbV1.name: ZlbV1()}
