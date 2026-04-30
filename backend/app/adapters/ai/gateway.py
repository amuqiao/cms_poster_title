"""Model gateway: unified image generation via LiteLLM."""
import base64
import io
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import litellm
import yaml

from app.adapters.ai.dashscope_handler import DashScopeImageLLM

_MODELS_YAML = Path(__file__).parent.parent / "models.yaml"


@dataclass
class ModelConfig:
    id: str
    vendor: str
    litellm_model: str
    display_name: str
    enabled: bool
    native_transparency: bool
    supports_edit: bool = False
    params: list[dict[str, Any]] = field(default_factory=list)


class ProviderRegistry:
    def __init__(self):
        self._models: dict[str, ModelConfig] = {}

    def load(self) -> None:
        raw = yaml.safe_load(_MODELS_YAML.read_text())
        dashscope_handler = DashScopeImageLLM()
        has_dashscope = False

        for m in raw["models"]:
            caps = m.get("capabilities", {})
            cfg = ModelConfig(
                id=m["id"],
                vendor=m["vendor"],
                litellm_model=m["litellm_model"],
                display_name=m["display_name"],
                enabled=m["enabled"],
                native_transparency=caps.get("native_transparency", False),
                supports_edit=caps.get("supports_edit", False),
                params=m.get("params", []),
            )
            self._models[cfg.id] = cfg
            if cfg.vendor == "dashscope" and cfg.enabled:
                has_dashscope = True

        if has_dashscope:
            litellm.custom_provider_map = [
                {"provider": "dashscope-image", "custom_handler": dashscope_handler}
            ]

        # Forward OPENAI_BASE_URL if set
        base_url = os.environ.get("OPENAI_BASE_URL", "")
        if base_url:
            litellm.api_base = base_url

    def get_model_config(self, model_id: str) -> ModelConfig:
        if model_id not in self._models:
            raise KeyError(f"Unknown model: {model_id}")
        return self._models[model_id]

    def list_image_models(self) -> list[ModelConfig]:
        return [m for m in self._models.values() if m.enabled]


registry = ProviderRegistry()
registry.load()


def generate_image(
    model_id: str,
    prompt: str,
    n: int = 1,
    size: str = "1024x1024",
    **extra_params,
) -> list[bytes]:
    """Call the specified model; return raw image bytes for each result."""
    cfg = registry.get_model_config(model_id)
    response = litellm.image_generation(
        model=cfg.litellm_model,
        prompt=prompt,
        n=n,
        size=size,
        **extra_params,
    )
    result = []
    for item in response.data:
        if item.b64_json:
            result.append(base64.b64decode(item.b64_json))
        elif item.url:
            import httpx
            result.append(httpx.get(item.url, timeout=60).content)
    return result


def edit_image(
    model_id: str,
    prompt: str,
    image_bytes: bytes,
    n: int = 1,
    size: str = "1024x1024",
    **extra_params,
) -> list[bytes]:
    """Edit an image via OpenAI images/edits endpoint (bypasses LiteLLM)."""
    from openai import OpenAI
    from app.core.config import settings

    client = OpenAI(api_key=settings.OPENAI_API_KEY)
    response = client.images.edit(
        model=model_id,
        image=io.BytesIO(image_bytes),
        prompt=prompt,
        n=n,
        size=size,
        **extra_params,
    )
    result = []
    for item in response.data:
        if item.b64_json:
            result.append(base64.b64decode(item.b64_json))
        elif item.url:
            import httpx
            result.append(httpx.get(item.url, timeout=60).content)
    return result
