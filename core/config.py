from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ENGINE_ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ and v:
            os.environ[k] = v


@dataclass
class EngineConfig:
    root: Path = ENGINE_ROOT
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def cache_dir(self) -> Path:
        return self.root / "cache"

    @property
    def logs_dir(self) -> Path:
        return self.root / "logs"

    @property
    def projects_dir(self) -> Path:
        return self.root / "projects"

    @property
    def output_dir(self) -> Path:
        return self.root / "output"

    @property
    def assets_dir(self) -> Path:
        return self.root / "assets"

    @property
    def voices_dir(self) -> Path:
        return self.assets_dir / "voices"

    @property
    def audio_assets_dir(self) -> Path:
        return self.assets_dir / "audio"

    @property
    def screenshots_dir(self) -> Path:
        return self.assets_dir / "screenshots"

    @property
    def demos_dir(self) -> Path:
        return self.assets_dir / "demos"

    @property
    def piper_model_path(self) -> Path:
        rel = self.raw.get("voice", {}).get("piper_model", "assets/voices/es_MX-ald-medium.onnx")
        p = Path(rel)
        return p if p.is_absolute() else (self.root / p)

    @property
    def gemini_api_key(self) -> str:
        return os.environ.get("GEMINI_API_KEY", "").strip()

    @property
    def elevenlabs_api_key(self) -> str:
        return os.environ.get("ELEVENLABS_API_KEY", "").strip()

    @property
    def elevenlabs_voice_id(self) -> str:
        env_id = os.environ.get("ELEVENLABS_VOICE_ID", "").strip()
        if env_id:
            return env_id
        return str(self.raw.get("voice", {}).get("elevenlabs_voice_id", "pNInz6obpgDQGcFmaJgB")).strip()

    @property
    def fish_audio_api_key(self) -> str:
        return os.environ.get("FISH_AUDIO_API_KEY", "").strip()

    @property
    def apps(self) -> dict[str, dict[str, str]]:
        return self.raw.get("apps", {})

    @property
    def fps(self) -> int:
        return int(self.raw.get("fps", 30))

    @property
    def transition_duration_s(self) -> float:
        return float(self.raw.get("transition_duration_s", 0.35))

    @property
    def max_qc_retries(self) -> int:
        return int(self.raw.get("max_qc_retries", 2))

    def ensure_dirs(self) -> None:
        for d in (
            self.cache_dir,
            self.logs_dir,
            self.projects_dir,
            self.output_dir,
            self.voices_dir,
            self.audio_assets_dir / "sfx",
            self.screenshots_dir,
        ):
            d.mkdir(parents=True, exist_ok=True)


def load_config(config_path: Path | None = None) -> EngineConfig:
    root = ENGINE_ROOT
    _load_dotenv(root / "config" / "secrets.env")
    path = config_path or (root / "config" / "settings.json")
    raw: dict[str, Any] = {}
    if path.is_file():
        raw = json.loads(path.read_text(encoding="utf-8"))
    cfg = EngineConfig(root=root, raw=raw)
    cfg.ensure_dirs()
    return cfg
