from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from html import unescape
from typing import Any

import requests

from core.cache import DiskCache, sha256_text
from core.config import EngineConfig
from core.models import TrendItem

logger = logging.getLogger("ntm_engine.research.trends")

USER_AGENT = "NTM-Video-Engine/1.0"
HN_RSS_URL = "https://hnrss.org/frontpage?count=12"
REDDIT_SUBS = ("Windows11", "pcgaming", "rust")
GITHUB_REPOS = ("safetune", "streamlite", "clipcut")

_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(text: str) -> str:
    return " ".join(_TAG_RE.sub(" ", unescape(text or "")).split())


def _extract_tags(text: str) -> list[str]:
    low = text.lower()
    vocab = (
        "windows",
        "rust",
        "ffmpeg",
        "obs",
        "stream",
        "streaming",
        "discord",
        "gaming",
        "video",
        "clip",
        "audio",
        "privacy",
        "winget",
        "gpu",
        "nvenc",
        "open source",
        "shorts",
        "tiktok",
        "taskbar",
        "explorer",
    )
    return [kw for kw in vocab if kw in low]


def _fetch_hn_rss(timeout_s: float) -> list[TrendItem]:
    items: list[TrendItem] = []
    try:
        resp = requests.get(
            HN_RSS_URL,
            headers={"User-Agent": USER_AGENT},
            timeout=timeout_s,
        )
        if resp.status_code != 200:
            return items
        root = ET.fromstring(resp.content)
        for idx, entry in enumerate(root.findall(".//item")[:12], start=1):
            title = (entry.findtext("title") or "").strip()
            link = (entry.findtext("link") or "").strip()
            desc = _strip_html(entry.findtext("description") or "")[:240]
            if not title or not link:
                continue
            items.append(
                TrendItem(
                    id=f"hn_{sha256_text(link)[:10]}_{idx}",
                    title=title,
                    source="hackernews_rss",
                    url=link,
                    summary=desc,
                    category="tech",
                    tags=_extract_tags(f"{title} {desc}"),
                )
            )
    except Exception as exc:
        logger.debug("HN RSS no disponible (%s).", type(exc).__name__)
    return items


def _fetch_reddit_sub(sub: str, timeout_s: float) -> list[TrendItem]:
    items: list[TrendItem] = []
    url = f"https://www.reddit.com/r/{sub}/hot.json?limit=8"
    try:
        resp = requests.get(
            url,
            headers={"User-Agent": USER_AGENT},
            timeout=timeout_s,
        )
        if resp.status_code in (403, 429) or resp.status_code != 200:
            logger.debug("Reddit r/%s devolvió HTTP %d; se omite silenciosamente.", sub, resp.status_code)
            return items
        payload = resp.json()
        children = payload.get("data", {}).get("children", []) if isinstance(payload, dict) else []
        for idx, child in enumerate(children, start=1):
            data = child.get("data", {}) if isinstance(child, dict) else {}
            if data.get("stickied"):
                continue
            title = str(data.get("title") or "").strip()
            permalink = str(data.get("permalink") or "").strip()
            selftext = _strip_html(str(data.get("selftext") or ""))[:220]
            if not title:
                continue
            full_url = f"https://www.reddit.com{permalink}" if permalink else url
            items.append(
                TrendItem(
                    id=f"reddit_{sub.lower()}_{sha256_text(full_url)[:8]}_{idx}",
                    title=title,
                    source=f"reddit_r_{sub.lower()}",
                    url=full_url,
                    summary=selftext,
                    category=sub.lower(),
                    tags=_extract_tags(f"{sub} {title} {selftext}"),
                )
            )
    except Exception as exc:
        logger.debug("Reddit r/%s no disponible (%s).", sub, type(exc).__name__)
    return items


def _fetch_github_repo(repo_name: str, timeout_s: float) -> list[TrendItem]:
    items: list[TrendItem] = []
    api_url = f"https://api.github.com/repos/NTMatias/{repo_name}"
    try:
        resp = requests.get(
            api_url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/vnd.github+json",
            },
            timeout=timeout_s,
        )
        if resp.status_code in (403, 404, 429) or resp.status_code != 200:
            return items
        data = resp.json()
        if not isinstance(data, dict):
            return items
        desc = str(data.get("description") or "").strip()
        html_url = str(data.get("html_url") or f"https://github.com/NTMatias/{repo_name}")
        pushed_at = str(data.get("pushed_at") or "").strip()
        summary = desc or f"Repositorio público {repo_name} de NTMatias."
        if pushed_at:
            summary = f"{summary} Última actualización: {pushed_at[:10]}."
        items.append(
            TrendItem(
                id=f"gh_{repo_name}",
                title=f"GitHub: NTMatias/{repo_name}",
                source="github_api",
                url=html_url,
                summary=summary,
                category="own_repo",
                tags=_extract_tags(f"{repo_name} {summary} rust open source"),
            )
        )
    except Exception as exc:
        logger.debug("GitHub API para %s no disponible (%s).", repo_name, type(exc).__name__)
    return items


def _evergreen_fallback(cfg: EngineConfig) -> list[TrendItem]:
    """Verified local evergreen topics when offline. Never invents popularity counts."""
    apps = cfg.apps
    st_url = apps.get("safetune", {}).get("github_url", "https://github.com/NTMatias/safetune")
    sl_url = apps.get("streamlite", {}).get("github_url", "https://github.com/NTMatias/streamlite")
    cc_url = apps.get("clipcut", {}).get("github_url", "https://github.com/NTMatias/clipcut")

    return [
        TrendItem(
            id="evergreen_windows_taskbar",
            title="Configuraciones reversibles de Windows 11 en HKCU (TaskbarEndTask y MenuShowDelay)",
            source="evergreen_local",
            url=st_url,
            summary="Tema recurrente: mejorar la respuesta de interfaz y privacidad en Windows sin tocar drivers ni BIOS.",
            category="windows",
            tags=["windows", "taskbar", "explorer", "privacy", "winget"],
        ),
        TrendItem(
            id="evergreen_ffmpeg_streaming",
            title="Grabación y streaming ligero en Windows con FFmpeg, Core Audio y aceleración GPU",
            source="evergreen_local",
            url=sl_url,
            summary="Tema recurrente: flujos de captura simples con DXGI, tee muxer y ajuste de buffer DirectShow.",
            category="streaming",
            tags=["ffmpeg", "obs", "stream", "audio", "gpu", "nvenc", "rust"],
        ),
        TrendItem(
            id="evergreen_discord_clips",
            title="Compresión local de clips para Discord (<10 MB) y recorte vertical 9:16",
            source="evergreen_local",
            url=cc_url,
            summary="Tema recurrente: compartir clips de gaming sin subir archivos a webs externas con anuncios.",
            category="video",
            tags=["discord", "clip", "video", "ffmpeg", "gaming", "shorts", "tiktok"],
        ),
        TrendItem(
            id="evergreen_rust_desktop",
            title="Utilidades de escritorio pequeñas en Rust + iced 0.13",
            source="evergreen_local",
            url="https://github.com/NTMatias",
            summary="Tema recurrente: aplicaciones nativas enfocadas y de código abierto bajo licencia MIT.",
            category="rust",
            tags=["rust", "open source", "windows"],
        ),
    ]


def fetch_trends(cfg: EngineConfig, force_refresh: bool = False) -> list[TrendItem]:
    """Fetch public tech trends with 12h DiskCache and silent offline fallback."""
    tcfg = cfg.raw.get("trends", {})
    if not tcfg.get("enabled", True):
        return _evergreen_fallback(cfg)

    ttl_hours = float(tcfg.get("cache_ttl_hours", 12))
    ttl_s = ttl_hours * 3600.0
    timeout_s = float(tcfg.get("timeout_s", 6))

    cache = DiskCache(cfg.cache_dir, "trends")
    cache_key = "public_trends_v1"

    if not force_refresh:
        cached = cache.get(cache_key, ttl_s=ttl_s)
        if isinstance(cached, list) and cached:
            try:
                return [TrendItem.model_validate(item) for item in cached]
            except Exception:
                pass

    collected: list[TrendItem] = []
    collected.extend(_fetch_hn_rss(timeout_s))
    for sub in REDDIT_SUBS:
        collected.extend(_fetch_reddit_sub(sub, timeout_s))
    for repo in GITHUB_REPOS:
        collected.extend(_fetch_github_repo(repo, timeout_s))

    if not collected:
        logger.info("Sin conexión o fuentes externas vacías; usando temas evergreen locales.")
        return _evergreen_fallback(cfg)

    # Deduplicate by URL preserving order
    seen_urls: set[str] = set()
    unique: list[TrendItem] = []
    for item in collected:
        if item.url in seen_urls:
            continue
        seen_urls.add(item.url)
        unique.append(item)

    cache.set(cache_key, [item.model_dump(mode="json") for item in unique])
    logger.info("Tendencias actualizadas: %d elementos guardados en caché (%.0fh).", len(unique), ttl_hours)
    return unique
