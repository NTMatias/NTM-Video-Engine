from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_json(data: Any) -> str:
    payload = json.dumps(data, sort_keys=True, ensure_ascii=False)
    return sha256_text(payload)


class DiskCache:
    """Lightweight SHA-256 JSON cache with optional TTL."""

    def __init__(self, cache_dir: Path, namespace: str) -> None:
        self.base = cache_dir / namespace
        self.base.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        digest = sha256_text(key) if len(key) != 64 else key
        return self.base / f"{digest}.json"

    def get(self, key: str, ttl_s: float | None = None) -> Any | None:
        p = self._path(key)
        if not p.is_file():
            return None
        try:
            payload = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None
        if ttl_s is not None:
            ts = float(payload.get("_ts", 0.0))
            if time.time() - ts > ttl_s:
                return None
        return payload.get("value")

    def set(self, key: str, value: Any) -> None:
        p = self._path(key)
        payload = {"_ts": time.time(), "value": value}
        p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


class QuotaLedger:
    """Tracks API requests per minute/day to protect free-tier quotas."""

    def __init__(self, cache_dir: Path) -> None:
        self.path = cache_dir / "quota.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _load(self) -> dict[str, list[float]]:
        if not self.path.is_file():
            return {}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _save(self, data: dict[str, list[float]]) -> None:
        self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def can_call(self, provider: str, rpm_limit: int, rpd_limit: int) -> bool:
        now = time.time()
        events = self._load().get(provider, [])
        last_min = [t for t in events if now - t < 60.0]
        last_day = [t for t in events if now - t < 86400.0]
        return len(last_min) < rpm_limit and len(last_day) < rpd_limit

    def record(self, provider: str) -> None:
        now = time.time()
        data = self._load()
        events = [t for t in data.get(provider, []) if now - t < 86400.0]
        events.append(now)
        data[provider] = events
        self._save(data)

    def summary(self, provider: str) -> dict[str, int]:
        now = time.time()
        events = self._load().get(provider, [])
        return {
            "last_minute": sum(1 for t in events if now - t < 60.0),
            "last_24h": sum(1 for t in events if now - t < 86400.0),
        }


class IdeaHistory:
    """Stores recently used idea slugs to prevent repetitive content."""

    def __init__(self, cache_dir: Path) -> None:
        self.path = cache_dir / "idea_history.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def load(self) -> list[dict[str, str]]:
        if not self.path.is_file():
            return []
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return []

    def used_slugs(self, recent_limit: int = 20) -> list[str]:
        return [item["slug"] for item in self.load()[-recent_limit:] if "slug" in item]

    def used_themes(self, recent_limit: int = 6) -> list[str]:
        return [item["theme"] for item in self.load()[-recent_limit:] if item.get("theme")]

    def used_archetypes(self, recent_limit: int = 6) -> list[str]:
        return [item["archetype"] for item in self.load()[-recent_limit:] if item.get("archetype")]

    def used_voices(self, recent_limit: int = 4) -> list[str]:
        return [item["voice"] for item in self.load()[-recent_limit:] if item.get("voice")]

    def record(
        self,
        slug: str,
        app_key: str,
        title: str,
        theme: str = "",
        archetype: str = "",
        voice: str = "",
    ) -> None:
        items = self.load()
        items.append(
            {
                "slug": slug,
                "app_key": app_key,
                "title": title,
                "theme": theme,
                "archetype": archetype,
                "voice": voice,
                "used_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        self.path.write_text(json.dumps(items[-100:], ensure_ascii=False, indent=2), encoding="utf-8")
