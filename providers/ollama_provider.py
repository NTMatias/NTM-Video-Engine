from __future__ import annotations

import logging
from typing import Any

import requests

from core.cache import DiskCache, sha256_json
from core.config import EngineConfig
from providers.base import AIProvider, extract_json_object

logger = logging.getLogger("ntm_engine.providers.ollama")


class OllamaProvider(AIProvider):
    """Local Ollama provider with fast health probe and structured JSON output."""

    name = "ollama"

    def __init__(self, cfg: EngineConfig) -> None:
        self.cfg = cfg
        pcfg = cfg.raw.get("providers", {})
        self.base_url = str(pcfg.get("ollama_url", "http://127.0.0.1:11434")).rstrip("/")
        self.preferred_model = str(pcfg.get("ollama_model", "qwen2.5:7b"))
        self.probe_timeout_s = 1.5
        self.generate_timeout_s = 60.0
        self.cache = DiskCache(cfg.cache_dir, "ollama")
        self._resolved_model: str | None = None

    def _probe_models(self) -> list[str]:
        try:
            resp = requests.get(f"{self.base_url}/api/tags", timeout=self.probe_timeout_s)
            if resp.status_code != 200:
                return []
            payload = resp.json()
            models = payload.get("models", []) if isinstance(payload, dict) else []
            names: list[str] = []
            for item in models:
                if isinstance(item, dict):
                    name = str(item.get("name") or item.get("model") or "").strip()
                    if name:
                        names.append(name)
            return names
        except Exception:
            return []

    def _select_model(self, available: list[str]) -> str | None:
        if not available:
            return None
        if self.preferred_model in available:
            return self.preferred_model
        # Match base model name if tag differs (e.g. "qwen2.5:7b" vs "qwen2.5:latest")
        pref_base = self.preferred_model.split(":", 1)[0]
        for name in available:
            if name.split(":", 1)[0] == pref_base:
                return name
        return available[0]

    def is_available(self) -> bool:
        models = self._probe_models()
        selected = self._select_model(models)
        self._resolved_model = selected
        return selected is not None

    def generate_json(
        self,
        prompt: str,
        schema_hint: str,
        system_prompt: str = "",
    ) -> dict[str, Any] | None:
        model = self._resolved_model
        if not model:
            if not self.is_available():
                return None
            model = self._resolved_model
        if not model:
            return None

        cache_key = sha256_json(
            {
                "provider": self.name,
                "model": model,
                "system_prompt": system_prompt,
                "schema_hint": schema_hint,
                "prompt": prompt,
            }
        )
        cached = self.cache.get(cache_key)
        if isinstance(cached, dict):
            logger.info("Ollama cache hit (%s).", model)
            return cached

        composed_prompt = (
            f"{prompt}\n\n"
            "Responde ÚNICAMENTE con un objeto JSON válido que siga este esquema:\n"
            f"{schema_hint}"
        )

        body: dict[str, Any] = {
            "model": model,
            "prompt": composed_prompt,
            "format": "json",
            "stream": False,
            "options": {"temperature": 0.45},
        }
        if system_prompt:
            body["system"] = system_prompt

        try:
            resp = requests.post(
                f"{self.base_url}/api/generate",
                json=body,
                timeout=self.generate_timeout_s,
            )
            if resp.status_code != 200:
                logger.warning("Ollama devolvió HTTP %d; activando fallback.", resp.status_code)
                return None
            payload = resp.json()
            raw_text = str(payload.get("response", "")) if isinstance(payload, dict) else ""
            parsed = extract_json_object(raw_text)
            if not isinstance(parsed, dict):
                logger.warning("Ollama devolvió JSON inválido; activando fallback.")
                return None
            self.cache.set(cache_key, parsed)
            logger.info("Ollama respondió correctamente (%s).", model)
            return parsed
        except Exception as exc:
            logger.warning("Ollama falló (%s); activando fallback.", type(exc).__name__)
            return None
