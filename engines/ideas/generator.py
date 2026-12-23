from __future__ import annotations

import logging

from core.cache import IdeaHistory
from core.config import EngineConfig
from core.models import IdeaCandidate, TrendItem, VideoFormat
from core.truth_base import AppTruth
from providers.local_provider import GroundedLocalProvider

logger = logging.getLogger("ntm_engine.ideas.generator")


def _compute_repetition_penalty(
    candidate: IdeaCandidate,
    history_items: list[dict[str, str]],
    app_filter: str,
) -> float:
    """Penalize recently used slugs (and slightly discourage repeating the last app in auto mode)."""
    penalty = 0.0
    recent = history_items[-20:]
    slugs_from_newest = [item.get("slug", "") for item in reversed(recent)]

    # Direct slug match
    for pos, used_slug in enumerate(slugs_from_newest):
        if used_slug == candidate.slug:
            if pos < 3:
                penalty += 4.5
            elif pos < 8:
                penalty += 3.0
            else:
                penalty += 1.6
            break

    # Base blueprint match (for derived variants like "<slug>__quick_tip")
    base_slug = candidate.slug.split("__", 1)[0]
    if base_slug != candidate.slug:
        for pos, used_slug in enumerate(slugs_from_newest[:10]):
            if used_slug.split("__", 1)[0] == base_slug:
                penalty += 1.8 if pos < 3 else 1.0
                break
        # Slight preference for primary angles over derived variants
        penalty += 0.25

    # Soft app rotation penalty when user leaves --app auto
    if (not app_filter or app_filter == "auto") and history_items:
        last_app = history_items[-1].get("app_key", "")
        if last_app == candidate.app_key:
            penalty += 0.85
        elif len(history_items) >= 2 and history_items[-2].get("app_key", "") == candidate.app_key:
            penalty += 0.35

    return round(min(10.0, penalty), 2)


def generate_and_select_idea(
    cfg: EngineConfig,
    truth_base: dict[str, AppTruth],
    trends: list[TrendItem],
    app_filter: str = "auto",
    video_format: VideoFormat = VideoFormat.VERTICAL,
    record_history: bool = True,
    local_provider: GroundedLocalProvider | None = None,
) -> tuple[IdeaCandidate, list[IdeaCandidate]]:
    """Generate 6+ scored IdeaCandidates, penalize repetition via IdeaHistory, and select the winner."""
    normalized_app = (app_filter or "auto").strip().lower()
    if normalized_app not in ("auto", "safetune", "streamlite", "clipcut", "ecosystem", "video_engine"):
        logger.warning("App desconocida '%s'; usando 'auto'.", app_filter)
        normalized_app = "auto"

    if normalized_app == "video_engine":
        from core.models import IdeaScoreBreakdown
        ve_score = IdeaScoreBreakdown(
            interest=9,
            originality=9,
            utility=9,
            demo_ease=10,
            retention=9,
            audience_fit=9,
            resource_availability=10,
            verifiability=10,
        )
        selected = IdeaCandidate(
            id="video_engine_motor_autonomo",
            slug="video_engine_motor_autonomo",
            app_key="video_engine",
            title="Este video lo hizo un solo comando: NTM Video Engine",
            hook="¿Y si te digo que ESTE video completo lo creó un solo comando en mi PC?",
            angle="meta_showcase",
            core_promise="Un solo comando investiga, escribe guion, genera voz, efectos, animaciones, subtítulos, valida QC 10/10 y exporta el MP4 listo para redes.",
            target_audience="Creadores tech, desarrolladores en Windows y usuarios que quieren automatizar Shorts, TikTok y Reels con herramientas open source.",
            format=video_format,
            score=ve_score,
            total_score=ve_score.total,
            reasoning="Showcase meta 100% verificable usando capturas reales de los videos generados por NTM Video Engine.",
        )
        if record_history:
            history = IdeaHistory(cfg.cache_dir)
            history.record(slug=selected.slug, app_key=selected.app_key, title=selected.title)
        return selected, [selected]

    provider = local_provider or GroundedLocalProvider()
    candidates = provider.generate_ideas(
        truth_base=truth_base,
        trends=trends,
        app_filter=normalized_app,
        video_format=video_format,
    )

    history = IdeaHistory(cfg.cache_dir)
    history_items = history.load()

    for cand in candidates:
        penalty = _compute_repetition_penalty(cand, history_items, normalized_app)
        cand.score.repetition_penalty = penalty
        cand.total_score = cand.score.total
        if penalty > 0:
            cand.reasoning = f"{cand.reasoning} Penalización por repetición: -{penalty:.2f}."

    candidates.sort(key=lambda c: (c.total_score, -c.score.repetition_penalty, c.score.verifiability), reverse=True)
    selected = candidates[0]

    if record_history:
        history.record(slug=selected.slug, app_key=selected.app_key, title=selected.title)
        logger.info("Idea registrada en historial: %s (%s, %.2f)", selected.slug, selected.app_key, selected.total_score)

    return selected, candidates


def update_last_history_style(
    cfg: EngineConfig,
    *,
    slug: str,
    theme: str,
    archetype: str,
    voice: str,
) -> None:
    """Annotate the latest IdeaHistory record for `slug` with chosen visual/voice/archetype."""
    import json

    history = IdeaHistory(cfg.cache_dir)
    items = history.load()
    for item in reversed(items):
        if item.get("slug") == slug and not item.get("theme"):
            item["theme"] = theme
            item["archetype"] = archetype
            item["voice"] = voice
            history.path.write_text(json.dumps(items[-100:], ensure_ascii=False, indent=2), encoding="utf-8")
            return
