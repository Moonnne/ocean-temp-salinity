"""Load local configuration from the project root."""

from pathlib import Path
from typing import Annotated

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, ValidationError


CONFIG_FILE = Path(__file__).resolve().parents[1] / "config.yaml"
CONFIG_TEMPLATE = Path(__file__).with_name("config.example.yaml")


class ConfigSection(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ServerSettings(ConfigSection):
    host: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    port: int = Field(strict=True, ge=1, le=65535)


class DatabaseSettings(ConfigSection):
    host: str = ""
    port: int = Field(default=5432, strict=True, ge=1, le=65535)
    name: str = ""
    user: str = ""
    password: SecretStr = SecretStr("")


class AssistantSettings(ConfigSection):
    api_key: SecretStr = SecretStr("")


class Settings(ConfigSection):
    server: ServerSettings
    database: DatabaseSettings = Field(default_factory=DatabaseSettings)
    assistant: AssistantSettings = Field(default_factory=AssistantSettings)


class ConfigError(ValueError):
    """Configuration error safe to show in diagnostic responses."""


def get_settings() -> Settings:
    try:
        document = yaml.safe_load(CONFIG_FILE.read_text(encoding="utf-8-sig"))
        return Settings.model_validate(document)
    except (OSError, UnicodeError, yaml.YAMLError, ValidationError):
        raise ConfigError("Check config.yaml against server/config.example.yaml.") from None


def startup_settings() -> Settings:
    if not CONFIG_FILE.exists():
        template = CONFIG_TEMPLATE.read_bytes()
        try:
            with CONFIG_FILE.open("xb") as output:
                output.write(template)
        except FileExistsError:
            pass  # Another process created the local configuration first.
    return get_settings()
