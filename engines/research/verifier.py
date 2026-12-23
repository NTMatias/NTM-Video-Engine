from __future__ import annotations

from core.models import IdeaCandidate, ResearchBrief, ResearchFact, TrendItem
from core.truth_base import FORBIDDEN_EXAGGERATIONS, AppTruth


def _trend_matches_app(trend: TrendItem, app_key: str) -> bool:
    haystack = f"{trend.title} {trend.summary} {' '.join(trend.tags)}".lower()
    if app_key == "safetune":
        keys = ("windows", "taskbar", "explorer", "privacy", "winget", "safetune", "rust", "copilot", "recall")
    elif app_key == "streamlite":
        keys = ("obs", "stream", "streaming", "audio", "gpu", "nvenc", "qsv", "ffmpeg", "streamlite", "rust")
    elif app_key == "clipcut":
        keys = ("discord", "clip", "video", "ffmpeg", "shorts", "tiktok", "reels", "clipcut", "gaming", "rust")
    else:
        keys = ("rust", "windows", "ffmpeg", "open source", "safetune", "streamlite", "clipcut")
    return any(k in haystack for k in keys)


def _source_type_for_trend(trend: TrendItem) -> str:
    if trend.source.startswith("github"):
        return "github"
    if trend.source.startswith("reddit"):
        return "reddit"
    if trend.source.startswith("evergreen"):
        return "doc"
    return "rss"


def build_research_brief(
    idea: IdeaCandidate,
    truth_base: dict[str, AppTruth],
    trends: list[TrendItem],
) -> ResearchBrief:
    """Build a strictly verified ResearchBrief from local TruthBase plus matching trends."""
    facts: list[ResearchFact] = []
    limits: list[str] = []
    primary_sources: list[str] = []

    if idea.app_key == "video_engine":
        ve_url = "https://github.com/NTMatias/NTM-Video-Engine"
        primary_sources.append(ve_url)
        ve_facts = [
            "NTM Video Engine es un motor modular en Python para Windows 10/11 bajo licencia MIT.",
            "Con un solo comando (python main.py --mode autonomous) investiga temas, genera guion, voz, efectos SFX, subtítulos y renderiza MP4 vertical/horizontal/cuadrado.",
            "Combina HyperFrames, MotionMaxxing (motion.js + GSAP) y principios de animación con renderizado determinista vía Chrome CDP y FFmpeg.",
            "Soporta voces gratuitas (Edge Multilingual V2 / Piper) y ElevenLabs con timestamps exactos y caché SHA-256.",
            "Ejecuta 10/10 comprobaciones automáticas de calidad (resolución, audio, duración, pantallas negras y Gate G5 visual).",
            "Incluye publicador oficial OAuth 2.0 y generador de packs de títulos, descripciones y hashtags para YouTube Shorts, TikTok e Instagram Reels.",
        ]
        for ft in ve_facts:
            facts.append(ResearchFact(statement=ft, source=ve_url, source_type="local_repo", verified=True))
        limits.append("Requiere Python 3.12, FFmpeg y Chrome/Node en Windows; ElevenLabs y publicación por API requieren claves/tokens opcionales.")
        return ResearchBrief(
            idea_id=idea.id,
            app_key=idea.app_key,
            summary="NTM Video Engine: pipeline autónomo de producción de video tech en Python + FFmpeg + Chrome CDP + GSAP.",
            facts=facts,
            limits_and_disclaimers=limits,
            forbidden_claims=list(FORBIDDEN_EXAGGERATIONS),
            primary_sources=primary_sources,
        )

    target_keys = (
        ["safetune", "streamlite", "clipcut"]
        if idea.app_key == "ecosystem"
        else [idea.app_key]
    )

    for key in target_keys:
        app = truth_base.get(key)
        if not app:
            continue
        if app.github_url not in primary_sources:
            primary_sources.append(app.github_url)
        local_src = f"{app.repo_path}\\Cargo.toml"
        if local_src not in primary_sources:
            primary_sources.append(local_src)

        for fact_text in app.verified_facts:
            facts.append(
                ResearchFact(
                    statement=fact_text,
                    source=app.github_url,
                    source_type="local_repo",
                    verified=True,
                )
            )
        for limit_text in app.limits:
            if limit_text not in limits:
                limits.append(limit_text)

    related_trends = [t for t in trends if _trend_matches_app(t, idea.app_key)][:4]
    for tr in related_trends:
        if tr.url and tr.url not in primary_sources:
            primary_sources.append(tr.url)
        facts.append(
            ResearchFact(
                statement=f"Contexto de tendencia ({tr.source}): {tr.title}",
                source=tr.url or tr.source,
                source_type=_source_type_for_trend(tr),  # type: ignore[arg-type]
                verified=tr.source != "evergreen_local",
            )
        )

    if idea.app_key == "ecosystem":
        summary = (
            "Ecosistema modular de 3 utilidades open source en Rust con iced 0.13 (licencia MIT): "
            "SafeTune para ajustar Windows, StreamLite para grabar/transmitir y ClipCut para recortar/comprimir."
        )
    else:
        app = truth_base.get(idea.app_key)
        summary = (
            f"{app.name} v{app.version}: {app.tagline}. "
            f"Basado exclusivamente en el repositorio local ({app.github_url})."
            if app
            else f"Investigación verificada para {idea.app_key}."
        )

    # Guarantee explicit key disclaimers are always visible in ResearchBrief.
    if idea.app_key in ("streamlite", "clipcut", "ecosystem"):
        ffmpeg_note = "StreamLite y ClipCut requieren FFmpeg disponible en el PATH de Windows."
        if not any("ffmpeg" in item.lower() for item in limits):
            limits.insert(0, ffmpeg_note)

    return ResearchBrief(
        idea_id=idea.id,
        app_key=idea.app_key,
        summary=summary,
        facts=facts,
        limits_and_disclaimers=limits,
        forbidden_claims=list(FORBIDDEN_EXAGGERATIONS),
        primary_sources=primary_sources,
    )
