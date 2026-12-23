from __future__ import annotations

import argparse
import json
import sys

from core.config import load_config
from core.models import VideoFormat
from core.pipeline import AutonomousPipeline, check_environment, list_projects


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="NTM-Video-Engine",
        description="Sistema autónomo de producción de video tecnológico en español para Windows.",
    )
    parser.add_argument(
        "--mode",
        choices=["autonomous"],
        default="autonomous",
        help="Modo de ejecución (por defecto: autonomous).",
    )
    parser.add_argument(
        "--app",
        choices=["auto", "safetune", "streamlite", "clipcut", "ecosystem", "video_engine"],
        default="auto",
        help="Aplicación objetivo o 'auto' para selección autónoma.",
    )
    parser.add_argument(
        "--format",
        dest="video_format",
        choices=["vertical", "horizontal", "square"],
        default="vertical",
        help="Formato de exportación: vertical (1080x1920), horizontal (1920x1080), square (1080x1080).",
    )
    parser.add_argument(
        "--refresh-trends",
        action="store_true",
        help="Ignora caché de tendencias (12 h) y consulta fuentes públicas.",
    )
    parser.add_argument(
        "--resume",
        dest="resume_id",
        default=None,
        help="ID de proyecto en projects/ para reanudar desde el último checkpoint.",
    )
    parser.add_argument(
        "--check-env",
        action="store_true",
        help="Muestra el diagnóstico del entorno (FFmpeg, GPU, Piper, proveedores IA, apps).",
    )
    parser.add_argument(
        "--list-projects",
        action="store_true",
        help="Lista los proyectos guardados en projects/.",
    )
    parser.add_argument(
        "--theme",
        choices=[
            "auto",
            "paper_studio",
            "cyber_emerald",
            "studio_crimson",
            "electric_cobalt",
            "sunset_amber",
            "arctic_minimal",
            "neon_violet",
        ],
        default="auto",
        help="Tema visual y fondo animado o 'auto' para rotación inteligente.",
    )
    parser.add_argument(
        "--renderer",
        choices=["auto", "hyperframes", "pillow"],
        default="auto",
        help="Motor visual ('auto'/'hyperframes' usa HTML/GSAP/Disney+Chrome CDP; 'pillow' usa fallback clásico).",
    )
    parser.add_argument(
        "--format-style",
        dest="format_style",
        choices=["auto", "pulso_editorial", "dolor_a_prueba", "joya_interactiva", "motor_autonomo", "classic"],
        default="auto",
        help="Estilo de formato v4 ('pulso_editorial', 'dolor_a_prueba', 'joya_interactiva', 'motor_autonomo', 'classic' o 'auto').",
    )
    parser.add_argument(
        "--voice",
        choices=["auto", "andrew", "brian", "ava", "emma", "jorge", "gonzalo", "dalia", "tomas"],
        default="auto",
        help="Voz neural online o 'auto' para rotación inteligente.",
    )
    parser.add_argument(
        "--tts-engine",
        dest="tts_engine",
        choices=["auto", "elevenlabs", "gemini_tts", "fish_audio", "edge_tts", "piper"],
        default="auto",
        help="Motor TTS online/local ('auto' prioriza ElevenLabs/Gemini/Fish si hay clave, luego Edge Multilingual V2).",
    )
    parser.add_argument(
        "--audition-voices",
        action="store_true",
        help="Genera muestras WAV de todas las voces online disponibles en output/voice_samples/.",
    )
    parser.add_argument(
        "--no-history",
        action="store_true",
        help="No registra la idea seleccionada en el historial de deduplicación.",
    )
    parser.add_argument(
        "--generate-packs",
        action="store_true",
        help="Genera packs de títulos, descripciones y hashtags para YouTube Shorts, TikTok e Instagram Reels.",
    )
    parser.add_argument(
        "--auth-youtube",
        action="store_true",
        help="Inicia el flujo OAuth 2.0 oficial de YouTube Data API v3 y guarda el token local.",
    )
    parser.add_argument(
        "--publish",
        action="store_true",
        help="Sube un video (--app y opcionalmente --video) a las plataformas indicadas en --platforms.",
    )
    parser.add_argument(
        "--publish-all",
        action="store_true",
        help="Sube el último MP4 de ClipCut, SafeTune y StreamLite a las plataformas en --platforms.",
    )
    parser.add_argument(
        "--video",
        dest="video_path",
        default=None,
        help="Ruta específica de MP4 para usar con --publish.",
    )
    parser.add_argument(
        "--platforms",
        default="youtube,tiktok,instagram",
        help="Lista separada por comas: youtube,tiktok,instagram.",
    )
    parser.add_argument(
        "--privacy",
        choices=["public", "unlisted", "private"],
        default="public",
        help="Privacidad al publicar (public, unlisted o private).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simula la publicación sin llamar a ninguna API externa.",
    )
    return parser


_VOICE_ALIASES = {
    "andrew": "en-US-AndrewMultilingualNeural",
    "brian": "en-US-BrianMultilingualNeural",
    "ava": "en-US-AvaMultilingualNeural",
    "emma": "en-US-EmmaMultilingualNeural",
    "jorge": "es-MX-JorgeNeural",
    "gonzalo": "es-CO-GonzaloNeural",
    "dalia": "es-MX-DaliaNeural",
    "tomas": "es-AR-TomasNeural",
}


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    args = build_parser().parse_args(argv)
    cfg = load_config()

    if args.check_env:
        report = check_environment(cfg)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    if args.audition_voices:
        from engines.voice.tts import audition_voices
        samples = audition_voices(cfg)
        print(json.dumps(samples, ensure_ascii=False, indent=2))
        return 0

    if args.generate_packs:
        from integrations.social_publisher import write_all_publish_packs
        report = write_all_publish_packs(cfg)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    if args.auth_youtube:
        from integrations.social_publisher import YouTubePublisher
        token_path = YouTubePublisher(cfg).authorize()
        print(json.dumps({"youtube_token_saved": str(token_path)}, ensure_ascii=False, indent=2))
        return 0

    if args.publish or args.publish_all:
        from pathlib import Path
        from integrations.social_publisher import SocialPublisher, find_latest_app_videos

        platforms = [p.strip() for p in args.platforms.split(",") if p.strip()]
        pub = SocialPublisher(cfg)
        if args.publish_all:
            report = pub.publish_all_latest(platforms=platforms, privacy=args.privacy, dry_run=args.dry_run)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
        if args.app not in {"clipcut", "safetune", "streamlite", "video_engine"}:
            print("ERROR: con --publish indica --app clipcut|safetune|streamlite|video_engine", file=sys.stderr)
            return 2
        if args.video_path:
            vp = Path(args.video_path)
        else:
            vp = find_latest_app_videos(cfg.output_dir).get(args.app)  # type: ignore[arg-type]
        if vp is None or not vp.is_file():
            print(f"ERROR: no se encontró MP4 para '{args.app}'. Usa --video RUTA.", file=sys.stderr)
            return 2
        report = pub.publish_video(args.app, vp, platforms=platforms, privacy=args.privacy, dry_run=args.dry_run)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    if args.tts_engine and args.tts_engine != "auto":
        cfg.raw.setdefault("voice", {})["preferred_engine"] = args.tts_engine

    if args.list_projects:
        projects = list_projects(cfg)
        if not projects:
            print("No hay proyectos registrados todavía.")
            return 0
        for p in projects:
            title = p.selected_idea.title if p.selected_idea else "(sin idea)"
            print(f"{p.project_id} | {p.status:9s} | {p.format.value:10s} | {title}")
        return 0

    theme_override = None if args.theme == "auto" else args.theme
    voice_override = None if args.voice == "auto" else _VOICE_ALIASES.get(args.voice, args.voice)
    renderer_override = None if args.renderer == "auto" else args.renderer

    pipeline = AutonomousPipeline(cfg)
    manifest = pipeline.run(
        requested_app=args.app,
        video_format=VideoFormat(args.video_format),
        resume_project_id=args.resume_id,
        force_refresh_trends=args.refresh_trends,
        record_history=not args.no_history,
        theme_override=theme_override,
        voice_override=voice_override,
        renderer_override=renderer_override,
        format_style=args.format_style,
    )

    summary = {
        "project_id": manifest.project_id,
        "status": manifest.status,
        "title": manifest.selected_idea.title if manifest.selected_idea else "",
        "app_key": manifest.selected_idea.app_key if manifest.selected_idea else "",
        "provider_used": manifest.storyboard.provider_used if manifest.storyboard else "",
        "visual_theme": manifest.storyboard.visual_theme if manifest.storyboard else "",
        "voice_persona": manifest.storyboard.voice_persona if manifest.storyboard else "",
        "music_mood": manifest.storyboard.music_mood if manifest.storyboard else "",
        "narrative_archetype": manifest.storyboard.narrative_archetype if manifest.storyboard else "",
        "encoder_used": manifest.encoder_used,
        "output_mp4": manifest.output_mp4,
        "metadata_path": manifest.metadata_path,
        "qc_passed": manifest.qc_report.passed if manifest.qc_report else False,
        "duration_s": manifest.qc_report.duration_s if manifest.qc_report else 0.0,
        "file_size_mb": round((manifest.qc_report.file_size_bytes if manifest.qc_report else 0) / (1024 * 1024), 2),
        "qc_retries": manifest.qc_retries,
    }
    print("\n=== RESULTADO FINAL ===")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if manifest.status == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
