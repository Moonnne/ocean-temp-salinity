"""Training-only configuration and paths. No application startup or config repair."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator
import yaml

from . import ROOT, TEMPLATES

KEYS = ("global-temperature", "global-salinity")
AUXILIARY = {
    "uo": "cmems_mod_glo_phy-cur_anfc_0.083deg_P1D-m",
    "vo": "cmems_mod_glo_phy-cur_anfc_0.083deg_P1D-m",
    "zos": "cmems_mod_glo_phy_anfc_0.083deg_P1D-m",
}


class Experiment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    joint: Literal[True] = True
    auxiliary: tuple[Literal["uo", "vo", "zos"], ...] = ()
    gradient_weight: float = Field(default=0, ge=0, le=1)
    focus_fraction: float = Field(default=0, ge=0, le=1)

    @model_validator(mode="after")
    def unique_inputs(self):
        if len(set(self.auxiliary)) != len(self.auxiliary):
            raise ValueError("Repeated auxiliary input")
        return self

    @property
    def channels(self):
        # Each additional variable has seven values and seven independent masks.
        return 34 + 14 * len(self.auxiliary)


class DownloadSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str
    password: SecretStr
    workers: int = Field(ge=1, le=10)
    variables: dict[str, str]
    auxiliary: dict[Literal["uo", "vo", "zos"], str] = Field(default_factory=lambda: AUXILIARY.copy())


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
    device: Literal["auto", "cpu", "cuda"]
    epochs: int = Field(ge=1)
    steps: int = Field(ge=1)
    eval_steps: int = Field(ge=1)
    batch: int = Field(ge=1)
    workers: int = Field(ge=0, le=10)
    splits: dict[str, tuple[date, date]]
    download: DownloadSettings
    experiment: Experiment

    @model_validator(mode="after")
    def validate_windows(self):
        if set(self.splits) != {"train", "valid", "test"}:
            raise ValueError("Expected train, valid and test dates")
        previous = None
        for key in ("train", "valid", "test"):
            start, end = self.splits[key]
            if (end - start).days < 13 or (previous and start <= previous):
                raise ValueError("Use ordered, non-overlapping windows of at least 14 days")
            previous = end
        if set(self.download.variables) != set(KEYS):
            raise ValueError("Temperature and salinity are required")
        if set(self.download.auxiliary) != set(AUXILIARY):
            raise ValueError("Expected uo, vo and zos product IDs")
        return self


def read_config():
    path = ROOT / "config.yaml"
    if not path.exists():
        path = TEMPLATES / "config.example.yaml"
    try:
        return Settings.model_validate(yaml.safe_load(path.read_bytes()))
    except (ValueError, yaml.YAMLError) as exc:
        raise SystemExit(f"Invalid trainer configuration in {path}: {type(exc).__name__}") from None


CONFIG = read_config()
SPLITS = {key: CONFIG.splits[key] for key in ("train", "valid", "test")}
SOURCE = ROOT / "datasets"
WORK = ROOT / "work" / CONFIG.run
OUT = ROOT / "output" / CONFIG.run
CONTROL = ROOT / "control.yaml"


def device_name():
    if CONFIG.device == "auto":
        import torch
        return "cuda" if torch.cuda.is_available() else "cpu"
    return CONFIG.device
