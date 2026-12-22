from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from core.config import EngineConfig

FORBIDDEN_EXAGGERATIONS: list[str] = [
    "+200% fps",
    "+100% fps",
    "duplica tus fps",
    "duplica tu rendimiento",
    "fps mágicos",
    "mágico",
    "milagroso",
    "reemplaza por completo a premiere",
    "reemplaza por completo a obs",
    "100% automático sin ffmpeg",
    "pc vieja como nueva",
    "garantizado al 100%",
    "sin ningún requisito",
]


@dataclass
class AppTruth:
    key: str
    name: str
    version: str
    github_url: str
    repo_path: str
    license: str
    accent_hex: str
    secondary_hex: str
    tagline: str
    verified_facts: list[str] = field(default_factory=list)
    limits: list[str] = field(default_factory=list)
    metrics: dict[str, int | str] = field(default_factory=dict)
    code_snippets: list[str] = field(default_factory=list)
    screenshots: list[str] = field(default_factory=list)


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore") if path.is_file() else ""


def _parse_cargo_version(cargo_toml: str) -> str:
    m = re.search(r'^\s*version\s*=\s*"([^"]+)"', cargo_toml, re.MULTILINE)
    return m.group(1) if m else "0.0.0"


def _find_screenshots(screenshots_dir: Path, app_key: str) -> list[str]:
    folder = screenshots_dir / app_key
    if not folder.is_dir():
        return []
    return sorted(
        str(p)
        for p in folder.iterdir()
        if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg"}
    )


def _load_safetune_truth(cfg: EngineConfig, info: dict[str, str]) -> AppTruth:
    repo = Path(info["repo_path"])
    cargo = _read_text(repo / "Cargo.toml")
    tweaks_rs = _read_text(repo / "src" / "tweaks.rs")
    rec_rs = _read_text(repo / "src" / "recommended.rs")
    tweak_ids = re.findall(r'id:\s*"([^"]+)"', tweaks_rs)
    winget_ids = re.findall(r'winget_id:\s*"([^"]+)"', rec_rs)
    tweak_count = len(tweak_ids) or 38
    winget_count = len(winget_ids) or 12

    snippets = [
        f'version = "{_parse_cargo_version(cargo)}"  // Rust + iced 0.13 (wgpu)',
        f"// src/tweaks.rs — {tweak_count} tweaks HKCU reversibles",
        r'HKCU\Control Panel\Desktop\MenuShowDelay = "0"',
        r'HKCU\...\TaskbarDeveloperSettings\TaskbarEndTask = 1',
        f"// src/recommended.rs — {winget_count} apps via winget",
    ]

    return AppTruth(
        key="safetune",
        name="SafeTune",
        version=_parse_cargo_version(cargo),
        github_url=info["github_url"],
        repo_path=str(repo),
        license="MIT",
        accent_hex=info.get("accent_hex", "#10B981"),
        secondary_hex=info.get("secondary_hex", "#22C55E"),
        tagline="Optimizador reversible de Windows escrito en Rust",
        verified_facts=[
            f"SafeTune v{_parse_cargo_version(cargo)} está escrito en Rust con interfaz iced 0.13 y licencia MIT.",
            f"Incluye {tweak_count} tweaks auditables y reversibles en HKCU organizados en 5 categorías.",
            "Ofrece simulación Dry-Run antes de escribir en el registro y guarda snapshots JSON para revertir en un clic.",
            "Incluye 5 perfiles curados: Anti-IA y Privacidad, PC Modesta, Gaming Seguro, Power User Pro y Ultra Clean.",
            "Maneja privilegios de forma segura: solo 2 tweaks de políticas requieren Admin y se omiten en Modo Estándar.",
            "Incorpora Herramientas Pro: reiniciar explorer.exe, limpiar %TEMP%, vaciar caché DNS y cambiar planes de energía.",
            f"Integra una pestaña de Apps Recomendadas con {winget_count} utilidades ligeras instalables vía winget en un clic.",
            "Tiene gestor de programas de inicio reversible y lista blanca segura de bloatware Appx.",
        ],
        limits=[
            "No modifica drivers de kernel, BIOS ni servicios críticos de Windows.",
            "No promete duplicar FPS; mejora la respuesta de interfaz, privacidad y control de procesos en segundo plano.",
            "Los 2 tweaks de políticas de Recall AI y Copilot requieren ejecutar como Administrador.",
        ],
        metrics={"tweaks": tweak_count, "profiles": 5, "winget_apps": winget_count, "license": "MIT"},
        code_snippets=snippets,
        screenshots=_find_screenshots(cfg.screenshots_dir, "safetune"),
    )


def _load_streamlite_truth(cfg: EngineConfig, info: dict[str, str]) -> AppTruth:
    repo = Path(info["repo_path"])
    cargo = _read_text(repo / "Cargo.toml")
    version = _parse_cargo_version(cargo)

    snippets = [
        f'version = "{version}"  // Rust + iced 0.13 + FFmpeg',
        "// Vista previa real Win32 GDI + VU meter Core Audio",
        "ffmpeg -rtbufsize 100M -audio_buffer_size 50 -f dshow",
        "// Sondeo real 1 frame: h264_qsv / nvenc / amf / x264",
        "// Salida simultanea: tee muxer (MKV/MP4 + RTMP)",
    ]

    return AppTruth(
        key="streamlite",
        name="StreamLite",
        version=version,
        github_url=info["github_url"],
        repo_path=str(repo),
        license="MIT",
        accent_hex=info.get("accent_hex", "#FAFAFA"),
        secondary_hex=info.get("secondary_hex", "#EF4444"),
        tagline="Grabador de pantalla y streaming minimalista estilo OBS en Rust",
        verified_facts=[
            f"StreamLite v{version} está escrito en Rust con interfaz iced 0.13 y motor FFmpeg.",
            "Tiene un diseño minimalista estilo OBS con Escenas, Fuentes, vista previa en vivo 16:9, Mezclador de audio y Controles.",
            "La vista previa en vivo real usa Win32 GDI y puede desactivarse para ahorrar recursos mientras juegas.",
            "Su mezclador de audio muestra medidores VU reales de Windows Core Audio con escala -60 a 0 dB, Mute y ganancia 0% a 200%.",
            "Realiza sondeo real de 1 frame para detectar aceleración GPU operativa (Intel QSV, NVENC o AMF) antes de usar CPU x264 CRF.",
            "Usa captura DXGI (ddagrab) con cambio automático a GDI optimizado si Desktop Duplication no está disponible.",
            "Permite grabar en MKV seguro ante cortes o MP4, transmitir por RTMP (Twitch, YouTube, Kick) o hacer ambos a la vez con tee muxer.",
            "Incluye captura instantánea de pantalla en PNG y 4 presets hasta Nativo 60 FPS.",
        ],
        limits=[
            "Requiere FFmpeg instalado y disponible en el PATH de Windows.",
            "No sustituye plugins avanzados de OBS como VST, cámara virtual ni capas con croma.",
            "El audio de escritorio se mide en vivo por Core Audio; la pista grabada usa el dispositivo DirectShow seleccionado.",
        ],
        metrics={"fps_presets": 4, "modes": 3, "license": "MIT", "db_range": "-60 a 0 dB"},
        code_snippets=snippets,
        screenshots=_find_screenshots(cfg.screenshots_dir, "streamlite"),
    )


def _load_clipcut_truth(cfg: EngineConfig, info: dict[str, str]) -> AppTruth:
    repo = Path(info["repo_path"])
    cargo = _read_text(repo / "Cargo.toml")
    version = _parse_cargo_version(cargo)

    snippets = [
        f'version = "{version}"  // Rust + iced 0.13 + FFmpeg',
        "// Recorte sin perdida exacto: -ss <inicio> -t <duracion> -c copy",
        "// Objetivo Discord: <10 MB con calculo de bitrate + escala",
        "// Vertical Shorts: crop=ih*9/16:ih:(iw-ih*9/16)/2:0",
        "// Velocidad: 0.5x | 1x | 1.5x | 2x  ·  Volumen: 50%-200%",
    ]

    return AppTruth(
        key="clipcut",
        name="ClipCut",
        version=version,
        github_url=info["github_url"],
        repo_path=str(repo),
        license="MIT",
        accent_hex=info.get("accent_hex", "#E4E4E7"),
        secondary_hex=info.get("secondary_hex", "#22C55E"),
        tagline="Recorte sin pérdida, compresor Discord 10 MB y clips 9:16 en Rust",
        verified_facts=[
            f"ClipCut v{version} está escrito en Rust con interfaz iced 0.13 y FFmpeg local.",
            "Realiza recortes sin pérdida (-c copy) con duración exacta usando -ss y -t, sin subir archivos a internet.",
            "Incluye compresión inteligente por tamaño objetivo para Discord (<10 MB), WhatsApp (<25 MB) y tamaño personalizado en MB.",
            "Calcula automáticamente el bitrate de video y audio y reescala la resolución cuando el clip es largo.",
            "Permite recorte automático vertical 9:16 (TikTok, Shorts, Reels) y cuadrado 1:1 en modos recodificados.",
            "Controla velocidad (0.5x, 1x, 1.5x, 2x), volumen (50% a 200%), quitar audio para dar 100% de bitrate al video y límite de 30 FPS.",
            "Exporta también solo audio (MP3 192 kbps / Opus 96 kbps) y GIF optimizado con paleta adaptativa.",
            "Muestra vista previa real del fotograma (Inicio, Mitad, Fin) y línea de tiempo interactiva con detección real de GPU.",
        ],
        limits=[
            "Requiere FFmpeg y FFprobe instalados en el PATH de Windows.",
            "No es un editor multipista con capas, transiciones ni subtítulos integrados.",
            "En modo Lossless (-c copy) no se aplican filtros de recorte 9:16, velocidad ni volumen.",
        ],
        metrics={"modes": 7, "discord_mb": "<10 MB", "vertical": "9:16", "license": "MIT"},
        code_snippets=snippets,
        screenshots=_find_screenshots(cfg.screenshots_dir, "clipcut"),
    )


def load_truth_base(cfg: EngineConfig) -> dict[str, AppTruth]:
    apps = cfg.apps
    return {
        "safetune": _load_safetune_truth(cfg, apps["safetune"]),
        "streamlite": _load_streamlite_truth(cfg, apps["streamlite"]),
        "clipcut": _load_clipcut_truth(cfg, apps["clipcut"]),
    }


def find_forbidden_claims(text: str) -> list[str]:
    low = text.lower()
    return [phrase for phrase in FORBIDDEN_EXAGGERATIONS if phrase in low]
