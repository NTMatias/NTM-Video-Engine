from __future__ import annotations

import logging
from typing import Any

from core.config import EngineConfig
from providers.base import AIProvider
from providers.gemini_provider import GeminiProvider
from providers.local_provider import GroundedLocalProvider
from providers.ollama_provider import OllamaProvider

logger = logging.getLogger("ntm_engine.providers.manager")


class ProviderManager:
    """Orchestrates provider fallback chain: Gemini -> Ollama -> Local."""

    def __init__(self, cfg: EngineConfig) -> None:
        self.cfg = cfg
        self.gemini = GeminiProvider(cfg)
        self.ollama = OllamaProvider(cfg)
        self.local = GroundedLocalProvider()

        order = cfg.raw.get("providers", {}).get("order", ["gemini", "ollama", "local"])
        registry: dict[str, AIProvider] = {
            "gemini": self.gemini,
            "ollama": self.ollama,
            "local": self.local,
        }
        self.chain: list[AIProvider] = [registry[name] for name in order if name in registry]
        if self.local not in self.chain:
            self.chain.append(self.local)
        self.last_provider_used: str = "local"

    def status(self) -> dict[str, bool]:
        return {provider.name: provider.is_available() for provider in self.chain}

    def generate_json(
        self,
        prompt: str,
        schema_hint: str,
        system_prompt: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        """Try remote/local LLM providers in configured order and track which one succeeded."""
        for provider in self.chain:
            if provider.name == "local":
                continue
            if not provider.is_available():
                logger.debug("Proveedor %s no disponible; siguiente en cadena.", provider.name)
                continue
            result = provider.generate_json(
                prompt=prompt,
                schema_hint=schema_hint,
                system_prompt=system_prompt,
            )
            if isinstance(result, dict):
                self.last_provider_used = provider.name
                logger.info("Generación JSON completada con proveedor: %s", provider.name)
                return result, provider.name

        self.last_provider_used = "local"
        logger.info("Usando proveedor offline fundamentado: local")
        return None, "local"
