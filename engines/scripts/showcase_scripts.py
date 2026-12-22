from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from core.config import EngineConfig
from core.models import SceneSpec, Storyboard, VideoFormat
from core.truth_base import AppTruth

StudioFormatStyle = Literal["pulso_editorial", "dolor_a_prueba", "joya_interactiva"]

STUDIO_FORMAT_STYLES: tuple[StudioFormatStyle, ...] = (
    "pulso_editorial",
    "dolor_a_prueba",
    "joya_interactiva",
)

APP_DEFAULT_STYLE: dict[str, StudioFormatStyle] = {
    "safetune": "pulso_editorial",
    "streamlite": "dolor_a_prueba",
    "clipcut": "joya_interactiva",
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
    zoom_focus_x: float = 0.50  # 0..1 inside authentic screenshot
    zoom_focus_y: float = 0.50
    zoom_scale: float = 1.0
    cursor_target_x: float | None = None
    cursor_target_y: float | None = None
    callout_label: str = ""
    stamp_text: str = ""
    use_real_app: bool = False
    use_demo_frames: bool = False
    sfx: str = "none"
    music_energy: float = 0.55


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
    return round(min(9.5, max(3.4, words / 2.65 + 0.45)), 2)


def build_showcase_plan(
    app_key: str,
    format_style: StudioFormatStyle,
    cfg: EngineConfig,
    truth_base: dict[str, AppTruth] | None = None,
) -> ShowcasePlan:
    app_meta = cfg.apps.get(app_key, {})
    app_name = app_meta.get("name", app_key.title())
    github_url = app_meta.get("github_url", f"https://github.com/NTMatias/{app_key}")

    if truth_base and app_key in truth_base:
        github_url = truth_base[app_key].github_url or github_url

    # ------------------------------------------------------------------
    # FORMATO A — pulso_editorial (SafeTune)
    # Contraste oscuro <-> papel crema + "CERO MIEDO." + macro-zooms reales
    # ------------------------------------------------------------------
    if format_style == "pulso_editorial":
        beats = [
            ShowcaseBeat(
                index=0,
                scene_id="b0_split_pain",
                beat_kind="split_pain_vs_speed",
                narration="¿Sientes que tu Windows va cada día más lento y lleno de anuncios... pero te da pánico tocar algo y romper tu compu?",
                headline="Windows lento... ¿y miedo a romperlo?",
                badges=["Lento y lleno de anuncios", "Sin romper nada"],
                is_light_bg=False,
                sfx="whoosh",
                music_energy=0.72,
            ),
            ShowcaseBeat(
                index=1,
                scene_id="b1_app_full",
                beat_kind="app_full_hero",
                narration="Para eso existe SafeTune: una app gratis que limpia Windows en segundos y apenas pesa 37 megas en memoria.",
                headline="SafeTune",
                subtext="37.2 MB en memoria · Gratis",
                badges=["Gratis", "37.2 MB RAM", "Windows 10/11"],
                is_light_bg=False,
                use_real_app=True,
                callout_label="37.2 MB en memoria",
                sfx="pop",
                music_energy=0.68,
            ),
            ShowcaseBeat(
                index=2,
                scene_id="b2_flash_macro",
                beat_kind="light_flash_macro_zoom",
                narration="Lo mejor es que no cambia nada a ciegas. Eliges un perfil como PC Modesta y primero ves exactamente qué va a tocar.",
                headline="CERO MIEDO.",
                subtext="Primero ves cada cambio",
                is_light_bg=True,
                use_real_app=True,
                zoom_focus_x=0.78,
                zoom_focus_y=0.38,
                zoom_scale=1.92,
                cursor_target_x=0.90,
                cursor_target_y=0.42,
                callout_label="Simular antes de tocar",
                sfx="riser",
                music_energy=0.76,
            ),
            ShowcaseBeat(
                index=3,
                scene_id="b3_macro_profiles",
                beat_kind="app_pan_showcase",
                narration="Quita anuncios, apaga funciones de IA que nadie pidió y activa modo gaming, todo desde botones claros sin comandos raros.",
                headline="Todo con botones claros",
                subtext="Sin comandos raros",
                badges=["Anti-IA y Privacidad", "Gaming Seguro", "Ultra Clean"],
                is_light_bg=False,
                use_real_app=True,
                zoom_focus_x=0.48,
                zoom_focus_y=0.60,
                zoom_scale=1.55,
                cursor_target_x=0.56,
                cursor_target_y=0.83,
                callout_label="Un botón por perfil",
                sfx="whoosh",
                music_energy=0.66,
            ),
            ShowcaseBeat(
                index=4,
                scene_id="b4_rollback_payoff",
                beat_kind="rollback_shield_payoff",
                narration="Antes de aplicar algo guarda una copia automática. ¿No te gustó un cambio? Lo devuelves todo con un solo clic.",
                headline="Copia automática antes de aplicar",
                subtext="Deshacer en 1 clic",
                badges=["Copia guardada", "Volver atrás en 1 clic", "Código abierto"],
                is_light_bg=True,
                callout_label="100% reversible",
                sfx="chime",
                music_energy=0.70,
            ),
            ShowcaseBeat(
                index=5,
                scene_id="b5_cta",
                beat_kind="editorial_cta",
                narration="Es gratis, sin anuncios y de código abierto. ¿Qué es lo que más te desespera de Windows hoy? Te leo en comentarios.",
                headline="¿Qué te desespera de Windows?",
                subtext="SafeTune · GitHub",
                badges=[github_url.replace("https://", "")],
                is_light_bg=False,
                sfx="pop",
                music_energy=0.55,
            ),
        ]
        return ShowcasePlan(
            format_style=format_style,
            app_key=app_key,
            app_name="SafeTune",
            title="Tu Windows lento... y cómo limpiarlo sin miedo",
            description=f"Limpia Windows sin comandos raros ni miedo a romper nada. Código abierto: {github_url}",
            hashtags=["#Windows", "#SafeTune", "#PCModesta", "#OpenSource", "#Tech"],
            music_mood="clean_lofi",
            accent_hex="#10B981",
            secondary_hex="#F43F5E",
            beats=beats,
            github_url=github_url,
        )

    # ------------------------------------------------------------------
    # FORMATO B — dolor_a_prueba (StreamLite)
    # Simulación de dolor frame 1 + metáfora de tráfico + macro-zoom + demo real
    # ------------------------------------------------------------------
    if format_style == "dolor_a_prueba":
        beats = [
            ShowcaseBeat(
                index=0,
                scene_id="b0_lag_sim",
                beat_kind="lag_window_pain_sim",
                narration="¿Intentas grabar tu pantalla o una partida y tu PC suena como turbina porque el grabador te come media RAM?",
                headline="¿TU GRABADOR FRENA TU PC?",
                subtext="GrabadorPesado.exe — No responde",
                badges=["RAM 88%", "19 FPS"],
                is_light_bg=False,
                sfx="whoosh",
                music_energy=0.82,
            ),
            ShowcaseBeat(
                index=1,
                scene_id="b1_app_reveal",
                beat_kind="app_full_hero_badge",
                narration="Mira StreamLite. Te da un estudio completo para grabar o hacer directos usando solo 33 megas de memoria.",
                headline="STREAMLITE",
                subtext="Solo 33 MB de memoria",
                badges=["33.0 MB RAM", "Grabar + Directo", "Gratis"],
                is_light_bg=False,
                use_real_app=True,
                callout_label="33.0 MB RAM",
                sfx="pop",
                music_energy=0.78,
            ),
            ShowcaseBeat(
                index=2,
                scene_id="b2_highway_analogy",
                beat_kind="highway_analogy_vs",
                narration="Otros programas cargan mil funciones que nunca usas y frenan tu juego. Aquí la señal va directo a tu gráfica, sin rodeos.",
                headline="SIN MIL CAPAS EN MEDIO",
                subtext="Directo a tu gráfica",
                badges=["Otros: fila y pausas", "StreamLite: carril libre"],
                is_light_bg=False,
                sfx="riser",
                music_energy=0.80,
            ),
            ShowcaseBeat(
                index=3,
                scene_id="b3_macro_mixer",
                beat_kind="app_macro_zoom_click",
                narration="Tienes escenas, mezclador de audio en vivo para tu micrófono y botones directos para grabar o transmitir al instante.",
                headline="TODO EN UN SOLO PANEL",
                subtext="Audio en vivo y 1 clic",
                is_light_bg=False,
                use_real_app=True,
                zoom_focus_x=0.60,
                zoom_focus_y=0.78,
                zoom_scale=1.78,
                cursor_target_x=0.87,
                cursor_target_y=0.75,
                callout_label="Iniciar Grabación",
                sfx="pop",
                music_energy=0.74,
            ),
            ShowcaseBeat(
                index=4,
                scene_id="b4_live_demo",
                beat_kind="app_live_demo_chips",
                narration="Funciona fluido incluso en computadoras modestas, sin pedirte una PC de la NASA ni cobrarte suscripciones.",
                headline="FLUIDO EN PC MODESTA",
                subtext="Sin suscripciones ni cuentas",
                badges=["Sin PC de la NASA", "Sin cuentas", "Código abierto"],
                is_light_bg=False,
                use_real_app=True,
                use_demo_frames=True,
                sfx="chime",
                music_energy=0.70,
            ),
            ShowcaseBeat(
                index=5,
                scene_id="b5_cta",
                beat_kind="gamer_cta",
                narration="Guarda este video si tu PC sufre al grabar. ¿Con qué programa grabas tu pantalla hoy?",
                headline="¿CON QUÉ GRABAS HOY?",
                subtext="Guárdalo para después",
                badges=[github_url.replace("https://", "")],
                is_light_bg=False,
                sfx="pop",
                music_energy=0.58,
            ),
        ]
        return ShowcasePlan(
            format_style=format_style,
            app_key=app_key,
            app_name="StreamLite",
            title="¿Tu grabador de pantalla te come media RAM?",
            description=f"Graba pantalla y haz directos con solo 33 MB de RAM. Código abierto: {github_url}",
            hashtags=["#Streaming", "#GamingPC", "#StreamLite", "#Windows", "#LowEndPC"],
            music_mood="upbeat_synth",
            accent_hex="#FF4D2E",
            secondary_hex="#FF9F1C",
            beats=beats,
            github_url=github_url,
        )

    # ------------------------------------------------------------------
    # FORMATO C — joya_interactiva (ClipCut)
    # Error chat real + walkthrough interactivo + sello ✓ LISTO + aviso OJO
    # ------------------------------------------------------------------
    beats = [
        ShowcaseBeat(
            index=0,
            scene_id="b0_chat_error",
            beat_kind="chat_error_pain_hook",
            narration="Grabaste un clip buenísimo, lo vas a mandar por Discord o WhatsApp... y pum: tu archivo es demasiado pesado.",
            headline="Demasiado pesado para enviar",
            subtext="clip_final.mp4 · 48 MB",
            badges=["Límite Discord: 10 MB", "Envío bloqueado"],
            is_light_bg=False,
            sfx="whoosh",
            music_energy=0.76,
        ),
        ShowcaseBeat(
            index=1,
            scene_id="b1_joya_hero",
            beat_kind="app_full_hero_stamps",
            narration="Mira esta joya gratis llamada ClipCut. Recorta y comprime tus videos en tu propia PC, sin marcas de agua y sin subir nada a internet.",
            headline="ClipCut",
            subtext="Tu video no sale de tu PC",
            badges=["GRATIS", "100% LOCAL", "SIN MARCA"],
            is_light_bg=False,
            use_real_app=True,
            callout_label="Todo en tu PC",
            sfx="pop",
            music_energy=0.74,
        ),
        ShowcaseBeat(
            index=2,
            scene_id="b2_macro_discord_stamp",
            beat_kind="app_macro_click_stamp",
            narration="Arrastras tu video, tocas el botón de Discord menos de diez megas o WhatsApp, y el programa calcula todo solo. Un clic y listo.",
            headline="Un clic y entra en Discord",
            subtext="Calcula el tamaño por ti",
            is_light_bg=False,
            use_real_app=True,
            zoom_focus_x=0.78,
            zoom_focus_y=0.28,
            zoom_scale=1.92,
            cursor_target_x=0.88,
            cursor_target_y=0.22,
            callout_label="Discord <10 MB",
            stamp_text="LISTO (9.5 MB)",
            sfx="chime",
            music_energy=0.78,
        ),
        ShowcaseBeat(
            index=3,
            scene_id="b3_macro_vertical",
            beat_kind="app_macro_reels_trick",
            narration="Y tiene un truco buenísimo: también convierte cualquier clip a vertical para TikTok o Reels, cambia la velocidad y recorta al instante sin perder calidad.",
            headline="Y tiene un truco extra",
            subtext="Vertical 9:16, velocidad y recorte",
            badges=["TikTok / Reels 9:16", "Velocidad 0.5x–2x"],
            is_light_bg=False,
            use_real_app=True,
            zoom_focus_x=0.78,
            zoom_focus_y=0.61,
            zoom_scale=1.88,
            cursor_target_x=0.74,
            cursor_target_y=0.60,
            callout_label="Vertical 9:16",
            sfx="whoosh",
            music_energy=0.76,
        ),
        ShowcaseBeat(
            index=4,
            scene_id="b4_ojo_caveat",
            beat_kind="ojo_honest_caveat",
            narration="Pero ojo: es exclusiva para Windows y necesita FFmpeg instalado. A cambio no tiene anuncios, no te pide cuenta y es código abierto.",
            headline="Pero OJO",
            subtext="Lo bueno y lo que debes saber",
            badges=["Solo Windows", "Requiere FFmpeg", "Sin anuncios ni cuenta"],
            is_light_bg=False,
            sfx="pop",
            music_energy=0.62,
        ),
        ShowcaseBeat(
            index=5,
            scene_id="b5_cta",
            beat_kind="joya_cta",
            narration="Guarda este video para cuando Discord te vuelva a rechazar un clip. ¿Qué otra app pesada quieres que reemplacemos?",
            headline="Guárdalo para tu próximo clip",
            subtext="¿Qué app reemplazamos?",
            badges=[github_url.replace("https://", "")],
            is_light_bg=False,
            sfx="pop",
            music_energy=0.55,
        ),
    ]
    return ShowcasePlan(
        format_style=format_style,
        app_key=app_key,
        app_name="ClipCut",
        title="Cuando Discord te rechaza un clip por pesar demasiado",
        description=f"Recorta y comprime videos para Discord y WhatsApp sin marcas de agua. Código abierto: {github_url}",
        hashtags=["#Discord", "#WhatsApp", "#ClipCut", "#EdicionDeVideo", "#Gratis"],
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
