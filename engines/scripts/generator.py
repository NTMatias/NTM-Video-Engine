from __future__ import annotations

import logging
from typing import Any

from core.config import EngineConfig
from core.models import (
    IdeaCandidate,
    ResearchBrief,
    SceneSpec,
    Storyboard,
    VideoFormat,
    VisualType,
)
from core.truth_base import FORBIDDEN_EXAGGERATIONS, AppTruth, find_forbidden_claims
from providers.manager import ProviderManager

logger = logging.getLogger("ntm_engine.scripts.generator")

WORDS_PER_SECOND_ES = 2.6

STORYBOARD_SCHEMA_HINT = """{
  "title": "Título corto y honesto",
  "description": "Descripción breve con enlace a GitHub",
  "hashtags": ["#Tag1", "#Tag2"],
  "music_mood": "minimal_tech",
  "scenes": [
    {
      "index": 0,
      "scene_id": "s1_hook",
      "narration": "Frase natural en español latino (8 a 18 palabras).",
      "estimated_duration_s": 4.2,
      "on_screen_title": "Título corto (2 a 5 palabras)",
      "on_screen_bullets": ["Punto conciso"],
      "terminal_lines": [],
      "metric_value": "",
      "metric_label": "",
      "visual_type": "hook_kinetic | terminal_demo | feature_grid | comparison_split | metric_highlight | app_showcase | cta_card",
      "animation": "pop_in",
      "transition": "fade | slideleft | smoothup | wipeleft | dissolve",
      "sfx": "none | whoosh | pop | riser | chime",
      "music_energy": 0.75
    }
  ]
}"""


def _collect_storyboard_text(sb: Storyboard) -> str:
    parts = [sb.title, sb.description, " ".join(sb.hashtags)]
    for s in sb.scenes:
        parts.extend(
            [
                s.narration,
                s.on_screen_title,
                " ".join(s.on_screen_bullets),
                " ".join(s.terminal_lines),
                s.metric_value,
                s.metric_label,
            ]
        )
    return "\n".join(parts)


def _normalize_durations(scenes: list[SceneSpec], video_format: VideoFormat) -> None:
    min_s = 2.2 if video_format == VideoFormat.VERTICAL else 2.6
    max_s = 8.0 if video_format == VideoFormat.VERTICAL else 12.0
    for idx, scene in enumerate(scenes):
        scene.index = idx
        words = len(scene.narration.split())
        estimated = words / WORDS_PER_SECOND_ES + 0.35
        scene.estimated_duration_s = round(min(max_s, max(min_s, estimated)), 2)


def _has_consecutive_visual_duplicates(scenes: list[SceneSpec]) -> bool:
    return any(scenes[i].visual_type == scenes[i - 1].visual_type for i in range(1, len(scenes)))


def _repair_consecutive_visuals(scenes: list[SceneSpec]) -> None:
    cycle: list[VisualType] = [
        "app_showcase",
        "feature_grid",
        "comparison_split",
        "metric_highlight",
        "terminal_demo",
    ]
    for i in range(1, len(scenes)):
        if scenes[i].visual_type == scenes[i - 1].visual_type:
            prev_v = scenes[i - 1].visual_type
            next_v = scenes[i + 1].visual_type if i + 1 < len(scenes) else None
            for cand in cycle:
                if cand != prev_v and cand != next_v:
                    scenes[i].visual_type = cand
                    break


def _build_prompts(
    idea: IdeaCandidate,
    brief: ResearchBrief,
    truth_base: dict[str, AppTruth],
    video_format: VideoFormat,
) -> tuple[str, str]:
    scene_range = "6 a 7" if video_format == VideoFormat.VERTICAL else "7 a 9"
    system_prompt = (
        "Eres guionista técnico para videos cortos en español latino (YouTube Shorts, Reels, TikTok). "
        "Solo puedes afirmar hechos verificados que aparezcan en el brief. "
        "Está estrictamente prohibido exagerar rendimiento o prometer milagros. "
        "Responde siempre en JSON válido sin texto extra."
    )

    facts_block = "\n".join(f"- {f.statement}" for f in brief.facts[:12])
    limits_block = "\n".join(f"- {lim}" for lim in brief.limits_and_disclaimers[:6])
    forbidden_block = ", ".join(FORBIDDEN_EXAGGERATIONS)

    snippets: list[str] = []
    keys = ["safetune", "streamlite", "clipcut"] if idea.app_key == "ecosystem" else [idea.app_key]
    for k in keys:
        app = truth_base.get(k)
        if app:
            snippets.extend(app.code_snippets[:4])
    snippets_block = "\n".join(f"- {s}" for s in snippets)

    prompt = (
        f"Idea seleccionada: {idea.title}\n"
        f"Ángulo: {idea.angle}\n"
        f"Hook sugerido: {idea.hook}\n"
        f"Promesa central: {idea.core_promise}\n"
        f"Formato: {video_format.value} ({video_format.width}x{video_format.height})\n"
        f"Cantidad de escenas obligatoria: {scene_range} escenas.\n"
        "Reglas estrictas:\n"
        "1. Cada narración debe ser natural y hablada (8 a 18 palabras).\n"
        "2. No repitas el mismo visual_type en escenas consecutivas.\n"
        "3. on_screen_title corto (2 a 5 palabras).\n"
        "4. Usa terminal_lines reales cuando visual_type sea terminal_demo.\n"
        "5. Usa metric_value y metric_label cuando visual_type sea metric_highlight.\n"
        f"6. PROHIBIDO usar cualquiera de estas frases: {forbidden_block}\n\n"
        f"Hechos verificados:\n{facts_block}\n\n"
        f"Snippets reales:\n{snippets_block}\n\n"
        f"Límites y disclaimers:\n{limits_block}\n"
    )
    return system_prompt, prompt


def _validate_remote_storyboard(
    raw: dict[str, Any],
    idea: IdeaCandidate,
    brief: ResearchBrief,
    truth_base: dict[str, AppTruth],
    video_format: VideoFormat,
    provider_name: str,
) -> Storyboard | None:
    try:
        app = truth_base.get(idea.app_key)
        accent = app.accent_hex if app else "#10B981"
        secondary = app.secondary_hex if app else "#22C55E"
        cta_url = app.github_url if app else "https://github.com/NTMatias"

        raw_scenes = raw.get("scenes")
        if not isinstance(raw_scenes, list):
            return None

        min_scenes, max_scenes = (6, 7) if video_format == VideoFormat.VERTICAL else (7, 9)
        if not (min_scenes <= len(raw_scenes) <= max_scenes):
            logger.warning(
                "Proveedor %s devolvió %d escenas (esperado %d–%d); usando local.",
                provider_name,
                len(raw_scenes),
                min_scenes,
                max_scenes,
            )
            return None

        scenes: list[SceneSpec] = []
        for idx, item in enumerate(raw_scenes):
            if not isinstance(item, dict):
                return None
            narration = str(item.get("narration") or "").strip()
            if not narration:
                return None
            scene_payload = {
                "index": idx,
                "scene_id": str(item.get("scene_id") or f"s{idx + 1}"),
                "narration": narration,
                "estimated_duration_s": float(item.get("estimated_duration_s") or 4.0),
                "on_screen_title": str(item.get("on_screen_title") or idea.app_key.title()).strip(),
                "on_screen_bullets": [str(x) for x in (item.get("on_screen_bullets") or [])][:4],
                "terminal_lines": [str(x) for x in (item.get("terminal_lines") or [])][:4],
                "metric_value": str(item.get("metric_value") or ""),
                "metric_label": str(item.get("metric_label") or ""),
                "visual_type": item.get("visual_type") or "app_showcase",
                "animation": str(item.get("animation") or "ease_out_up"),
                "transition": item.get("transition") or "fade",
                "sfx": item.get("sfx") or "none",
                "music_energy": float(item.get("music_energy") if item.get("music_energy") is not None else 0.55),
                "accent_color": accent,
                "secondary_color": secondary,
                "app_key": idea.app_key,
                "source_refs": list(brief.primary_sources[:3]),
            }
            scenes.append(SceneSpec.model_validate(scene_payload))

        if _has_consecutive_visual_duplicates(scenes):
            _repair_consecutive_visuals(scenes)

        _normalize_durations(scenes, video_format)

        sb = Storyboard(
            idea_id=idea.id,
            title=str(raw.get("title") or idea.title).strip(),
            description=str(raw.get("description") or f"{idea.core_promise}\n{cta_url}").strip(),
            hashtags=[str(h) for h in (raw.get("hashtags") or [f"#{idea.app_key}", "#OpenSource", "#Rust"])][:6],
            app_key=idea.app_key,
            format=video_format,
            provider_used=provider_name,
            music_mood=str(raw.get("music_mood") or "minimal_tech"),
            scenes=scenes,
            cta_url=cta_url,
        )

        violations = find_forbidden_claims(_collect_storyboard_text(sb))
        if violations:
            logger.warning(
                "Proveedor %s incluyó afirmaciones prohibidas %s; usando fallback local.",
                provider_name,
                violations,
            )
            return None
        return sb
    except Exception as exc:
        logger.warning("Storyboard de %s no superó validación Pydantic (%s); usando local.", provider_name, exc)
        return None


def generate_storyboard(
    cfg: EngineConfig,
    idea: IdeaCandidate,
    brief: ResearchBrief,
    truth_base: dict[str, AppTruth],
    video_format: VideoFormat = VideoFormat.VERTICAL,
    provider_manager: ProviderManager | None = None,
) -> Storyboard:
    """Generate a validated, exaggeration-free Storyboard via Gemini -> Ollama -> Local."""
    manager = provider_manager or ProviderManager(cfg)

    system_prompt, prompt = _build_prompts(idea, brief, truth_base, video_format)
    raw_json, provider_name = manager.generate_json(
        prompt=prompt,
        schema_hint=STORYBOARD_SCHEMA_HINT,
        system_prompt=system_prompt,
    )

    if isinstance(raw_json, dict) and provider_name != "local":
        remote_sb = _validate_remote_storyboard(
            raw=raw_json,
            idea=idea,
            brief=brief,
            truth_base=truth_base,
            video_format=video_format,
            provider_name=provider_name,
        )
        if remote_sb is not None:
            return remote_sb

    # Deterministic grounded fallback
    sb = manager.local.generate_storyboard(
        idea=idea,
        brief=brief,
        truth_base=truth_base,
        video_format=video_format,
    )
    _normalize_durations(sb.scenes, video_format)

    if _has_consecutive_visual_duplicates(sb.scenes):
        _repair_consecutive_visuals(sb.scenes)

    violations = find_forbidden_claims(_collect_storyboard_text(sb))
    if violations:
        raise ValueError(f"Storyboard local contiene frases prohibidas: {violations}")

    return sb
