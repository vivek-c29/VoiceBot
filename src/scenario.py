"""Scenario loader: reads a scenario's YAML config and system prompt.

Scenarios live in ``config/scenarios/<name>.yaml`` with the matching prompt in
``config/prompts/<name>_system_prompt.txt``. Prompts use ``$placeholder``
fields that are filled from the YAML, so facts live in one place.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from string import Template
from typing import Any

import yaml

from config.settings import CONFIG_DIR

REQUIRED_SECTIONS = ("company", "bot", "greeting", "voice", "stt", "turn")


class ScenarioError(ValueError):
    """Raised when a scenario file is missing or incomplete."""


@dataclass(frozen=True)
class Scenario:
    """A loaded scenario: its parsed config and fully rendered system prompt."""

    name: str
    config: dict[str, Any]
    system_prompt: str

    def greeting(self, language: str = "en") -> str:
        """Return the greeting for ``language`` ("en" or "hi"), falling back to English."""
        greetings = self.config["greeting"]
        return " ".join(str(greetings.get(language) or greetings["en"]).split())


def _join(items: list[str]) -> str:
    """Join a list of facts into one prompt-friendly line."""
    return "; ".join(str(item).strip() for item in items)


def load_scenario(name: str, config_dir: Path | None = None) -> Scenario:
    """Load and validate scenario ``name``.

    Raises:
        ScenarioError: if a file is missing, a section is absent, or the
            prompt references a field the config does not provide.
    """
    base = config_dir or CONFIG_DIR
    yaml_path = base / "scenarios" / f"{name}.yaml"
    prompt_path = base / "prompts" / f"{name}_system_prompt.txt"

    for path in (yaml_path, prompt_path):
        if not path.is_file():
            raise ScenarioError(f"Scenario {name!r} is missing file: {path}")

    config = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
    missing = [section for section in REQUIRED_SECTIONS if section not in config]
    if missing:
        raise ScenarioError(f"{yaml_path.name} is missing sections: {', '.join(missing)}")

    company = config["company"]
    fields = {
        "bot_name": config["bot"]["name"],
        "company_name": company["name"],
        "company_name_hi": company.get("name_hi", company["name"]),
        "product": company["product"],
        "description": " ".join(str(company["description"]).split()),
        "use_cases": _join(config.get("use_cases", [])),
        "integrations": _join(config.get("integrations", [])),
        "docs_url": config.get("resources", {}).get("docs_url", ""),
        "sales_email": config.get("resources", {}).get("sales_email", ""),
    }
    try:
        prompt = Template(prompt_path.read_text(encoding="utf-8")).substitute(fields)
    except KeyError as exc:
        raise ScenarioError(f"{prompt_path.name} uses unknown field {exc}") from exc

    return Scenario(name=name, config=config, system_prompt=prompt.strip())
