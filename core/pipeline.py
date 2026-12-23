from __future__ import annotations

import json
import re
import shutil
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.config import EngineConfig
from core.logger import setup_logger
from core.models import (
    AudioMixPlan,
    IdeaCandidate,
    ProjectManifest,
    QCReport,
    ResearchBrief,
    Storyboard,
    SubtitleTrack,
    VideoFormat,
    VisualAsset,
    VoiceClip,
    utc_now_iso,
)
from core.truth_base import load_truth_base
from engines.audio.mixer import AudioMixer
from engines.ideas.generator import generate_and_select_idea, update_last_history_style
from engines.quality_control.validator import validate_video
from engines.rendering.renderer import probe_best_h264_encoder, render_final_video
from engines.research.trends import fetch_trends
from engines.research.verifier import build_research_brief
from engines.scripts.generator import generate_storyboard
from engines.scripts.showcase_scripts import (
    STUDIO_FORMAT_STYLES,
    ShowcasePlan,
    build_showcase_plan,
    resolve_studio_style,
    showcase_plan_to_storyboard,
)
from engines.subtitles.generator import generate_subtitles
from engines.visuals.app_capture import ensure_app_media
from engines.visuals.html_renderer import find_windows_chrome, is_hyperframes_available, render_hyperframes_video
from engines.visuals.hyperframes_composer import build_hyperframes_project
from engines.visuals.motion import render_storyboard_visuals
from engines.visuals.studio_formats import build_studio_format_project
from engines.voice.tts import VoiceEngine
from providers.manager import ProviderManager


def _safe_slug(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]+", "_", text.strip().lower()).strip("_")
    return s[:48] or "ntm_video"


def _save_manifest(manifest: ProjectManifest) -> None:
    manifest.updated_at = utc_now_iso()
    p = Path(manifest.project_dir) / "manifest.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")


def _mark_done(manifest: ProjectManifest, stage: str, elapsed_s: float) -> None:
    if stage not in manifest.completed_stages:
        manifest.completed_stages.append(stage)
    manifest.timings_s[stage] = round(elapsed_s, 3)
    _save_manifest(manifest)


def load_manifest(project_dir: Path) -> ProjectManifest:
    data = json.loads((project_dir / "manifest.json").read_text(encoding="utf-8"))
    return ProjectManifest.model_validate(data)


def list_projects(cfg: EngineConfig) -> list[ProjectManifest]:
    items: list[ProjectManifest] = []
    if not cfg.projects_dir.is_dir():
        return items
    for p in sorted(cfg.projects_dir.iterdir(), reverse=True):
        mf = p / "manifest.json"
        if mf.is_file():
            try:
                items.append(load_manifest(p))
            except Exception:
                continue
    return items


def check_environment(cfg: EngineConfig) -> dict[str, Any]:
    truth = load_truth_base(cfg)
    pm = ProviderManager(cfg)
    hw_enc = probe_best_h264_encoder(prefer_hardware=True)
    ve = VoiceEngine(cfg)
    hf_ok, hf_reason = is_hyperframes_available(cfg)
    skills_dir = cfg.root / "skills"
    return {
        "python_ok": True,
        "ffmpeg": shutil.which("ffmpeg"),
        "ffprobe": shutil.which("ffprobe"),
        "node": shutil.which("node"),
        "chrome_path": find_windows_chrome(),
        "hyperframes_ready": hf_ok,
        "hyperframes_detail": hf_reason,
        "skills_installed": {
            "hyperframes": (skills_dir / "hyperframes" / "SKILL.md").is_file(),
            "motionmaxxing": (skills_dir / "motionmaxxing" / "SKILL.md").is_file(),
            "animation_principles": (skills_dir / "animation-principles" / "skills" / "09-by-tool-framework" / "gsap-greensock" / "SKILL.md").is_file(),
        },
        "elevenlabs_configured": bool(cfg.elevenlabs_api_key),
        "piper_model_exists": cfg.piper_model_path.is_file(),
        "piper_model_path": str(cfg.piper_model_path),
        "best_h264_encoder": hw_enc,
        "tts_engines": ve.available_engines(),
        "providers": pm.status(),
        "truth_apps": {k: {"version": v.version, "metrics": v.metrics, "screenshots": len(v.screenshots)} for k, v in truth.items()},
    }


def _write_metadata(manifest: ProjectManifest, cfg: EngineConfig) -> Path:
    assert manifest.storyboard is not None
    assert manifest.output_mp4 is not None
    sb = manifest.storyboard
    out_mp4 = Path(manifest.output_mp4)
    meta_path = out_mp4.with_suffix(".metadata.json")
    payload = {
        "project_id": manifest.project_id,
        "video_path": str(out_mp4),
        "title": sb.title,
        "description": sb.description,
        "hashtags": sb.hashtags,
        "app_key": sb.app_key,
        "format": manifest.format.value,
        "resolution": f"{manifest.format.width}x{manifest.format.height}",
        "provider_used": sb.provider_used,
        "visual_theme": sb.visual_theme,
        "voice_persona": sb.voice_persona,
        "music_mood": sb.music_mood,
        "narrative_archetype": sb.narrative_archetype,
        "encoder_used": manifest.encoder_used,
        "duration_s": manifest.qc_report.duration_s if manifest.qc_report else None,
        "file_size_bytes": manifest.qc_report.file_size_bytes if manifest.qc_report else None,
        "qc_passed": manifest.qc_report.passed if manifest.qc_report else False,
        "qc_retries": manifest.qc_retries,
        "sources": manifest.research_brief.primary_sources if manifest.research_brief else [],
        "disclaimers": manifest.research_brief.limits_and_disclaimers if manifest.research_brief else [],
        "timings_s": manifest.timings_s,
        "created_at": utc_now_iso(),
    }
    meta_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta_path


class AutonomousPipeline:
    def __init__(self, cfg: EngineConfig) -> None:
        self.cfg = cfg
        self.logger = setup_logger(cfg.logs_dir)
        self.truth_base = load_truth_base(cfg)
        self.provider_manager = ProviderManager(cfg)
        self.voice_engine = VoiceEngine(cfg, self.logger)
        self.audio_mixer = AudioMixer(cfg, self.logger)

    def run(
        self,
        requested_app: str = "auto",
        video_format: VideoFormat = VideoFormat.VERTICAL,
        resume_project_id: str | None = None,
        force_refresh_trends: bool = False,
        record_history: bool = True,
        theme_override: str | None = None,
        voice_override: str | None = None,
        renderer_override: str | None = None,
        format_style: str = "auto",
    ) -> ProjectManifest:
        if resume_project_id:
            project_dir = self.cfg.projects_dir / resume_project_id
            if not (project_dir / "manifest.json").is_file():
                raise FileNotFoundError(f"No se encontró proyecto para reanudar: {resume_project_id}")
            manifest = load_manifest(project_dir)
            video_format = manifest.format
            requested_app = manifest.requested_app
            self.logger.info("Reanudando proyecto %s", manifest.project_id)
        else:
            ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            short_id = uuid.uuid4().hex[:6]
            project_id = f"{ts}_{_safe_slug(requested_app)}_{short_id}"
            project_dir = self.cfg.projects_dir / project_id
            project_dir.mkdir(parents=True, exist_ok=True)
            manifest = ProjectManifest(
                project_id=project_id,
                project_dir=str(project_dir),
                format=video_format,
                requested_app=requested_app,
            )
            _save_manifest(manifest)
            self.logger.info(
                "Iniciando pipeline autónomo | id=%s | app=%s | formato=%s (%dx%d)",
                project_id,
                requested_app,
                video_format.value,
                video_format.width,
                video_format.height,
            )

        pdir = Path(manifest.project_dir)
        try:
            # 1. Trend Research
            trends = []
            if "trends" not in manifest.completed_stages:
                t0 = time.perf_counter()
                trends = fetch_trends(self.cfg, force_refresh=force_refresh_trends)
                (pdir / "trends.json").write_text(
                    json.dumps([t.model_dump() for t in trends], ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                _mark_done(manifest, "trends", time.perf_counter() - t0)
                self.logger.info("Tendencias obtenidas: %d elementos", len(trends))
            elif (pdir / "trends.json").is_file():
                from core.models import TrendItem
                raw_tr = json.loads((pdir / "trends.json").read_text(encoding="utf-8"))
                trends = [TrendItem.model_validate(x) for x in raw_tr]

            # 2. Idea Generation & Selection
            if "idea" not in manifest.completed_stages or manifest.selected_idea is None:
                t0 = time.perf_counter()
                selected, candidates = generate_and_select_idea(
                    self.cfg,
                    self.truth_base,
                    trends,
                    app_filter=requested_app,
                    video_format=video_format,
                    record_history=record_history,
                )
                manifest.selected_idea = selected
                (pdir / "ideas.json").write_text(
                    json.dumps([c.model_dump() for c in candidates], ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                _mark_done(manifest, "idea", time.perf_counter() - t0)
                self.logger.info(
                    "Idea seleccionada: %s | app=%s | score=%.2f",
                    selected.title,
                    selected.app_key,
                    selected.total_score,
                )

            idea: IdeaCandidate = manifest.selected_idea

            # 3. Fact Research & Verification
            if "research" not in manifest.completed_stages or manifest.research_brief is None:
                t0 = time.perf_counter()
                brief = build_research_brief(idea, self.truth_base, trends)
                manifest.research_brief = brief
                (pdir / "research_brief.json").write_text(brief.model_dump_json(indent=2), encoding="utf-8")
                _mark_done(manifest, "research", time.perf_counter() - t0)
                self.logger.info("Investigación verificada: %d hechos, %d fuentes", len(brief.facts), len(brief.primary_sources))

            brief: ResearchBrief = manifest.research_brief

            # 4. Script & Storyboard (v4 Studio Showcase Formats or classic generator)
            req_style = (format_style or "auto").strip().lower()
            requested_backend = (renderer_override or self.cfg.raw.get("visuals", {}).get("backend", "hyperframes")).strip().lower()
            hf_ok, hf_reason = is_hyperframes_available(self.cfg)
            use_studio_v4 = (
                requested_backend in {"auto", "hyperframes"}
                and hf_ok
                and req_style != "classic"
                and (req_style in STUDIO_FORMAT_STYLES or (req_style == "auto" and theme_override is None))
            )
            studio_plan: ShowcasePlan | None = None

            if "storyboard" not in manifest.completed_stages or manifest.storyboard is None:
                t0 = time.perf_counter()
                if use_studio_v4 and idea.app_key in ("safetune", "streamlite", "clipcut", "video_engine"):
                    resolved_style = resolve_studio_style(idea.app_key, req_style)
                    studio_plan = build_showcase_plan(idea.app_key, resolved_style, self.cfg, self.truth_base)
                    sb = showcase_plan_to_storyboard(studio_plan, video_format)
                    manifest.selected_idea.title = sb.title
                    manifest.selected_idea.slug = f"{idea.app_key}_{resolved_style}"
                else:
                    use_studio_v4 = False
                    sb = generate_storyboard(
                        self.cfg,
                        idea,
                        brief,
                        self.truth_base,
                        video_format=video_format,
                        provider_manager=self.provider_manager,
                        theme_override=theme_override,
                        voice_override=voice_override,
                    )
                manifest.storyboard = sb
                (pdir / "storyboard.json").write_text(sb.model_dump_json(indent=2), encoding="utf-8")
                if record_history:
                    update_last_history_style(
                        self.cfg,
                        slug=idea.slug,
                        theme=sb.visual_theme,
                        archetype=sb.narrative_archetype,
                        voice=sb.voice_persona,
                    )
                _mark_done(manifest, "storyboard", time.perf_counter() - t0)
                self.logger.info(
                    "Storyboard listo: '%s' | %d escenas | theme=%s | voice=%s | music=%s | arch=%s",
                    sb.title,
                    len(sb.scenes),
                    sb.visual_theme,
                    sb.voice_persona,
                    sb.music_mood,
                    sb.narrative_archetype,
                )
            elif manifest.storyboard.provider_used.startswith("showcase:"):
                saved_style = manifest.storyboard.provider_used.split(":", 1)[1]
                if saved_style in STUDIO_FORMAT_STYLES:
                    studio_plan = build_showcase_plan(
                        manifest.storyboard.app_key, saved_style, self.cfg, self.truth_base  # type: ignore[arg-type]
                    )
                    use_studio_v4 = True

            storyboard: Storyboard = manifest.storyboard

            # 4b. Authentic App Media (Screenshots + Live Demo Video)
            if self.cfg.raw.get("visuals", {}).get("capture_real_apps", True):
                t0 = time.perf_counter()
                shots, demos = ensure_app_media(self.cfg, storyboard.app_key, force=False)
                self.truth_base = load_truth_base(self.cfg)
                self.logger.info(
                    "Media real lista para '%s': %d capturas PNG, %d demos MP4 (%.2fs)",
                    storyboard.app_key,
                    len(shots),
                    len(demos),
                    time.perf_counter() - t0,
                )

            # 5. Voice Synthesis
            narration_wav = pdir / "audio" / "narration_master.wav"
            if (
                "voice" not in manifest.completed_stages
                or not manifest.voice_clips
                or not narration_wav.is_file()
            ):
                t0 = time.perf_counter()
                clips, narration_wav, total_dur = self.voice_engine.synthesize_storyboard(storyboard, pdir)
                manifest.voice_clips = clips
                if clips and all(c.engine_used == "elevenlabs" for c in clips):
                    storyboard.voice_persona = f"elevenlabs:{self.cfg.elevenlabs_voice_id}"
                    (pdir / "storyboard.json").write_text(storyboard.model_dump_json(indent=2), encoding="utf-8")
                manifest.timings_s["total_audio_duration_s"] = round(total_dur, 3)
                _mark_done(manifest, "voice", time.perf_counter() - t0)
                self.logger.info(
                    "Voz generada: %d clips | dur=%.2fs | cached=%d | engine=%s",
                    len(clips),
                    total_dur,
                    sum(1 for c in clips if c.cached),
                    clips[0].engine_used if clips else "none",
                )

            voice_clips: list[VoiceClip] = manifest.voice_clips
            total_audio_dur = float(
                manifest.timings_s.get("total_audio_duration_s")
                or (voice_clips[-1].end_s + 0.55 if voice_clips else storyboard.total_estimated_duration_s)
            )

            # 6. Audio Mix (Music + SFX + Ducking + Loudnorm)
            if (
                "audio_mix" not in manifest.completed_stages
                or manifest.audio_mix is None
                or not Path(manifest.audio_mix.mixed_wav).is_file()
            ):
                t0 = time.perf_counter()
                mix_plan: AudioMixPlan = self.audio_mixer.mix_master_audio(
                    storyboard, voice_clips, narration_wav, total_audio_dur, pdir
                )
                manifest.audio_mix = mix_plan
                _mark_done(manifest, "audio_mix", time.perf_counter() - t0)
                self.logger.info("Mezcla maestra lista: %s (%.2fs)", Path(mix_plan.mixed_wav).name, mix_plan.total_duration_s)

            mix_plan = manifest.audio_mix

            # 7. Subtitles (ASS + SRT)
            if (
                "subtitles" not in manifest.completed_stages
                or manifest.subtitles is None
                or not Path(manifest.subtitles.ass_path).is_file()
            ):
                t0 = time.perf_counter()
                subs: SubtitleTrack = generate_subtitles(storyboard, voice_clips, pdir, total_duration_s=mix_plan.total_duration_s)
                manifest.subtitles = subs
                _mark_done(manifest, "subtitles", time.perf_counter() - t0)
                self.logger.info("Subtítulos sincronizados: %d bloques ASS/SRT", subs.chunk_count)

            subs = manifest.subtitles

            # 8, 9 & 10. Visuals + Render + Quality Control
            out_name = f"{_safe_slug(idea.slug)}_{video_format.value}_{manifest.project_id[:15]}.mp4"
            output_mp4 = self.cfg.output_dir / out_name
            if output_mp4.exists():
                fresh_tag = datetime.now().strftime("%H%M%S")
                out_name = f"{_safe_slug(idea.slug)}_{video_format.value}_{manifest.project_id[:15]}_{fresh_tag}.mp4"
                output_mp4 = self.cfg.output_dir / out_name
            render_cfg = self.cfg.raw.get("render", {})
            visuals_cfg = self.cfg.raw.get("visuals", {})
            requested_backend = (renderer_override or visuals_cfg.get("backend", "hyperframes")).strip().lower()
            hf_ok, hf_reason = is_hyperframes_available(self.cfg)
            use_hyperframes = requested_backend in {"auto", "hyperframes"} and hf_ok
            if requested_backend == "hyperframes" and not hf_ok:
                self.logger.warning("HyperFrames no disponible (%s); usando motor Pillow.", hf_reason)

            lint_report_path: Path | None = None
            events_json_path: str | None = None

            if use_hyperframes:
                t0 = time.perf_counter()
                if studio_plan is not None:
                    hf_proj = build_studio_format_project(
                        plan=studio_plan,
                        storyboard=storyboard,
                        voice_clips=voice_clips,
                        cfg=self.cfg,
                        truth_base=self.truth_base,
                        project_dir=pdir,
                        total_duration_s=mix_plan.total_duration_s,
                        narration_wav=narration_wav,
                    )
                    if hf_proj.sfx_events:
                        mix_plan = self.audio_mixer.mix_master_audio(
                            storyboard,
                            voice_clips,
                            narration_wav,
                            total_audio_dur,
                            pdir,
                            extra_sfx_events=hf_proj.sfx_events,
                        )
                        manifest.audio_mix = mix_plan
                        self.logger.info(
                            "Audio dopamínico re-mezclado con %d SFX sincronizados al frame.",
                            len(mix_plan.sfx_events),
                        )
                else:
                    hf_proj = build_hyperframes_project(
                        storyboard=storyboard,
                        voice_clips=voice_clips,
                        cfg=self.cfg,
                        truth_base=self.truth_base,
                        project_dir=pdir,
                        total_duration_s=mix_plan.total_duration_s,
                        narration_wav=narration_wav,
                    )
                manifest.visual_assets = [
                    VisualAsset(
                        scene_index=sc.index,
                        scene_id=sc.scene_id,
                        video_path=str(hf_proj.index_html),
                        width=hf_proj.width,
                        height=hf_proj.height,
                        fps=hf_proj.fps,
                        duration_s=sc.estimated_duration_s,
                        visual_type=sc.visual_type,
                        used_authentic_screenshot=(hf_proj.used_authentic_media_count > 0),
                        cached=False,
                    )
                    for sc in storyboard.scenes
                ]
                _mark_done(manifest, "visuals", time.perf_counter() - t0)
                self.logger.info(
                    "HyperFrames proyecto listo: %d escenas | %d con media real | theme=%s",
                    hf_proj.scene_count,
                    hf_proj.used_authentic_media_count,
                    hf_proj.theme_name,
                )

                try:
                    t0 = time.perf_counter()
                    rendered_path, encoder_used, events_json_path, _lint_rep = render_hyperframes_video(
                        hf_project=hf_proj,
                        audio_mix_path=mix_plan.mixed_wav,
                        output_mp4_path=output_mp4,
                        fps=self.cfg.fps,
                        crf=int(render_cfg.get("x264_crf", 19)),
                        preset=str(render_cfg.get("x264_preset", "fast")),
                        grain=0.02,
                        run_lint=True,
                        project_dir=pdir,
                        cfg=self.cfg,
                    )
                    lp = pdir / "lint_report.json"
                    lint_report_path = lp if lp.is_file() else None
                    manifest.output_mp4 = rendered_path
                    manifest.encoder_used = encoder_used
                    _mark_done(manifest, "render", time.perf_counter() - t0)
                    self.logger.info(
                        "Render HyperFrames completado: %s [encoder=%s]",
                        rendered_path,
                        encoder_used,
                    )

                    t0 = time.perf_counter()
                    qc: QCReport = validate_video(
                        video_path=rendered_path,
                        expected_format=video_format,
                        expected_audio_dur_s=mix_plan.total_duration_s,
                        ass_path=subs.ass_path,
                        srt_path=subs.srt_path,
                        storyboard=storyboard,
                        lint_report_path=lint_report_path,
                        events_json_path=events_json_path,
                        project_dir=pdir,
                    )
                    manifest.qc_report = qc
                    (pdir / "qc_report.json").write_text(qc.model_dump_json(indent=2), encoding="utf-8")
                    _mark_done(manifest, "quality_control", time.perf_counter() - t0)

                    if not qc.passed:
                        failed = [f"{c.name}: {c.detail}" for c in qc.checks if not c.passed and c.severity == "error"]
                        self.logger.warning("QC HyperFrames detectó fallos: %s", " | ".join(failed))
                        manifest.errors.extend(failed)
                        raise RuntimeError(f"QC HyperFrames falló: {' | '.join(failed)}")

                    self.logger.info(
                        "QC APROBADO (%d/%d checks) | %.2fs | %dx%d | %.2f MB",
                        sum(1 for c in qc.checks if c.passed),
                        len(qc.checks),
                        qc.duration_s,
                        qc.width,
                        qc.height,
                        qc.file_size_bytes / (1024 * 1024),
                    )
                except Exception as hf_exc:
                    if requested_backend == "hyperframes":
                        raise
                    self.logger.warning(
                        "Render HyperFrames falló (%s); haciendo fallback al motor Pillow + FFmpeg.",
                        hf_exc,
                    )
                    use_hyperframes = False
                    manifest.visual_assets = []
                    manifest.errors.clear()

            if not use_hyperframes:
                # Classic Pillow + FFmpeg backend (preserved as fallback / explicit --renderer pillow)
                if "visuals" not in manifest.completed_stages or not manifest.visual_assets:
                    t0 = time.perf_counter()
                    assets: list[VisualAsset] = render_storyboard_visuals(
                        storyboard,
                        voice_clips,
                        self.cfg,
                        truth_base=self.truth_base,
                        transition_duration_s=self.cfg.transition_duration_s,
                        total_audio_duration_s=mix_plan.total_duration_s,
                    )
                    manifest.visual_assets = assets
                    _mark_done(manifest, "visuals", time.perf_counter() - t0)
                    self.logger.info(
                        "Visuales generados: %d escenas | cached=%d | capturas_reales=%d",
                        len(assets),
                        sum(1 for a in assets if a.cached),
                        sum(1 for a in assets if a.used_authentic_screenshot),
                    )

                assets = manifest.visual_assets
                transitions = [s.transition for s in storyboard.scenes]
                force_x264 = False
                max_retries = self.cfg.max_qc_retries

                for attempt in range(max_retries + 1):
                    t0 = time.perf_counter()
                    rendered_path, encoder_used = render_final_video(
                        visual_assets=assets,
                        audio_mix_path=mix_plan.mixed_wav,
                        output_mp4_path=output_mp4,
                        ass_path=subs.ass_path,
                        transitions=transitions,
                        transition_duration_s=self.cfg.transition_duration_s,
                        fps=self.cfg.fps,
                        prefer_hardware=bool(render_cfg.get("prefer_hardware_encoder", True)),
                        force_x264=force_x264,
                        audio_bitrate=str(render_cfg.get("audio_bitrate", "192k")),
                        x264_preset=str(render_cfg.get("x264_preset", "fast")),
                        x264_crf=int(render_cfg.get("x264_crf", 20)),
                        target_duration_s=mix_plan.total_duration_s,
                    )
                    manifest.output_mp4 = rendered_path
                    manifest.encoder_used = encoder_used
                    _mark_done(manifest, "render", time.perf_counter() - t0)
                    self.logger.info("Render completado (intento %d): %s [encoder=%s]", attempt + 1, rendered_path, encoder_used)

                    t0 = time.perf_counter()
                    qc = validate_video(
                        video_path=rendered_path,
                        expected_format=video_format,
                        expected_audio_dur_s=mix_plan.total_duration_s,
                        ass_path=subs.ass_path,
                        srt_path=subs.srt_path,
                        storyboard=storyboard,
                    )
                    manifest.qc_report = qc
                    (pdir / "qc_report.json").write_text(qc.model_dump_json(indent=2), encoding="utf-8")
                    _mark_done(manifest, "quality_control", time.perf_counter() - t0)

                    if qc.passed:
                        self.logger.info(
                            "QC APROBADO (%d/%d checks) | %.2fs | %dx%d | %.2f MB",
                            sum(1 for c in qc.checks if c.passed),
                            len(qc.checks),
                            qc.duration_s,
                            qc.width,
                            qc.height,
                            qc.file_size_bytes / (1024 * 1024),
                        )
                        break

                    failed = [f"{c.name}: {c.detail}" for c in qc.checks if not c.passed and c.severity == "error"]
                    self.logger.warning("QC detectó fallos (intento %d): %s", attempt + 1, " | ".join(failed))

                    if attempt >= max_retries:
                        manifest.errors.extend(failed)
                        raise RuntimeError(f"QC falló tras {max_retries + 1} intentos: {' | '.join(failed)}")

                    manifest.qc_retries += 1
                    actions = set(qc.repair_actions)
                    if "fallback_x264" in actions or encoder_used != "libx264":
                        self.logger.info("Auto-reparación: cambiando encoder a libx264")
                        force_x264 = True
                    if "re_render_visuals" in actions:
                        self.logger.info("Auto-reparación: regenerando clips visuales sin caché")
                        assets = render_storyboard_visuals(
                            storyboard,
                            voice_clips,
                            self.cfg,
                            truth_base=self.truth_base,
                            transition_duration_s=self.cfg.transition_duration_s,
                            total_audio_duration_s=mix_plan.total_duration_s,
                            force_rerender=True,
                        )
                        manifest.visual_assets = assets
                    if "re_mix_audio" in actions:
                        self.logger.info("Auto-reparación: re-mezclando audio maestro")
                        mix_plan = self.audio_mixer.mix_master_audio(
                            storyboard, voice_clips, narration_wav, total_audio_dur, pdir
                        )
                        manifest.audio_mix = mix_plan
                    if "re_wrap_subtitles" in actions:
                        self.logger.info("Auto-reparación: regenerando subtítulos ASS/SRT")
                        subs = generate_subtitles(storyboard, voice_clips, pdir, total_duration_s=mix_plan.total_duration_s)
                        manifest.subtitles = subs

            # 11. Save Final Metadata & Copy ASS/SRT alongside output
            meta_path = _write_metadata(manifest, self.cfg)
            manifest.metadata_path = str(meta_path)
            shutil.copy2(subs.srt_path, output_mp4.with_suffix(".srt"))
            manifest.status = "completed"
            _save_manifest(manifest)
            self.logger.info("Proyecto finalizado con éxito: %s", output_mp4)
            return manifest

        except Exception as exc:
            manifest.status = "failed"
            manifest.errors.append(str(exc))
            _save_manifest(manifest)
            self.logger.exception("Error fatal en pipeline %s: %s", manifest.project_id, exc)
            raise
