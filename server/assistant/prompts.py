"""Load editable model instructions separately from executable tool definitions."""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from pathlib import Path

import yaml

from server.assistant.tools import REGISTRY

PROMPT_FILE = Path(__file__).with_name("prompts.yaml")


class PromptError(Exception):
    """The assistant's text resources are missing or incomplete."""


@dataclass(frozen=True)
class Prompts:
    system: str
    map_context: str
    retry: str
    tools: list[dict]

    def system_message(self):
        return self.system.replace("{{utc_date}}", datetime.now(UTC).date().isoformat())


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Expected non-empty prompt text")
    return value.strip()


@cache
def load() -> Prompts:
    """Load on first assistant use. Configuration errors must not disable the map."""
    try:
        data = yaml.safe_load(PROMPT_FILE.read_text(encoding="utf-8"))
        system = _text(data["system"])
        if "{{utc_date}}" not in system:
            raise ValueError("Missing UTC date placeholder")
        specs = []
        for name, tool in REGISTRY.items():
            schema = tool.schema
            labels = data["tools"][name]
            properties = {
                key: dict(field, description=_text(labels["parameters"][key]))
                for key, field in schema["properties"].items()
            }
            function = dict(name=name, description=_text(labels["description"]),
                            parameters=dict(schema, properties=properties))
            specs.append({"type": "function", "function": function})
        return Prompts(system, _text(data["map_context"]), _text(data["retry"]), specs)
    except (OSError, yaml.YAMLError, ValueError, TypeError, KeyError) as exc:
        logging.getLogger(__name__).error("Invalid assistant prompts.yaml (%s)", type(exc).__name__)
        raise PromptError("智能助手暂时不可用，请联系管理员。") from None
