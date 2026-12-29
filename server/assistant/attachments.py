"""Validated map targets and read-only snapshots for the current turn."""
import json
from datetime import UTC, date, datetime
from math import isfinite
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, FiniteFloat, model_validator

from server.datasets.field_types import FIELD_TYPES


def _marine_index():
    regions = {}
    aliases = {}
    for lon, lat, _, _, label, english, *_ in json.loads(
        Path(__file__).with_name("regions.json").read_text(encoding="utf8")
    ):
        regions.setdefault(label, []).append(dict(longitude=lon, latitude=lat))
        aliases[label] = label
        if english:
            aliases[english.casefold()] = label
    return regions, aliases


REGIONS, ALIASES = _marine_index()
ID = Annotated[str, Field(pattern=r"^fc_[0-9a-f]{24}$")]
Lon = Annotated[FiniteFloat, Field(ge=-180, le=180)]
Lat = Annotated[FiniteFloat, Field(ge=-90, le=90)]


RATES = (0.25, 0.5, 1, 2, 5)


def _playback_rate(value):
    if value not in RATES:
        raise ValueError("Unsupported playback speed")
    return value


PlaybackRate = Annotated[FiniteFloat, Field(strict=True, json_schema_extra={"enum": list(RATES)}),
                         AfterValidator(_playback_rate)]


class MapContext(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    version: Literal[1]
    request_id: Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
    revision: int = Field(ge=0, le=2**53-1, strict=True)
    view: Literal["globe", "flat"] | None = None
    datasets: list[Literal["global-temperature", "global-salinity"]] = Field(default_factory=list, max_length=2)
    contours: bool | None = Field(default=None, strict=True)
    names: bool | None = Field(default=None, strict=True)
    lines: bool | None = Field(default=None, strict=True)
    playing: bool | None = Field(default=None, strict=True)
    loop: bool | None = Field(default=None, strict=True)
    speed: PlaybackRate | None = None
    can_play: bool | None = Field(default=None, strict=True)
    providers: list[Literal["copernicus", "algorithm", "model"]] = Field(default_factory=list, max_length=3)
    selected_provider: Literal["copernicus", "algorithm", "model"] | None = None
    dataset_id: Literal["global-temperature", "global-salinity"] | None = None
    day: date | None = None
    base_date: date | None = None
    depth_m: FiniteFloat | None = Field(default=None, ge=0, le=12000)
    forecast_id: ID | None = None
    point: tuple[Lon, Lat] | None = None
    bounds: tuple[Lon, Lat, Lon, Lat] | None = None

    @model_validator(mode="after")
    def validate_frame(self):
        fields = (self.dataset_id, self.day, self.base_date, self.depth_m)
        if any(v is None for v in fields) and (any(v is not None for v in fields) or self.forecast_id):
            raise ValueError("Incomplete map data frame")
        if self.view == "globe" and (self.point or self.bounds):
            raise ValueError("Globe view has no planar selection")
        if self.selected_provider and self.selected_provider not in self.providers:
            raise ValueError("Unavailable forecast button")
        return self


class Exchange:
    def __init__(self, context, message):
        self.context = context
        text = message.casefold()
        self.regions = list(dict.fromkeys(name for alias, name in ALIASES.items() if alias in text))
        self.display = []
        self.targets = []
        self.cards = {}

    def prompt(self):
        frame = self.context.model_dump(mode="json", exclude={"version", "request_id", "revision"},
                                        exclude_none=True)
        frame["regions"] = self.regions
        return json.dumps(frame, ensure_ascii=False, separators=(",", ":"))

    def region(self, call_id, key, auto):
        self.targets.append((auto, "focus_region", call_id, dict(region_id=key)))

    def point(self, call_id, result, versions, args):
        auto = args.get("show_on_map", True)
        presentation = args.get("card", "none")
        if not versions or (not auto and presentation == "none"):
            return
        dataset = result["dataset_id"]
        base = result["baseline"]["date"]
        depth = result["depth_m"]
        center = list(map(float, result["cell"]["center"]))
        units = result["units"]
        if (dataset not in FIELD_TYPES or units not in FIELD_TYPES[dataset].units
                or not isfinite(depth) or not 0 <= depth <= 12000
                or len(center) != 2 or not -180 <= center[0] <= 180 or not -90 <= center[1] <= 90):
            return
        selected = args.get("forecast_id")
        start = 7 + args.get("start_offset", -7)
        span = 8 + args.get("end_offset", 7) - start
        identity = (dataset, *center, depth, base, selected, start, span)
        source = selected or "source"
        target = versions.get(source, {}).get(base)
        if target:
            fields = dict(dataset_id=dataset, center=center, depth_m=depth, day=base,
                          forecast_id=selected, data_version=target)
            self.targets.append((auto, "inspect_point", call_id, fields))
        if presentation == "none" or (identity in self.cards and not auto):
            return
        series = {k: result[k] for k in ("dataset_id", "variable", "units", "depth_m", "cell", "baseline",
                                        "history", "source_after", "forecast_history", "forecast")}
        for key, count in (("history", 7), ("source_after", 7), ("forecast_history", 8), ("forecast", 7)):
            window = series[key]
            rows = window.get("series", [window])
            if (len(window["dates"]) != count or len(rows) > 10
                    or any(len(row["values"]) != count for row in rows)):
                return
        if len(self.cards) >= 2 and identity not in self.cards:
            if not auto:
                return
            self.cards.popitem()
        self.cards[identity] = (call_id, dict(series=series, versions=versions, start=start, span=span,
                                              presentation=presentation,
                                              saved_at=datetime.now(UTC).isoformat()))

    def finish(self):
        def attachment(kind, call_id, fields):
            return dict(version=1, id=f"{call_id}-{kind}", type=kind, call_id=call_id, **fields)

        items = [attachment("series_card", *card) for card in self.cards.values()]
        targets = self.targets
        if targets:
            # Prefer explicit intent over incidental lookups used for comparison.
            _, kind, call_id, fields = max(targets, key=lambda row: (row[0], row[1] == "focus_region"))
            items.append(attachment(kind, call_id, fields))
        items.extend(attachment("set_map_view", *action) for action in self.display)
        return dict(request_id=self.context.request_id, revision=self.context.revision, attachments=items)
