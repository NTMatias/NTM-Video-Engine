from __future__ import annotations

import logging
from typing import Any

from core.cache import DiskCache, QuotaLedger, sha256_json
from core.config import EngineConfig
from core.logger import redact_secrets
from providers.base import AIProvider, extract_json_object

logger = logging.getLogger("ntm_engine.providers.gemini")


class GeminiProvider(AIProvider):
    """Optional Gemini provider using google-genai with quota limits and SHA-256 caching."""

    name = "gemini"

    def __init__(self, cfg: EngineConfig) -> None:
        self.cfg = cfg
        pcfg = cfg.raw.get("providers", {})
        self.model = str(pcfg.get("gemini_model", "gemini-2.5-flash"))
        self.rpm_limit = int(pcfg.get("gemini_rpm_limit", 8))
        self.rpd_limit = int(pcfg.get("gemini_rpd_limit", 80))
        self.cache = DiskCache(cfg.cache_dir, "gemini")
        self.quota = QuotaLedger(cfg.cache_dir)

    def _has_sdk(self) -> bool:
        try:
            import google.genai  # noqa: F401

            return True
        except Exception:
            return False

    def is_available(self) -> bool:
        if not self.cfg.gemini_api_key:
            return False
        if not self._has_sdk():
            logger.debug("Gemini SDK (google-genai) no disponible; se omite proveedor.")
            return False
        return True

    def generate_json(
        self,
        prompt: str,
        schema_hint: str,
        system_prompt: str = "",
    ) -> dict[str, Any] | None:
        if not self.is_available():
            return None

        cache_key = sha256_json(
            {
                "provider": self.name,
                "model": self.model,
                "system_prompt": system_prompt,
                "schema_hint": schema_hint,
                "prompt": prompt,
            }
        )
        cached = self.cache.get(cache_key)
        if isinstance(cached, dict):
            logger.info("Gemini cache hit (%s).", self.model)
            return cached

        if not self.quota.can_call(self.name, self.rpm_limit, self.rpd_limit):
            summary = self.quota.summary(self.name)
            logger.warning(
                "Gemini cuota alcanzada (min=%d/%d, día=%d/%d); activando fallback.",
                summary["last_minute"],
                self.rpm_limit,
                summary["last_24h"],
                self.rpd_limit,
            )
            return None

        composed_prompt = (
            f"{prompt}\n\n"
            "Devuelve ÚNICAMENTE un objeto JSON válido que siga exactamente este esquema:\n"
            f"{schema_hint}"
        )

        # Record quota attempt before calling to respect rate limits strictly.
        self.quota.record(self.name)
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=self.cfg.gemini_api_key)
            config_kwargs: dict[str, Any] = {
                "response_mime_type": "application/json",
                "temperature": 0.45,
            }
            if system_prompt:
                config_kwargs["system_instruction"] = system_prompt

            response = client.models.generate_content(
                model=self.model,
                contents=composed_prompt,
                config=types.GenerateContentConfig(**config_kwargs),
            )
            raw_text = getattr(response, "text", "") or ""
            parsed = extract_json_object(raw_text)
            if not isinstance(parsed, dict):
                logger.warning("Gemini devolvió una respuesta no parseable como JSON; activando fallback.")
                return None

            self.cache.set(cache_key, parsed)
            logger.info("Gemini respondió correctamente (%s).", self.model)
            return parsed
        except Exception as exc:
            err_msg = redact_secrets(str(exc))
            low = err_msg.lower()
            if "429" in low or "quota" in low or "resource_exhausted" in low:
                logger.warning("Gemini devolvió límite 429/cuota; activando fallback.")
            elif "timeout" in low or "timed out" in low:
                logger.warning("Gemini excedió tiempo de espera; activando fallback.")
            else:
                logger.warning("Gemini falló (%s): %s; activando fallback.", type(exc).__name__, err_msg[:200])
            return None
