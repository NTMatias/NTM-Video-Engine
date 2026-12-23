from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from core.config import EngineConfig
from core.models import SceneSpec, Storyboard, VideoFormat
from core.truth_base import AppTruth

StudioFormatStyle = Literal["pulso_editorial", "dolor_a_prueba", "joya_interactiva", "motor_autonomo"]

STUDIO_FORMAT_STYLES: tuple[StudioFormatStyle, ...] = (
    "pulso_editorial",
    "dolor_a_prueba",
    "joya_interactiva",
    "motor_autonomo",
)

APP_DEFAULT_STYLE: dict[str, StudioFormatStyle] = {
    "safetune": "pulso_editorial",
    "streamlite": "dolor_a_prueba",
    "clipcut": "joya_interactiva",
    "video_engine": "motor_autonomo",
}

FORBIDDEN_JARGON_TERMS: tuple[str, ...] = (
    "hkcu",
    "hklm",
    "dshow",
    "rtbufsize",
    "audio_buffer_size",
    "dry-run",
    "dry run",
    "registry key",
    "clave del registro",
)


@dataclass
class ShowcaseBeat:
    index: int
    scene_id: str
    beat_kind: str
    narration: str
    headline: str
    subtext: str = ""
    badges: list[str] = field(default_factory=list)
    is_light_bg: bool = False
    crop_key: str = ""  # "presets" | "transform" | "profiles" | "controls"
    callout_label: str = ""
    stamp_text: str = ""
    use_real_app: bool = False
    use_demo_frames: bool = False
    sfx: str = "none"
    music_energy: float = 0.65


@dataclass
class ShowcasePlan:
    format_style: StudioFormatStyle
    app_key: str
    app_name: str
    title: str
    description: str
    hashtags: list[str]
    music_mood: str
    accent_hex: str
    secondary_hex: str
    beats: list[ShowcaseBeat]
    github_url: str


def resolve_studio_style(app_key: str, requested_style: str = "auto") -> StudioFormatStyle:
    s = (requested_style or "auto").strip().lower()
    if s in STUDIO_FORMAT_STYLES:
        return s  # type: ignore[return-value]
    return APP_DEFAULT_STYLE.get(app_key, "pulso_editorial")


def _estimate_duration_s(narration: str) -> float:
    words = max(1, len(narration.split()))
    return round(min(7.0, max(2.8, words / 3.0 + 0.35)), 2)


def build_showcase_plan(
    app_key: str,
    format_style: StudioFormatStyle,
    cfg: EngineConfig,
    truth_base: dict[str, AppTruth] | None = None,
) -> ShowcasePlan:
    app_meta = cfg.apps.get(app_key, {})
    github_url = app_meta.get("github_url", f"https://github.com/NTMatias/{app_key}")
    if truth_base and app_key in truth_base:
        github_url = truth_base[app_key].github_url or github_url

    # ------------------------------------------------------------------
    # FORMATO A — pulso_editorial (SafeTune) ~29s, descarga directa
    # ------------------------------------------------------------------
    if format_style == "pulso_editorial":
        beats = [
            ShowcaseBeat(
                index=0,
                scene_id="b0_split_pain",
                beat_kind="split_pain_vs_speed",
                narration="¡Tu Windows va lentísimo y lleno de anuncios... pero te da pánico romper algo!",
                headline="¿Windows lento y anuncios?",
                badges=["Lento y saturado", "Sin romper nada"],
                sfx="whoosh",
                music_energy=0.80,
            ),
            ShowcaseBeat(
                index=1,
                scene_id="b1_app_full",
                beat_kind="app_full_hero",
                narration="¡Mira SafeTune! Limpia tu PC en segundos y apenas pesa 37 megas.",
                headline="SafeTune",
                subtext="37.2 MB en memoria · Gratis",
                badges=["Gratis", "37.2 MB RAM", "Windows 10/11"],
                use_real_app=True,
                callout_label="37.2 MB RAM",
                sfx="pop",
                music_energy=0.78,
            ),
            ShowcaseBeat(
                index=2,
                scene_id="b2_flash_macro",
                beat_kind="light_flash_macro_zoom",
                narration="Eliges un perfil, miras cada cambio... ¡y no toca nada a ciegas!",
                headline="CERO MIEDO.",
                subtext="Ves cada cambio antes",
                is_light_bg=True,
                use_real_app=True,
                crop_key="profiles",
                callout_label="Simular primero",
                sfx="riser",
                music_energy=0.84,
            ),
            ShowcaseBeat(
                index=3,
                scene_id="b3_macro_profiles",
                beat_kind="app_pan_showcase",
                narration="¡Quita anuncios, apaga IA molesta y activa modo gaming con un clic!",
                headline="Botones claros, cero trucos",
                badges=["Anti-IA", "Gaming Seguro", "Ultra Clean"],
                use_real_app=True,
                crop_key="profiles",
                sfx="whoosh",
                music_energy=0.76,
            ),
            ShowcaseBeat(
                index=4,
                scene_id="b4_rollback_payoff",
                beat_kind="rollback_shield_payoff",
                narration="Guarda copia automática. ¿No te gustó? ¡Lo devuelves con un clic!",
                headline="100% reversible en 1 clic",
                subtext="Deshacer en 1 clic",
                badges=["Copia automática", "Código abierto"],
                is_light_bg=True,
                sfx="chime",
                music_energy=0.78,
            ),
            ShowcaseBeat(
                index=5,
                scene_id="b5_cta",
                beat_kind="editorial_cta",
                narration="¡Descárgala gratis en el link del perfil y dale nueva vida a tu PC!",
                headline="Descárgala gratis hoy",
                subtext="Link en el perfil",
                badges=[github_url.replace("https://", "")],
                sfx="pop",
                music_energy=0.65,
            ),
        ]
        return ShowcasePlan(
            format_style=format_style,
            app_key=app_key,
            app_name="SafeTune",
            title="Windows lento y anuncios: límpialo sin miedo",
            description=f"SafeTune gratis y código abierto: {github_url}",
            hashtags=["#Windows", "#SafeTune", "#PCModesta", "#DescargaGratis"],
            music_mood="clean_lofi",
            accent_hex="#10B981",
            secondary_hex="#F43F5E",
            beats=beats,
            github_url=github_url,
        )

    # ------------------------------------------------------------------
    # FORMATO B — dolor_a_prueba (StreamLite) ~29s, descarga directa
    # ------------------------------------------------------------------
    if format_style == "dolor_a_prueba":
        beats = [
            ShowcaseBeat(
                index=0,
                scene_id="b0_lag_sim",
                beat_kind="lag_window_pain_sim",
                narration="¡¿Grabas tu pantalla y tu PC suena como turbina comiéndose media RAM?!",
                headline="¿TU GRABADOR FRENA TODO?",
                subtext="GrabadorPesado.exe — No responde",
                badges=["RAM 88%", "19 FPS"],
                sfx="whoosh",
                music_energy=0.88,
            ),
            ShowcaseBeat(
                index=1,
                scene_id="b1_app_reveal",
                beat_kind="app_full_hero_badge",
                narration="¡Prueba StreamLite! Graba y transmite con solo 33 megas de memoria.",
                headline="STREAMLITE",
                subtext="Solo 33 MB de memoria",
                badges=["33.0 MB RAM", "Grabar + Directo", "Gratis"],
                use_real_app=True,
                callout_label="33.0 MB RAM",
                sfx="pop",
                music_energy=0.84,
            ),
            ShowcaseBeat(
                index=2,
                scene_id="b2_highway_analogy",
                beat_kind="highway_analogy_vs",
                narration="Otros meten mil capas lentas. ¡Aquí va directo a tu gráfica, sin frenos!",
                headline="DIRECTO, SIN FRENOS",
                badges=["Otros: pausa", "StreamLite: fluido"],
                sfx="riser",
                music_energy=0.86,
            ),
            ShowcaseBeat(
                index=3,
                scene_id="b3_macro_mixer",
                beat_kind="app_macro_zoom_click",
                narration="¡Mezclador en vivo, escenas y un botón gigante para grabar ya!",
                headline="GRABA EN UN CLIC",
                use_real_app=True,
                crop_key="controls",
                callout_label="Iniciar Grabación",
                sfx="pop",
                music_energy=0.80,
            ),
            ShowcaseBeat(
                index=4,
                scene_id="b4_live_demo",
                beat_kind="app_live_demo_chips",
                narration="Fluido en PC modestas, ¡sin cuentas ni pagar suscripciones!",
                headline="SIN PC DE LA NASA",
                badges=["Gratis", "Sin cuentas", "Código abierto"],
                use_real_app=True,
                use_demo_frames=True,
                sfx="chime",
                music_energy=0.76,
            ),
            ShowcaseBeat(
                index=5,
                scene_id="b5_cta",
                beat_kind="gamer_cta",
                narration="¡Descárgalo gratis en el perfil antes de tu próxima partida!",
                headline="¡DESCÁRGALO GRATIS!",
                subtext="Link en el perfil",
                badges=[github_url.replace("https://", "")],
                sfx="pop",
                music_energy=0.68,
            ),
        ]
        return ShowcasePlan(
            format_style=format_style,
            app_key=app_key,
            app_name="StreamLite",
            title="Graba tu pantalla sin que tu PC suene como turbina",
            description=f"StreamLite gratis y código abierto: {github_url}",
            hashtags=["#Streaming", "#GamingPC", "#StreamLite", "#Windows"],
            music_mood="upbeat_synth",
            accent_hex="#FF4D2E",
            secondary_hex="#FF9F1C",
            beats=beats,
            github_url=github_url,
        )

    # ------------------------------------------------------------------
    # FORMATO D — motor_autonomo (NTM Video Engine) ~29s, meta showcase
    # ------------------------------------------------------------------
    if format_style == "motor_autonomo":
        ve_url = "https://github.com/NTMatias/NTM-Video-Engine"
        beats = [
            ShowcaseBeat(
                index=0,
                scene_id="b0_meta_terminal",
                beat_kind="ve_meta_terminal_hook",
                narration="¡¿Y si te digo que ESTE video completo lo creó un solo comando en mi PC?!",
                headline="¿ESTE VIDEO? UN SOLO COMANDO",
                subtext="python main.py --mode autonomous",
                badges=["100% POR CÓDIGO"],
                sfx="whoosh",
                music_energy=0.88,
            ),
            ShowcaseBeat(
                index=1,
                scene_id="b1_pipeline_nodes",
                beat_kind="ve_pipeline_nodes",
                narration="¡Mira NTM Video Engine! Investiga el tema, escribe el guion y crea la voz y efectos solo.",
                headline="NTM VIDEO ENGINE",
                subtext="De idea a MP4 sin editar",
                badges=["1. Investiga", "2. Guion + Escenas", "3. Voz + 70 SFX", "4. Render + QC"],
                sfx="pop",
                music_energy=0.86,
            ),
            ShowcaseBeat(
                index=2,
                scene_id="b2_real_outputs",
                beat_kind="ve_real_outputs_showcase",
                narration="¡Pone animaciones, subtítulos al ritmo de la voz y capturas reales de tus apps!",
                headline="HECHO POR EL MOTOR",
                badges=["Animaciones GSAP", "Subtítulos exactos", "Capturas reales"],
                use_real_app=True,
                sfx="riser",
                music_energy=0.84,
            ),
            ShowcaseBeat(
                index=3,
                scene_id="b3_qc_autopilot",
                beat_kind="ve_qc_autopilot",
                narration="Antes de terminar, revisa diez pruebas de calidad para que salga listo sin fallos.",
                headline="CONTROL DE CALIDAD 10/10",
                badges=["1080x1920 30 FPS", "Audio -14 LUFS", "Sin pantallas negras", "Gate G5 Visual"],
                stamp_text="QC 10/10 APROBADO",
                sfx="pop",
                music_energy=0.82,
            ),
            ShowcaseBeat(
                index=4,
                scene_id="b4_honest_stack",
                beat_kind="ve_honest_stack",
                narration="Corre en Windows con Python y FFmpeg, usa voces gratis o ElevenLabs y es código abierto.",
                headline="LISTO PARA USAR",
                badges=["Windows + Python + FFmpeg", "Voces gratis o ElevenLabs", "Packs para Shorts, TikTok y Reels"],
                sfx="chime",
                music_energy=0.78,
            ),
            ShowcaseBeat(
                index=5,
                scene_id="b5_cta",
                beat_kind="ve_cta",
                narration="¡Pruébalo gratis en GitHub, clónalo hoy y empieza a crear tus videos en piloto automático!",
                headline="¡AUTOMATIZA TUS VIDEOS!",
                subtext="Link en el perfil",
                badges=[ve_url.replace("https://", "")],
                sfx="pop",
                music_energy=0.72,
            ),
        ]
        return ShowcasePlan(
            format_style=format_style,
            app_key=app_key,
            app_name="NTM Video Engine",
            title="Este video lo hizo un solo comando: NTM Video Engine",
            description=f"NTM Video Engine gratis y open source: {ve_url}",
            hashtags=["#Automatizacion", "#Python", "#FFmpeg", "#IA", "#OpenSource", "#NTMSoft"],
            music_mood="upbeat_synth",
            accent_hex="#8B5CF6",
            secondary_hex="#22D3EE",
            beats=beats,
            github_url=ve_url,
        )

    # ------------------------------------------------------------------
    # FORMATO C — joya_interactiva (ClipCut) ~29s, descarga directa
    # ------------------------------------------------------------------
    beats = [
        ShowcaseBeat(
            index=0,
            scene_id="b0_chat_error",
            beat_kind="chat_error_pain_hook",
            narration="¡¿Discord te volvió a rechazar un clip por pesar demasiado?! ¡Qué rabia!",
            headline="¡Rechazado por pesado!",
            subtext="clip_final.mp4 · 48 MB",
            badges=["Límite Discord: 10 MB", "Bloqueado"],
            sfx="whoosh",
            music_energy=0.84,
        ),
        ShowcaseBeat(
            index=1,
            scene_id="b1_joya_hero",
            beat_kind="app_full_hero_stamps",
            narration="¡Mira ClipCut! Recorta y comprime videos en tu PC, gratis y sin marcas de agua.",
            headline="ClipCut",
            subtext="Directo en tu PC · Gratis",
            badges=["GRATIS", "100% LOCAL", "SIN MARCA"],
            use_real_app=True,
            callout_label="Sin subir nada",
            sfx="pop",
            music_energy=0.82,
        ),
        ShowcaseBeat(
            index=2,
            scene_id="b2_macro_discord_stamp",
            beat_kind="app_macro_click_stamp",
            narration="Arrastras tu video, tocas Discord menos de diez megas... ¡un clic y listo!",
            headline="¡Un clic y entra ya!",
            use_real_app=True,
            crop_key="presets",
            callout_label="Discord <10 MB",
            stamp_text="LISTO (9.5 MB)",
            sfx="chime",
            music_energy=0.86,
        ),
        ShowcaseBeat(
            index=3,
            scene_id="b3_macro_vertical",
            beat_kind="app_macro_reels_trick",
            narration="¿Y lo mejor? ¡También lo pasa a vertical para TikTok y acelera el clip al instante!",
            headline="¡Truco para TikTok!",
            badges=["Vertical 9:16", "Velocidad 2x"],
            use_real_app=True,
            crop_key="transform",
            callout_label="Vertical 9:16",
            sfx="whoosh",
            music_energy=0.84,
        ),
        ShowcaseBeat(
            index=4,
            scene_id="b4_ojo_caveat",
            beat_kind="ojo_honest_caveat",
            narration="Sin anuncios, sin cuentas y sin subir tus archivos. Solo Windows y FFmpeg.",
            headline="Pero OJO",
            badges=["Solo Windows", "Requiere FFmpeg", "Gratis y sin anuncios"],
            sfx="pop",
            music_energy=0.72,
        ),
        ShowcaseBeat(
            index=5,
            scene_id="b5_cta",
            beat_kind="joya_cta",
            narration="¡Descárgala gratis en el link del perfil y guárdalo para tu próximo clip!",
            headline="¡Descárgala gratis ahora!",
            subtext="Link en el perfil",
            badges=[github_url.replace("https://", "")],
            sfx="pop",
            music_energy=0.68,
        ),
    ]
    return ShowcasePlan(
        format_style=format_style,
        app_key=app_key,
        app_name="ClipCut",
        title="Discord te rechazó el clip? Arréglalo en 1 clic",
        description=f"ClipCut gratis y código abierto: {github_url}",
        hashtags=["#Discord", "#WhatsApp", "#ClipCut", "#TikTok", "#Gratis"],
        music_mood="minimal_tech",
        accent_hex="#38BDF8",
        secondary_hex="#22C55E",
        beats=beats,
        github_url=github_url,
    )


def showcase_plan_to_storyboard(plan: ShowcasePlan, video_format: VideoFormat) -> Storyboard:
    scenes: list[SceneSpec] = []
    for b in plan.beats:
        vtype = "cta_card" if b.index == len(plan.beats) - 1 else (
            "app_demo_video" if b.use_demo_frames else (
                "app_showcase" if b.use_real_app else (
                    "hook_kinetic" if b.index == 0 else "feature_grid"
                )
            )
        )
        sfx_val = b.sfx if b.sfx in ("none", "whoosh", "pop", "riser", "chime") else "none"
        scenes.append(
            SceneSpec(
                index=b.index,
                scene_id=b.scene_id,
                narration=b.narration,
                estimated_duration_s=_estimate_duration_s(b.narration),
                on_screen_title=b.headline,
                on_screen_bullets=list(b.badges),
                visual_type=vtype,  # type: ignore[arg-type]
                transition="slideleft",
                sfx=sfx_val,  # type: ignore[arg-type]
                music_energy=b.music_energy,
                accent_color=plan.accent_hex,
                secondary_color=plan.secondary_hex,
                app_key=plan.app_key,
                source_refs=[plan.github_url],
                voice_pitch="+0Hz",
                voice_rate="+2%",
                callout_tag=b.callout_label,
            )
        )
    return Storyboard(
        idea_id=f"v4_{plan.format_style}_{plan.app_key}",
        title=plan.title,
        description=plan.description,
        hashtags=plan.hashtags,
        app_key=plan.app_key,
        format=video_format,
        provider_used=f"showcase:{plan.format_style}",
        music_mood=plan.music_mood,
        visual_theme=plan.format_style,
        voice_persona="elevenlabs",
        narrative_archetype=plan.format_style,
        scenes=scenes,
        cta_url=plan.github_url,
    )
