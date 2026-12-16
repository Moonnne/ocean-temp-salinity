"""Read validated live settings between optimization steps. No HTTP or code execution."""
from datetime import datetime, UTC
import json
import os
import time

from pydantic import BaseModel, ConfigDict, Field, ValidationError
import yaml

from .runtime import free_mib
from .settings import CONTROL


class Options(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)
    temperature_lr: float = Field(gt=0, le=0.01)
    salinity_lr: float = Field(gt=0, le=0.01)
    weight_decay: float = Field(ge=0, le=1)
    grad_clip: float = Field(gt=0, le=100)
    huber_beta: float = Field(gt=0, le=10)
    micro_batch: int = Field(ge=0, le=64)
    pause: bool
    stop_after_epoch: bool
    review_epoch: int = Field(default=0, ge=0)

    def should_stop(self, epoch):
        return self.stop_after_epoch or self.review_epoch == epoch


class Monitor:
    def __init__(self, folder):
        self.folder = folder
        self.options = None
        self.raw = None
        self.error = None
        self.next_check = 0
        self.poll()

    def record(self, phase, **values):
        row = dict(utc=datetime.now(UTC).isoformat(), phase=phase,
                   free_ram_mib=free_mib(), options=self.options.model_dump(),
                   control_error=self.error, **values)
        payload = json.dumps(row, allow_nan=False)
        with (self.folder / "metrics.jsonl").open("a", encoding="utf-8", newline="\n") as f:
            f.write(payload + "\n")
        # A reader may briefly hold status.json open on Windows.
        temp = self.folder / "status.partial"
        temp.write_text(payload + "\n", encoding="utf-8", newline="\n")
        try:
            os.replace(temp, self.folder / "status.json")
        except PermissionError:
            print("Status busy, metrics.jsonl is up to date.")

    def poll(self, force=False):
        now = time.monotonic()
        if not force and now < self.next_check:
            return
        self.next_check = now + 1
        try:
            raw = CONTROL.read_bytes()
            if self.raw == raw and not self.error:
                return
            updated = Options.model_validate(yaml.safe_load(raw))
        except (OSError, ValidationError, yaml.YAMLError, UnicodeError) as exc:
            if self.options is None:
                raise SystemExit(f"Invalid {CONTROL}: {exc}") from None
            if self.error != str(exc):
                self.error = str(exc)
                print(f"Keeping last valid controls: {exc}")
                self.record("control_rejected")
            return
        self.raw, self.options, self.error = raw, updated, None
        print("Applied controls:", updated.model_dump())
        self.record("control_applied")

    def check(self, key, epoch, step):
        self.poll()
        if self.options.pause:
            self.record("paused", variable=key, epoch=epoch, step=step)
            print("Paused. Set pause: false to continue.")
            while self.options.pause:
                time.sleep(1)
                self.poll(force=True)
            self.record("resumed", variable=key, epoch=epoch, step=step)
        return self.options
