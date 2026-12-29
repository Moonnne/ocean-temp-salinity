"""Load local configuration from the project root."""

import os
from pathlib import Path
from textwrap import indent
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, ValidationError, field_validator, model_validator
from server.datasets.field_types import FIELD_TYPES
from server.forecasting.algorithms import ALGORITHMS
from server.forecasting.models import MODELS


CONFIG_FILE = Path(__file__).resolve().parents[1] / "config.yaml"
CONFIG_TEMPLATE = Path(__file__).with_name("config.example.yaml")


class ConfigSection(BaseModel):
    model_config = ConfigDict(extra="ignore")


class ServerSettings(ConfigSection):
    host: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    port: int = Field(strict=True, ge=1, le=65535)


class CacheSettings(ConfigSection):
    min_mib: int = Field(strict=True, ge=0)
    max_mib: int = Field(strict=True, ge=0)
    idle_seconds: int = Field(strict=True, ge=1)

    @model_validator(mode="after")
    def check_capacity(self):
        if self.min_mib > self.max_mib:
            raise ValueError("cache.min_mib must not exceed cache.max_mib")
        return self


class UploadSettings(ConfigSection):
    max_mib: int = Field(strict=True, ge=1)
    reserve_mib: int = Field(strict=True, ge=0)
    max_concurrent: int = Field(strict=True, ge=1)
    timeout_seconds: int = Field(strict=True, ge=1)


class DatabaseSettings(ConfigSection):
    host: str
    port: int = Field(strict=True, ge=1, le=65535)
    name: str
    user: str
    password: SecretStr


class AssistantSettings(ConfigSection):
    api_key: SecretStr
    base_url: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^https?://[^\s]+$")]
    responses_path: Annotated[str, StringConstraints(strip_whitespace=True)]
    trust_env: bool = Field(strict=True)
    model: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    timeout_seconds: int = Field(strict=True, ge=5, le=300)
    max_retries: int = Field(strict=True, ge=0, le=5)
    max_rounds: int = Field(strict=True, ge=1, le=8)
    memory_messages: int = Field(strict=True, ge=0, le=40)
    session_ttl_seconds: int = Field(strict=True, ge=60, le=86400)


DepthMetres = Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]


class DepthRange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    min_m: DepthMetres
    max_m: DepthMetres

    @model_validator(mode="after")
    def check_order(self):
        if self.max_m < self.min_m:
            raise ValueError("max_m must be at least min_m")
        return self


class CopernicusSettings(ConfigSection):
    auto_sync: bool
    sync_forecasts: bool
    username: str
    password: SecretStr
    area: Literal["global"]
    check_interval_minutes: int = Field(ge=1)
    forecast_refresh_hours: int = Field(ge=1, le=24)
    history_lookback_days: int = Field(ge=0, le=7)
    depths_m: list[DepthMetres | DepthRange] = Field(min_length=1)
    download_workers: int = Field(default=8, strict=True, ge=1, le=10)
    variables: dict[str, str]

    @field_validator("variables")
    @classmethod
    def known_variables(cls, value):
        if not value or any(key not in FIELD_TYPES or not remote.strip() for key, remote in value.items()):
            raise ValueError("Expected registered categories and nonempty remote dataset IDs")
        return value


class ForecastSettings(ConfigSection):
    enabled: bool
    idle_seconds: int = Field(strict=True, ge=1)
    cpu_soft_percent: int = Field(default=85, strict=True, ge=1, le=100)
    min_available_mib: int = Field(default=384, strict=True, ge=0)
    backfill_model_history: bool = True
    horizon_days: int = Field(strict=True, ge=1, le=7)
    model_memory_mib: int = Field(default=192, strict=True, ge=16)
    allowed_sources: list[str] = Field(default_factory=lambda: ["copernicus", "local", "upload", "unknown"])
    algorithms: dict[str, list[str]]
    models: dict[str, list[str]] = Field(default_factory=dict)

    @field_validator("allowed_sources")
    @classmethod
    def check_sources(cls, sources):
        if not set(sources) <= {"copernicus", "local", "upload", "unknown"}:
            raise ValueError("Unknown forecast source")
        return sources

    @field_validator("algorithms", "models")
    @classmethod
    def registered_methods(cls, methods, info):
        registry = MODELS if info.field_name == "models" else ALGORITHMS
        for dataset, names in methods.items():
            if dataset not in FIELD_TYPES or len(names) != len(set(names)) or not set(names) <= registry.keys():
                raise ValueError("Expected registered datasets and unique forecast methods")
        return methods


class Settings(ConfigSection):
    server: ServerSettings
    cache: CacheSettings
    upload: UploadSettings
    database: DatabaseSettings
    assistant: AssistantSettings
    copernicus: CopernicusSettings
    forecasting: ForecastSettings


class ConfigError(ValueError):
    """Configuration error safe to show in diagnostic responses."""


def _settings_values(document: dict, defaults: dict):
    """Select template fields for validation, retaining local values at leaves."""
    values = {}
    missing = False
    for key, default in defaults.items():
        value = document.get(key)
        if key not in document or (isinstance(default, dict) and value is None):
            values[key] = default
            missing = True
        elif isinstance(default, dict) and isinstance(value, dict):
            values[key], nested_missing = _settings_values(value, default)
            missing |= nested_missing
        else:
            values[key] = value
    return values, missing


def _last_token_end(node):
    if isinstance(node, yaml.MappingNode) and node.value and not node.flow_style:
        return _last_token_end(node.value[-1][1])
    if isinstance(node, yaml.SequenceNode) and node.value and not node.flow_style:
        return _last_token_end(node.value[-1])
    return node.end_mark.index


def _repair_text(template, defaults, document, original):
    """Edit only value spans in the template, keeping its layout and comments."""
    edits = []
    newline = "\r\n" if "\r\n" in template else "\n"

    def visit(node, base, local, local_node):
        local_nodes = {k.value: v for k, v in local_node.value} if local_node else {}
        for key_node, value_node in node.value:
            key = key_node.value
            if key not in local:
                continue
            value = local[key]
            if isinstance(base[key], dict):
                if isinstance(value, dict):
                    visit(value_node, base[key], value, local_nodes.get(key))
                continue
            if type(base[key]) is type(value) and base[key] == value:
                continue
            style = getattr(value_node, "style", None) if isinstance(value, str) else None
            if isinstance(value, str) and ("\n" in value or "\r" in value):
                style = '"'
            block_list = isinstance(value_node, yaml.SequenceNode) and not value_node.flow_style
            token = yaml.safe_dump(value, allow_unicode=True, default_flow_style=not block_list,
                                   default_style=style, width=10**9).removesuffix("\n").removesuffix("\n...")
            token = token.replace("\n", newline + " "*value_node.start_mark.column)
            edits.append((value_node.start_mark.index, _last_token_end(value_node), token))

        extras = {key: value for key, value in local.items() if key not in base}
        if extras:
            if node.flow_style:
                text = yaml.safe_dump(extras, allow_unicode=True, sort_keys=False,
                                      default_flow_style=True, width=10**9).strip()
                pos = node.end_mark.index-1
                edits.append((pos, pos, (", " if node.value else "") + text[1:-1]))
                return
            end = template.find("\n", _last_token_end(node))
            pos = len(template) if end < 0 else end+1
            extra_text = yaml.safe_dump(extras, allow_unicode=True, sort_keys=False)
            if local_node and not local_node.flow_style:
                # Preserve unrecognised keys verbatim when their YAML is self-contained.
                chunks = []
                for k, v in local_node.value:
                    if k.value in base:
                        continue
                    begin = k.start_mark.index - k.start_mark.column
                    finish = original.find("\n", _last_token_end(v))
                    chunk = original[begin:finish if finish >= 0 else len(original)]
                    chunks.extend(line[k.start_mark.column:] for line in chunk.splitlines())
                candidate = "\n".join(chunks) + "\n"
                try:
                    if yaml.safe_load(candidate) == extras:
                        extra_text = candidate
                except yaml.YAMLError:
                    pass  # Aliases referencing other sections need standalone values.
            addition = indent(extra_text, " "*node.start_mark.column).replace("\n", newline)
            edits.append((pos, pos, (newline if end < 0 else "") + addition))

    visit(yaml.compose(template), defaults, document, yaml.compose(original))
    # At equal positions, inner mapping extras were collected first.
    for start, end, replacement in sorted(reversed(edits), key=lambda edit: edit[0], reverse=True):
        template = template[:start] + replacement + template[end:]
    return template


def get_settings() -> Settings:
    try:
        template_bytes = CONFIG_TEMPLATE.read_bytes()
        template = template_bytes.decode("utf-8")
        defaults = yaml.safe_load(template)
        Settings.model_validate(defaults)
        while True:
            try:
                original = CONFIG_FILE.read_bytes()
            except FileNotFoundError:
                original = None
            document = yaml.safe_load(original.decode("utf-8-sig")) if original is not None else None
            if document is None:
                settings = Settings.model_validate(defaults)
                repaired = template_bytes
            else:
                if not isinstance(document, dict):
                    raise ConfigError("Expected a YAML mapping in config.yaml.")
                values, changed = _settings_values(document, defaults)
                settings = Settings.model_validate(values)
                if not changed:
                    return settings
                repaired = _repair_text(template, defaults, document, original.decode("utf-8-sig")).encode("utf-8")
                # Refuse to publish a document if its rendered values do not round-trip.
                rendered = yaml.safe_load(repaired)
                if _settings_values(rendered, defaults) != (values, False):
                    raise ConfigError("Could not preserve config.yaml values during repair.")

            with NamedTemporaryFile(dir=CONFIG_FILE.parent, delete=False) as output:
                staging = Path(output.name)
            try:
                staging.write_bytes(repaired)
                if original is None:
                    # Publish only if another process hasn't created the file first.
                    try:
                        if os.name == "nt":
                            staging.rename(CONFIG_FILE)  # Windows rename refuses an existing target.
                        else:
                            os.link(staging, CONFIG_FILE)
                    except FileExistsError:
                        continue
                else:
                    if CONFIG_FILE.read_bytes() != original:
                        continue
                    staging.chmod(CONFIG_FILE.stat().st_mode)
                    staging.replace(CONFIG_FILE)
                return settings
            finally:
                staging.unlink(missing_ok=True)
    except (OSError, UnicodeError, yaml.YAMLError, ValidationError):
        raise ConfigError("Check config.yaml against server/config.example.yaml.") from None


def startup_settings() -> Settings:
    return get_settings()
