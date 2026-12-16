"""Shared paths for the launcher and the training modules. No optional imports."""
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parent
ROOT = TEMPLATES.parent
