from pathlib import Path
from typing import Any

import yaml


def _load_yaml(filename: str) -> dict:
    path = Path(__file__).parent / filename
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def get_enabled_languages() -> list[dict[str, Any]]:
    data = _load_yaml("languages.yaml")
    return [l for l in data["languages"] if l.get("enabled")]


def get_enabled_models() -> list[dict[str, Any]]:
    data = _load_yaml("models.yaml")
    return [m for m in data["models"] if m.get("enabled")]


def get_all_language_codes() -> set[str]:
    data = _load_yaml("languages.yaml")
    return {l["code"] for l in data["languages"] if l.get("enabled")}
