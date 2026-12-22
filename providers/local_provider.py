from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from core.models import (
    IdeaCandidate,
    IdeaScoreBreakdown,
    ResearchBrief,
    SceneSpec,
    SfxType,
    Storyboard,
    TransitionType,
    TrendItem,
    VideoFormat,
    VisualType,
)
from core.truth_base import AppTruth
from providers.base import AIProvider


@dataclass
class SceneTemplate:
    scene_id: str
    narration: str
    on_screen_title: str
    visual_type: VisualType
    on_screen_bullets: list[str] = field(default_factory=list)
    terminal_lines: list[str] = field(default_factory=list)
    metric_value: str = ""
    metric_label: str = ""
    animation: str = "ease_out_up"
    transition: TransitionType = "fade"
    sfx: SfxType = "none"
    music_energy: float = 0.5


@dataclass
class AngleBlueprint:
    slug: str
    app_key: str
    angle: str
    title: str
    hook: str
    core_promise: str
    target_audience: str
    music_mood: str
    hashtags: list[str]
    keywords: list[str]
    base_scores: dict[str, float]
    scenes: list[SceneTemplate]
    extra_horizontal_scene: SceneTemplate | None = None
    cta_url: str = ""


def _estimate_duration_s(text: str, words_per_s: float = 2.6, min_s: float = 2.4, max_s: float = 7.5) -> float:
    words = len(text.split())
    raw = words / words_per_s + 0.35
    return round(min(max_s, max(min_s, raw)), 2)


def _fmt(text: str, ctx: dict[str, Any]) -> str:
    try:
        return text.format(**ctx)
    except Exception:
        return text


def _build_blueprints() -> list[AngleBlueprint]:
    """Curated, strictly grounded Spanish (LATAM) blueprints with real Shorts/Reels pacing."""
    return [
        # ------------------------------------------------------------------
        # SAFETUNE (3 distinct angles)
        # ------------------------------------------------------------------
        AngleBlueprint(
            slug="safetune_taskbar_endtask",
            app_key="safetune",
            angle="Función oculta TaskbarEndTask, MenuShowDelay=0 y Reiniciar Explorer",
            title="La función oculta de Windows 11 para cerrar apps colgadas",
            hook="¿Sabías que Windows 11 esconde un botón para matar apps desde la barra?",
            core_promise="Activar TaskbarEndTask, quitar retraso de menús y reiniciar Explorer en segundos con SafeTune.",
            target_audience="Usuarios de Windows 11 que buscan respuesta más rápida sin romper el sistema",
            music_mood="minimal_tech",
            hashtags=["#Windows11", "#SafeTune", "#OpenSource", "#Rust", "#PC"],
            keywords=["windows", "taskbar", "explorer", "menu", "latency", "registry", "microsoft", "desktop"],
            base_scores={
                "interest": 9.3,
                "originality": 9.0,
                "utility": 9.2,
                "demo_ease": 9.1,
                "retention": 9.2,
                "audience_fit": 9.4,
                "resource_availability": 9.5,
                "verifiability": 9.6,
            },
            scenes=[
                SceneTemplate(
                    scene_id="st1_hook",
                    narration="Windows 11 esconde un botón para cerrar apps colgadas directo desde la barra.",
                    on_screen_title="Truco oculto Windows 11",
                    visual_type="hook_kinetic",
                    on_screen_bullets=["Clic derecho → Finalizar tarea"],
                    animation="pop_in",
                    transition="fade",
                    sfx="riser",
                    music_energy=0.78,
                ),
                SceneTemplate(
                    scene_id="st1_terminal",
                    narration="Solo cambia TaskbarEndTask a uno y MenuShowDelay a cero en HKCU.",
                    on_screen_title="Dos claves en HKCU",
                    visual_type="terminal_demo",
                    terminal_lines=[
                        r"HKCU\...\TaskbarDeveloperSettings\TaskbarEndTask = 1",
                        r'HKCU\Control Panel\Desktop\MenuShowDelay = "0"',
                        "// Ambos cambios son reversibles",
                    ],
                    animation="type_reveal",
                    transition="slideleft",
                    sfx="pop",
                    music_energy=0.62,
                ),
                SceneTemplate(
                    scene_id="st1_metric",
                    narration="MenuShowDelay baja de cuatrocientos milisegundos a cero para abrir menús sin espera.",
                    on_screen_title="Menús sin retraso",
                    visual_type="metric_highlight",
                    metric_value="0 ms",
                    metric_label="MenuShowDelay en el registro",
                    animation="scale_punch",
                    transition="smoothup",
                    sfx="whoosh",
                    music_energy=0.66,
                ),
                SceneTemplate(
                    scene_id="st1_grid",
                    narration="SafeTune aplica ambos tweaks y trae botón para reiniciar explorer punto exe.",
                    on_screen_title="Herramientas Pro integradas",
                    visual_type="feature_grid",
                    on_screen_bullets=[
                        "Reiniciar explorer.exe",
                        "Limpiar carpeta %TEMP%",
                        "Vaciar caché DNS",
                        "Planes de energía",
                    ],
                    animation="stagger_cards",
                    transition="wipeleft",
                    sfx="pop",
                    music_energy=0.58,
                ),
                SceneTemplate(
                    scene_id="st1_showcase",
                    narration="Está hecho en Rust con iced cero trece y guarda snapshot antes de tocar nada.",
                    on_screen_title="SafeTune v{st_version}",
                    visual_type="app_showcase",
                    on_screen_bullets=[
                        "{st_tweaks} tweaks auditables",
                        "Sin modificar kernel ni BIOS",
                        "Licencia MIT en GitHub",
                    ],
                    animation="ease_out_up",
                    transition="dissolve",
                    sfx="none",
                    music_energy=0.54,
                ),
                SceneTemplate(
                    scene_id="st1_cta",
                    narration="Revisa el código abierto de SafeTune en GitHub y pruébalo con Dry-Run.",
                    on_screen_title="Descárgalo en GitHub",
                    visual_type="cta_card",
                    on_screen_bullets=["github.com/NTMatias/safetune", "Gratis · Open Source · MIT"],
                    animation="ease_out_up",
                    transition="fade",
                    sfx="chime",
                    music_energy=0.70,
                ),
            ],
            extra_horizontal_scene=SceneTemplate(
                scene_id="st1_compare",
                narration="A diferencia de scripts ciegos, aquí ves cada clave HKCU antes y puedes revertirla.",
                on_screen_title="Script ciego vs SafeTune",
                visual_type="comparison_split",
                on_screen_bullets=[
                    "Script ciego: cambios sin respaldo",
                    "SafeTune: Dry-Run + snapshot JSON",
                ],
                animation="split_slide",
                transition="slideleft",
                sfx="whoosh",
                music_energy=0.60,
            ),
        ),
        AngleBlueprint(
            slug="safetune_reversible_dryrun",
            app_key="safetune",
            angle="Optimizador reversible con Dry-Run, snapshots JSON y manejo seguro de Admin",
            title="Optimizar Windows sin miedo a romper nada: Dry-Run y snapshots",
            hook="¿Te da miedo correr scripts raros para optimizar Windows?",
            core_promise="Simular cada tweak con Dry-Run, guardar snapshot JSON y omitir cambios de Admin si no los necesitas.",
            target_audience="Usuarios cuidadosos y power users de Windows 10/11",
            music_mood="focus_pulse",
            hashtags=["#SafeTune", "#WindowsTips", "#Privacidad", "#OpenSource", "#Rust"],
            keywords=["privacy", "windows", "copilot", "recall", "backup", "security", "debloat", "admin"],
            base_scores={
                "interest": 8.9,
                "originality": 8.8,
                "utility": 9.4,
                "demo_ease": 8.9,
                "retention": 8.8,
                "audience_fit": 9.2,
                "resource_availability": 9.5,
                "verifiability": 9.7,
            },
            scenes=[
                SceneTemplate(
                    scene_id="st2_hook",
                    narration="¿Te da miedo correr scripts de internet para optimizar Windows?",
                    on_screen_title="Optimiza sin romper",
                    visual_type="hook_kinetic",
                    on_screen_bullets=["Todo cambio es reversible"],
                    animation="pop_in",
                    transition="fade",
                    sfx="riser",
                    music_energy=0.76,
                ),
                SceneTemplate(
                    scene_id="st2_compare",
                    narration="Los scripts comunes tocan servicios críticos; SafeTune simula primero en Dry-Run.",
                    on_screen_title="Script vs SafeTune",
                    visual_type="comparison_split",
                    on_screen_bullets=[
                        "Script: aplica cambios a ciegas",
                        "SafeTune: Dry-Run + rollback JSON",
                    ],
                    animation="split_slide",
                    transition="slideleft",
                    sfx="whoosh",
                    music_energy=0.64,
                ),
                SceneTemplate(
                    scene_id="st2_metric",
                    narration="Son {st_tweaks} tweaks en HKCU divididos en cinco perfiles listos para usar.",
                    on_screen_title="Tweaks auditables",
                    visual_type="metric_highlight",
                    metric_value="{st_tweaks}",
                    metric_label="tweaks reversibles en HKCU",
                    animation="scale_punch",
                    transition="smoothup",
                    sfx="pop",
                    music_energy=0.62,
                ),
                SceneTemplate(
                    scene_id="st2_grid",
                    narration="Incluye perfiles de Privacidad, PC Modesta, Gaming Seguro, Power User y Ultra Clean.",
                    on_screen_title="5 perfiles curados",
                    visual_type="feature_grid",
                    on_screen_bullets=[
                        "Anti-IA y Privacidad",
                        "PC Modesta",
                        "Gaming Seguro",
                        "Ultra Clean",
                    ],
                    animation="stagger_cards",
                    transition="wipeleft",
                    sfx="pop",
                    music_energy=0.58,
                ),
                SceneTemplate(
                    scene_id="st2_terminal",
                    narration="Solo dos políticas de Recall y Copilot piden Admin; si no, se omiten seguras.",
                    on_screen_title="Privilegios seguros",
                    visual_type="terminal_demo",
                    terminal_lines=[
                        "// Modo Estándar: omite 2 políticas HKLM",
                        "// Snapshot guardado en JSON local",
                        "// Restore: 1 clic revierte todo",
                    ],
                    animation="type_reveal",
                    transition="dissolve",
                    sfx="none",
                    music_energy=0.52,
                ),
                SceneTemplate(
                    scene_id="st2_showcase",
                    narration="No promete duplicar FPS: mejora respuesta de interfaz, privacidad y control real.",
                    on_screen_title="Honesto y transparente",
                    visual_type="app_showcase",
                    on_screen_bullets=[
                        "Sin cambios en BIOS ni kernel",
                        "Gestor de inicio reversible",
                        "Rust + iced 0.13",
                    ],
                    animation="ease_out_up",
                    transition="slideleft",
                    sfx="none",
                    music_energy=0.55,
                ),
                SceneTemplate(
                    scene_id="st2_cta",
                    narration="Audita el código de SafeTune gratis en GitHub antes de ejecutarlo.",
                    on_screen_title="Código abierto MIT",
                    visual_type="cta_card",
                    on_screen_bullets=["github.com/NTMatias/safetune", "Reversible · Dry-Run"],
                    animation="ease_out_up",
                    transition="fade",
                    sfx="chime",
                    music_energy=0.70,
                ),
            ],
        ),
        AngleBlueprint(
            slug="safetune_winget_apps",
            app_key="safetune",
            angle="Apps Recomendadas: 12 utilidades ligeras con winget en 1 clic",
            title="12 apps ligeras para Windows instalables en 1 clic con winget",
            hook="Deja de buscar instaladores llenos de anuncios cuando estrenas Windows.",
            core_promise="Instalar 12 utilidades ligeras y seguras usando winget directo desde SafeTune.",
            target_audience="Usuarios que formatean su PC o arman un setup limpio",
            music_mood="upbeat_clean",
            hashtags=["#winget", "#Windows", "#SafeTune", "#UtilidadesPC", "#OpenSource"],
            keywords=["winget", "installer", "tools", "windows", "setup", "utilities", "bloat", "apps"],
            base_scores={
                "interest": 8.8,
                "originality": 8.4,
                "utility": 9.3,
                "demo_ease": 9.2,
                "retention": 8.7,
                "audience_fit": 9.1,
                "resource_availability": 9.5,
                "verifiability": 9.5,
            },
            scenes=[
                SceneTemplate(
                    scene_id="st3_hook",
                    narration="Deja de bajar instaladores llenos de anuncios cada vez que formateas tu PC.",
                    on_screen_title="Instala limpio con winget",
                    visual_type="hook_kinetic",
                    on_screen_bullets=["Sin webs llenas de anuncios"],
                    animation="pop_in",
                    transition="fade",
                    sfx="riser",
                    music_energy=0.77,
                ),
                SceneTemplate(
                    scene_id="st3_metric",
                    narration="SafeTune reúne {st_winget} utilidades ligeras listas para instalar en un solo clic.",
                    on_screen_title="Apps verificadas",
                    visual_type="metric_highlight",
                    metric_value="{st_winget}",
                    metric_label="utilidades ligeras vía winget",
                    animation="scale_punch",
                    transition="smoothup",
                    sfx="whoosh",
                    music_energy=0.65,
                ),
                SceneTemplate(
                    scene_id="st3_terminal",
                    narration="Por debajo ejecuta winget oficial desde tu sistema, sin empaquetar binarios raros.",
                    on_screen_title="Directo desde winget",
                    visual_type="terminal_demo",
                    terminal_lines=[
                        "// src/recommended.rs — {st_winget} apps",
                        "winget install --id <paquete> -e",
                        "// Lista blanca segura de Appx",
                    ],
                    animation="type_reveal",
                    transition="slideleft",
                    sfx="pop",
                    music_energy=0.58,
                ),
                SceneTemplate(
                    scene_id="st3_grid",
                    narration="Además limpia archivos temporales, vacía DNS y controla qué programas arrancan solos.",
                    on_screen_title="Todo en una ventana",
                    visual_type="feature_grid",
                    on_screen_bullets=[
                        "Apps Recomendadas",
                        "Inicio reversible",
                        "Limpieza %TEMP%",
                        "Planes de energía",
                    ],
                    animation="stagger_cards",
                    transition="wipeleft",
                    sfx="pop",
                    music_energy=0.56,
                ),
                SceneTemplate(
                    scene_id="st3_showcase",
                    narration="Una sola app nativa en Rust, ligera y con licencia abierta MIT.",
                    on_screen_title="SafeTune v{st_version}",
                    visual_type="app_showcase",
                    on_screen_bullets=[
                        "Interfaz iced 0.13 (wgpu)",
                        "Sin telemetría ni anuncios",
                        "Código en GitHub",
                    ],
                    animation="ease_out_up",
                    transition="dissolve",
                    sfx="none",
                    music_energy=0.54,
                ),
                SceneTemplate(
                    scene_id="st3_cta",
                    narration="Encuéntralo en GitHub y arma tu Windows limpio en minutos.",
                    on_screen_title="NTMatias/safetune",
                    visual_type="cta_card",
                    on_screen_bullets=["github.com/NTMatias/safetune", "Gratis · MIT"],
                    animation="ease_out_up",
                    transition="fade",
                    sfx="chime",
                    music_energy=0.70,
                ),
            ],
            extra_horizontal_scene=SceneTemplate(
                scene_id="st3_compare",
                narration="En vez de abrir diez pestañas para instalar tus básicos, lanzas todo desde winget.",
                on_screen_title="Webs vs winget en SafeTune",
                visual_type="comparison_split",
                on_screen_bullets=[
                    "Manual: buscar, descargar y evitar adware",
                    "SafeTune: 1 clic con fuente oficial winget",
                ],
                animation="split_slide",
                transition="slideleft",
                sfx="whoosh",
                music_energy=0.60,
            ),
        ),
        # ------------------------------------------------------------------
        # STREAMLITE (3 distinct angles)
        # ------------------------------------------------------------------
        AngleBlueprint(
            slug="streamlite_minimal_obs",
            app_key="streamlite",
            angle="Grabador y stream minimalista estilo OBS con vista previa GDI y VU meters Core Audio",
            title="¿Un grabador minimalista estilo OBS escrito en Rust?",
            hook="Si solo quieres grabar tu pantalla sin perderte entre cien menús, mira esto.",
            core_promise="Vista previa en vivo Win32 GDI y medidores VU reales Core Audio en una interfaz limpia.",
            target_audience="Gamers, creadores y devs que graban demos o streams simples",
            music_mood="minimal_tech",
            hashtags=["#StreamLite", "#Streaming", "#OBS", "#Rust", "#FFmpeg"],
            keywords=["obs", "stream", "record", "audio", "capture", "gaming", "twitch", "youtube", "rust"],
            base_scores={
                "interest": 9.2,
                "originality": 9.1,
                "utility": 9.0,
                "demo_ease": 9.0,
                "retention": 9.0,
                "audience_fit": 9.3,
                "resource_availability": 9.3,
                "verifiability": 9.5,
            },
            scenes=[
                SceneTemplate(
                    scene_id="sl1_hook",
                    narration="Si solo quieres grabar pantalla sin cien menús encima, mira StreamLite.",
                    on_screen_title="Estilo OBS, minimalista",
                    visual_type="hook_kinetic",
                    on_screen_bullets=["Escenas · Fuentes · Mezclador"],
                    animation="pop_in",
                    transition="fade",
                    sfx="riser",
                    music_energy=0.78,
                ),
                SceneTemplate(
                    scene_id="sl1_showcase",
                    narration="Incluye Escenas, Fuentes, vista previa dieciséis novenos y controles en una sola vista.",
                    on_screen_title="StreamLite v{sl_version}",
                    visual_type="app_showcase",
                    on_screen_bullets=[
                        "Vista previa real Win32 GDI",
                        "Apágala al jugar para ahorrar CPU",
                        "Rust + iced 0.13 + FFmpeg",
                    ],
                    animation="ease_out_up",
                    transition="slideleft",
                    sfx="whoosh",
                    music_energy=0.64,
                ),
                SceneTemplate(
                    scene_id="sl1_metric",
                    narration="Su mezclador lee niveles reales de Windows Core Audio de menos sesenta a cero decibeles.",
                    on_screen_title="VU meters reales",
                    visual_type="metric_highlight",
                    metric_value="-60 a 0 dB",
                    metric_label="Windows Core Audio en vivo",
                    animation="scale_punch",
                    transition="smoothup",
                    sfx="pop",
                    music_energy=0.62,
                ),
                SceneTemplate(
                    scene_id="sl1_grid",
                    narration="Tienes Mute, ganancia de cero a doscientos por ciento y cuatro presets hasta sesenta FPS.",
                    on_screen_title="Control sin ruido",
                    visual_type="feature_grid",
                    on_screen_bullets=[
                        "Ganancia 0% a 200%",
                        "Captura PNG al instante",
                        "4 presets hasta 60 FPS",
                        "Requiere FFmpeg en PATH",
                    ],
                    animation="stagger_cards",
                    transition="wipeleft",
                    sfx="pop",
                    music_energy=0.58,
                ),
                SceneTemplate(
                    scene_id="sl1_compare",
                    narration="No sustituye plugins VST ni croma de OBS, pero cubre lo esencial sin estorbar.",
                    on_screen_title="StreamLite vs OBS full",
                    visual_type="comparison_split",
                    on_screen_bullets=[
                        "OBS: croma, VST y cámara virtual",
                        "StreamLite: rápido, simple y directo",
                    ],
                    animation="split_slide",
                    transition="dissolve",
                    sfx="none",
                    music_energy=0.55,
                ),
                SceneTemplate(
                    scene_id="sl1_cta",
                    narration="Es open source bajo licencia MIT. Revisa StreamLite en GitHub.",
                    on_screen_title="NTMatias/streamlite",
                    visual_type="cta_card",
                    on_screen_bullets=["github.com/NTMatias/streamlite", "Requiere FFmpeg en PATH"],
                    animation="ease_out_up",
                    transition="fade",
                    sfx="chime",
                    music_energy=0.70,
                ),
            ],
        ),
        AngleBlueprint(
            slug="streamlite_dual_tee_gpu",
            app_key="streamlite",
            angle="Grabar y transmitir a la vez con tee muxer y detección real de GPU",
            title="Cómo grabar en MKV y transmitir por RTMP a la vez con FFmpeg",
            hook="Un solo encode en FFmpeg puede grabar tu archivo y transmitir en vivo al mismo tiempo.",
            core_promise="Salida dual con tee muxer y sondeo real de 1 frame para QSV, NVENC, AMF o x264.",
            target_audience="Streamers técnicos y devs que cuidan su CPU/GPU",
            music_mood="cyber_clean",
            hashtags=["#FFmpeg", "#StreamLite", "#NVENC", "#Streaming", "#Rust"],
            keywords=["gpu", "nvenc", "qsv", "amf", "x264", "ffmpeg", "rtmp", "twitch", "mkv"],
            base_scores={
                "interest": 9.0,
                "originality": 9.3,
                "utility": 8.9,
                "demo_ease": 8.7,
                "retention": 8.9,
                "audience_fit": 9.0,
                "resource_availability": 9.3,
                "verifiability": 9.6,
            },
            scenes=[
                SceneTemplate(
                    scene_id="sl2_hook",
                    narration="No codifiques dos veces: graba y transmite al mismo tiempo con tee muxer.",
                    on_screen_title="Graba + Stream a la vez",
                    visual_type="hook_kinetic",
                    on_screen_bullets=["Un solo encode en FFmpeg"],
                    animation="pop_in",
                    transition="fade",
                    sfx="riser",
                    music_energy=0.78,
                ),
                SceneTemplate(
                    scene_id="sl2_terminal",
                    narration="StreamLite prueba un frame real para elegir QSV, NVENC o AMF antes de usar x264.",
                    on_screen_title="Sondeo real de GPU",
                    visual_type="terminal_demo",
                    terminal_lines=[
                        "// Prueba 1 frame: h264_qsv / nvenc / amf",
                        "// Fallback seguro: libx264 CRF",
                        "// Salida dual: tee muxer (MKV + RTMP)",
                    ],
                    animation="type_reveal",
                    transition="slideleft",
                    sfx="pop",
                    music_energy=0.63,
                ),
                SceneTemplate(
                    scene_id="sl2_metric",
                    narration="Funciona en tres modos: grabar local, transmitir por RTMP o ambos simultáneos.",
                    on_screen_title="Modos de salida",
                    visual_type="metric_highlight",
                    metric_value="3 modos",
                    metric_label="MKV/MP4 · RTMP · Dual tee",
                    animation="scale_punch",
                    transition="smoothup",
                    sfx="whoosh",
                    music_energy=0.66,
                ),
                SceneTemplate(
                    scene_id="sl2_grid",
                    narration="Envía a Twitch, YouTube o Kick mientras guarda un MKV seguro si se corta la luz.",
                    on_screen_title="Listo para cualquier plataforma",
                    visual_type="feature_grid",
                    on_screen_bullets=[
                        "DXGI ddagrab + fallback GDI",
                        "Twitch / YouTube / Kick",
                        "MKV resistente a cortes",
                        "Requiere FFmpeg en PATH",
                    ],
                    animation="stagger_cards",
                    transition="wipeleft",
                    sfx="pop",
                    music_energy=0.58,
                ),
                SceneTemplate(
                    scene_id="sl2_showcase",
                    narration="Sin suposiciones: solo activa la aceleración si tu GPU realmente codifica ese frame.",
                    on_screen_title="StreamLite v{sl_version}",
                    visual_type="app_showcase",
                    on_screen_bullets=[
                        "Detección real sin falsos positivos",
                        "Rust + iced 0.13",
                        "Licencia MIT",
                    ],
                    animation="ease_out_up",
                    transition="dissolve",
                    sfx="none",
                    music_energy=0.54,
                ),
                SceneTemplate(
                    scene_id="sl2_cta",
                    narration="Tienes el código fuente y los comandos reales en el repo de StreamLite.",
                    on_screen_title="Explora StreamLite",
                    visual_type="cta_card",
                    on_screen_bullets=["github.com/NTMatias/streamlite", "Open Source · MIT"],
                    animation="ease_out_up",
                    transition="fade",
                    sfx="chime",
                    music_energy=0.70,
                ),
            ],
            extra_horizontal_scene=SceneTemplate(
                scene_id="sl2_compare",
                narration="Si DXGI Desktop Duplication falla en una laptop híbrida, cambia solo a GDI optimizado.",
                on_screen_title="DXGI vs fallback GDI",
                visual_type="comparison_split",
                on_screen_bullets=[
                    "Principal: captura DXGI (ddagrab)",
                    "Respaldo: GDI optimizado automático",
                ],
                animation="split_slide",
                transition="slideleft",
                sfx="whoosh",
                music_energy=0.58,
            ),
        ),
        AngleBlueprint(
            slug="streamlite_dshow_audio_lag",
            app_key="streamlite",
            angle="Por qué el audio DirectShow causa lag y cómo lo evita (-audio_buffer_size 50)",
            title="El flag de FFmpeg que reduce el lag de audio en DirectShow",
            hook="Si tu micrófono se desfasa al grabar con FFmpeg en Windows, revisa este parámetro.",
            core_promise="Explicar -rtbufsize 100M y -audio_buffer_size 50 usados en StreamLite para evitar atraso de audio.",
            target_audience="Desarrolladores y creadores que usan FFmpeg en Windows",
            music_mood="focus_pulse",
            hashtags=["#FFmpeg", "#Audio", "#Windows", "#StreamLite", "#DevTips"],
            keywords=["audio", "latency", "lag", "ffmpeg", "windows", "microphone", "dshow", "sync"],
            base_scores={
                "interest": 8.9,
                "originality": 9.4,
                "utility": 9.1,
                "demo_ease": 8.8,
                "retention": 8.9,
                "audience_fit": 8.9,
                "resource_availability": 9.3,
                "verifiability": 9.7,
            },
            scenes=[
                SceneTemplate(
                    scene_id="sl3_hook",
                    narration="¿Tu audio en FFmpeg llega medio segundo tarde al grabar en Windows?",
                    on_screen_title="Lag en DirectShow",
                    visual_type="hook_kinetic",
                    on_screen_bullets=["El culpable es el buffer por defecto"],
                    animation="pop_in",
                    transition="fade",
                    sfx="riser",
                    music_energy=0.76,
                ),
                SceneTemplate(
                    scene_id="sl3_terminal",
                    narration="StreamLite baja el buffer DirectShow a cincuenta milisegundos con rtbufsize de cien megas.",
                    on_screen_title="Flags reales de FFmpeg",
                    visual_type="terminal_demo",
                    terminal_lines=[
                        "ffmpeg -rtbufsize 100M",
                        "  -audio_buffer_size 50 -f dshow",
                        "// Menos latencia, buffer estable",
                    ],
                    animation="type_reveal",
                    transition="slideleft",
                    sfx="pop",
                    music_energy=0.64,
                ),
                SceneTemplate(
                    scene_id="sl3_metric",
                    narration="Cincuenta milisegundos de buffer mantienen la voz firme sin acumular retraso largo.",
                    on_screen_title="Buffer ajustado",
                    visual_type="metric_highlight",
                    metric_value="50 ms",
                    metric_label="audio_buffer_size en dshow",
                    animation="scale_punch",
                    transition="smoothup",
                    sfx="whoosh",
                    music_energy=0.66,
                ),
                SceneTemplate(
                    scene_id="sl3_compare",
                    narration="El monitoreo en pantalla usa Core Audio en vivo y la pista grabada usa DirectShow.",
                    on_screen_title="Core Audio vs DirectShow",
                    visual_type="comparison_split",
                    on_screen_bullets=[
                        "VU meters: Windows Core Audio",
                        "Grabación: dshow con buffer 50 ms",
                    ],
                    animation="split_slide",
                    transition="wipeleft",
                    sfx="pop",
                    music_energy=0.58,
                ),
                SceneTemplate(
                    scene_id="sl3_showcase",
                    narration="Es un detalle simple que evita desincronización molesta en clips y streams largos.",
                    on_screen_title="StreamLite v{sl_version}",
                    visual_type="app_showcase",
                    on_screen_bullets=[
                        "Rust + FFmpeg local",
                        "Requiere FFmpeg en PATH",
                        "Gratis y auditable",
                    ],
                    animation="ease_out_up",
                    transition="dissolve",
                    sfx="none",
                    music_energy=0.54,
                ),
                SceneTemplate(
                    scene_id="sl3_cta",
                    narration="Guarda este tip o prueba StreamLite directo desde GitHub.",
                    on_screen_title="Código en GitHub",
                    visual_type="cta_card",
                    on_screen_bullets=["github.com/NTMatias/streamlite", "Licencia MIT"],
                    animation="ease_out_up",
                    transition="fade",
                    sfx="chime",
                    music_energy=0.70,
                ),
            ],
        ),
        # ------------------------------------------------------------------
        # CLIPCUT (3 distinct angles)
        # ------------------------------------------------------------------
        AngleBlueprint(
            slug="clipcut_discord_10mb",
            app_key="clipcut",
            angle="Comprimir clips para Discord <10 MB sin webs con anuncios (Quitar audio = 100% video)",
            title="Cómo bajar cualquier clip a menos de 10 MB para Discord sin webs",
            hook="¿Discord otra vez te dice que tu clip pesa demasiado?",
            core_promise="Comprimir clips locales bajo 10 MB sin subir nada y dedicar 100% del bitrate al video quitando audio.",
            target_audience="Gamers y usuarios de Discord / WhatsApp",
            music_mood="upbeat_clean",
            hashtags=["#Discord", "#ClipCut", "#GamingClips", "#FFmpeg", "#OpenSource"],
            keywords=["discord", "compress", "video", "clip", "whatsapp", "mb", "gaming", "ffmpeg", "upload"],
            base_scores={
                "interest": 9.5,
                "originality": 8.9,
                "utility": 9.6,
                "demo_ease": 9.3,
                "retention": 9.4,
                "audience_fit": 9.6,
                "resource_availability": 9.4,
                "verifiability": 9.6,
            },
            scenes=[
                SceneTemplate(
                    scene_id="cc1_hook",
                    narration="¿Discord te volvió a rechazar un clip por pesar más de diez megas?",
                    on_screen_title="Clips listos para Discord",
                    visual_type="hook_kinetic",
                    on_screen_bullets=["Sin webs llenas de anuncios"],
                    animation="pop_in",
                    transition="fade",
                    sfx="riser",
                    music_energy=0.80,
                ),
                SceneTemplate(
                    scene_id="cc1_metric",
                    narration="ClipCut calcula bitrate y escala para dejar tu video bajo diez o veinticinco megas.",
                    on_screen_title="Tamaño exacto objetivo",
                    visual_type="metric_highlight",
                    metric_value="< 10 MB",
                    metric_label="Preset Discord automático",
                    animation="scale_punch",
                    transition="smoothup",
                    sfx="whoosh",
                    music_energy=0.66,
                ),
                SceneTemplate(
                    scene_id="cc1_compare",
                    narration="En vez de subir tu clip a servidores ajenos, todo se procesa local con FFmpeg.",
                    on_screen_title="Web online vs ClipCut",
                    visual_type="comparison_split",
                    on_screen_bullets=[
                        "Webs: colas, anuncios y límite diario",
                        "ClipCut: local, privado y sin marca",
                    ],
                    animation="split_slide",
                    transition="slideleft",
                    sfx="pop",
                    music_energy=0.62,
                ),
                SceneTemplate(
                    scene_id="cc1_grid",
                    narration="Y si marcas quitar audio, cien por ciento del bitrate va directo a nitidez de video.",
                    on_screen_title="Truco para más calidad",
                    visual_type="feature_grid",
                    on_screen_bullets=[
                        "Quitar audio = 100% video",
                        "WhatsApp <25 MB",
                        "Tamaño MB personalizado",
                        "Límite opcional 30 FPS",
                    ],
                    animation="stagger_cards",
                    transition="wipeleft",
                    sfx="pop",
                    music_energy=0.60,
                ),
                SceneTemplate(
                    scene_id="cc1_showcase",
                    narration="Trae línea de tiempo interactiva, vista Inicio-Mitad-Fin y detección real de GPU.",
                    on_screen_title="ClipCut v{cc_version}",
                    visual_type="app_showcase",
                    on_screen_bullets=[
                        "Rust + iced 0.13 + FFmpeg",
                        "No es editor multipista",
                        "Requiere FFmpeg y FFprobe",
                    ],
                    animation="ease_out_up",
                    transition="dissolve",
                    sfx="none",
                    music_energy=0.55,
                ),
                SceneTemplate(
                    scene_id="cc1_cta",
                    narration="Baja ClipCut gratis en GitHub y comparte clips ligeros en segundos.",
                    on_screen_title="NTMatias/clipcut",
                    visual_type="cta_card",
                    on_screen_bullets=["github.com/NTMatias/clipcut", "Gratis · Open Source · MIT"],
                    animation="ease_out_up",
                    transition="fade",
                    sfx="chime",
                    music_energy=0.72,
                ),
            ],
            extra_horizontal_scene=SceneTemplate(
                scene_id="cc1_terminal",
                narration="También exporta GIF con paleta adaptativa o solo audio en MP3 y Opus.",
                on_screen_title="Más modos integrados",
                visual_type="terminal_demo",
                terminal_lines=[
                    "// 7 modos locales en ClipCut",
                    "// MP3 192 kbps | Opus 96 kbps",
                    "// GIF optimizado con paleta adaptativa",
                ],
                animation="type_reveal",
                transition="slideleft",
                sfx="pop",
                music_energy=0.58,
            ),
        ),
        AngleBlueprint(
            slug="clipcut_vertical_9x16",
            app_key="clipcut",
            angle="Convertir clips horizontales a vertical 9:16 para Shorts/TikTok/Reels + velocidad/volumen",
            title="Convierte clips 16:9 a vertical 9:16 en segundos sin abrir un editor pesado",
            hook="Subir una jugada horizontal a Shorts sin recortarla mata todo el espacio.",
            core_promise="Recorte automático 9:16 o 1:1 con control de velocidad (0.5x–2x) y volumen (50%–200%) en local.",
            target_audience="Creadores de Shorts, TikTok y Reels",
            music_mood="upbeat_clean",
            hashtags=["#Shorts", "#TikTok", "#Reels", "#ClipCut", "#FFmpeg"],
            keywords=["vertical", "shorts", "tiktok", "reels", "crop", "video", "editing", "clips"],
            base_scores={
                "interest": 9.2,
                "originality": 8.7,
                "utility": 9.3,
                "demo_ease": 9.1,
                "retention": 9.1,
                "audience_fit": 9.4,
                "resource_availability": 9.4,
                "verifiability": 9.5,
            },
            scenes=[
                SceneTemplate(
                    scene_id="cc2_hook",
                    narration="No abras un editor pesado solo para pasar un clip horizontal a vertical.",
                    on_screen_title="16:9 a vertical 9:16",
                    visual_type="hook_kinetic",
                    on_screen_bullets=["Listo para Shorts y TikTok"],
                    animation="pop_in",
                    transition="fade",
                    sfx="riser",
                    music_energy=0.78,
                ),
                SceneTemplate(
                    scene_id="cc2_terminal",
                    narration="ClipCut aplica el filtro FFmpeg de recorte centrado nueve dieciséis o cuadrado.",
                    on_screen_title="Recorte centrado exacto",
                    visual_type="terminal_demo",
                    terminal_lines=[
                        "crop=ih*9/16:ih:(iw-ih*9/16)/2:0",
                        "// Velocidad: 0.5x | 1x | 1.5x | 2x",
                        "// Volumen: 50% a 200%",
                    ],
                    animation="type_reveal",
                    transition="slideleft",
                    sfx="pop",
                    music_energy=0.63,
                ),
                SceneTemplate(
                    scene_id="cc2_metric",
                    narration="Exporta formato vertical nueve dieciséis, cuadrado o comprimido en siete modos distintos.",
                    on_screen_title="Formato vertical nativo",
                    visual_type="metric_highlight",
                    metric_value="9:16",
                    metric_label="TikTok · Shorts · Reels",
                    animation="scale_punch",
                    transition="smoothup",
                    sfx="whoosh",
                    music_energy=0.66,
                ),
                SceneTemplate(
                    scene_id="cc2_grid",
                    narration="Ajusta velocidad de medio a dos x, sube volumen hasta doscientos por ciento o quita audio.",
                    on_screen_title="Ajustes rápidos en 1 vista",
                    visual_type="feature_grid",
                    on_screen_bullets=[
                        "0.5x · 1x · 1.5x · 2x",
                        "Volumen 50% a 200%",
                        "Límite 30 FPS",
                        "Vista Inicio / Mitad / Fin",
                    ],
                    animation="stagger_cards",
                    transition="wipeleft",
                    sfx="pop",
                    music_energy=0.58,
                ),
                SceneTemplate(
                    scene_id="cc2_showcase",
                    narration="Aclaremos: no tiene capas ni subtítulos integrados; está hecho para recortes rápidos.",
                    on_screen_title="ClipCut v{cc_version}",
                    visual_type="app_showcase",
                    on_screen_bullets=[
                        "Sin suscripción ni watermark",
                        "Requiere FFmpeg y FFprobe",
                        "Licencia MIT",
                    ],
                    animation="ease_out_up",
                    transition="dissolve",
                    sfx="none",
                    music_energy=0.54,
                ),
                SceneTemplate(
                    scene_id="cc2_cta",
                    narration="Pruébalo en GitHub y saca tus clips verticales en pocos segundos.",
                    on_screen_title="NTMatias/clipcut",
                    visual_type="cta_card",
                    on_screen_bullets=["github.com/NTMatias/clipcut", "Open Source · Local"],
                    animation="ease_out_up",
                    transition="fade",
                    sfx="chime",
                    music_energy=0.70,
                ),
            ],
        ),
        AngleBlueprint(
            slug="clipcut_lossless_copy",
            app_key="clipcut",
            angle="Recorte instantáneo sin pérdida (-c copy con -ss y -t exacto)",
            title="Recorta videos sin perder calidad ni recodificar (-c copy)",
            hook="Si solo quieres cortar un pedazo de un video, recodificarlo es perder tiempo y calidad.",
            core_promise="Mostrar cómo ClipCut recorta con -ss, -t y -c copy en segundos sin tocar un solo píxel.",
            target_audience="Usuarios que recortan grabaciones largas, demos y VODs",
            music_mood="minimal_tech",
            hashtags=["#FFmpeg", "#ClipCut", "#Lossless", "#VideoTips", "#Rust"],
            keywords=["lossless", "ffmpeg", "copy", "trim", "cut", "video", "vod", "fast"],
            base_scores={
                "interest": 9.0,
                "originality": 9.0,
                "utility": 9.3,
                "demo_ease": 9.2,
                "retention": 8.9,
                "audience_fit": 9.1,
                "resource_availability": 9.4,
                "verifiability": 9.7,
            },
            scenes=[
                SceneTemplate(
                    scene_id="cc3_hook",
                    narration="Dejar tu PC recodificando diez minutos solo para cortar un minuto no tiene sentido.",
                    on_screen_title="Recorta sin recodificar",
                    visual_type="hook_kinetic",
                    on_screen_bullets=["Cero pérdida con -c copy"],
                    animation="pop_in",
                    transition="fade",
                    sfx="riser",
                    music_energy=0.77,
                ),
                SceneTemplate(
                    scene_id="cc3_terminal",
                    narration="ClipCut usa inicio, duración exacta y stream copy directo con FFmpeg local.",
                    on_screen_title="Comando exacto",
                    visual_type="terminal_demo",
                    terminal_lines=[
                        "ffmpeg -ss <inicio> -t <duracion>",
                        "  -i clip.mp4 -c copy out.mp4",
                        "// Copia flujos sin recodificar",
                    ],
                    animation="type_reveal",
                    transition="slideleft",
                    sfx="pop",
                    music_energy=0.64,
                ),
                SceneTemplate(
                    scene_id="cc3_compare",
                    narration="En modo Lossless no aplicas recorte vertical ni velocidad, pero conservas la calidad intacta.",
                    on_screen_title="Lossless vs Recodificado",
                    visual_type="comparison_split",
                    on_screen_bullets=[
                        "Lossless: copia directa, máxima fidelidad",
                        "Recode: 9:16, velocidad y <10 MB",
                    ],
                    animation="split_slide",
                    transition="smoothup",
                    sfx="whoosh",
                    music_energy=0.60,
                ),
                SceneTemplate(
                    scene_id="cc3_metric",
                    narration="Tienes siete modos en la misma interfaz, desde corte sin pérdida hasta GIF optimizado.",
                    on_screen_title="Modos en una app",
                    visual_type="metric_highlight",
                    metric_value="7 modos",
                    metric_label="Lossless · Discord · 9:16 · GIF",
                    animation="scale_punch",
                    transition="wipeleft",
                    sfx="pop",
                    music_energy=0.64,
                ),
                SceneTemplate(
                    scene_id="cc3_showcase",
                    narration="Eliges inicio y fin en la línea de tiempo con fotograma real y exportas local.",
                    on_screen_title="ClipCut v{cc_version}",
                    visual_type="app_showcase",
                    on_screen_bullets=[
                        "Vista previa Inicio / Mitad / Fin",
                        "Requiere FFmpeg y FFprobe",
                        "Rust + iced 0.13",
                    ],
                    animation="ease_out_up",
                    transition="dissolve",
                    sfx="none",
                    music_energy=0.54,
                ),
                SceneTemplate(
                    scene_id="cc3_cta",
                    narration="Revisa el código abierto de ClipCut en GitHub y corta más rápido.",
                    on_screen_title="NTMatias/clipcut",
                    visual_type="cta_card",
                    on_screen_bullets=["github.com/NTMatias/clipcut", "Gratis · MIT"],
                    animation="ease_out_up",
                    transition="fade",
                    sfx="chime",
                    music_energy=0.70,
                ),
            ],
        ),
        # ------------------------------------------------------------------
        # ECOSYSTEM (2 distinct angles)
        # ------------------------------------------------------------------
        AngleBlueprint(
            slug="ecosystem_rust_workflow",
            app_key="ecosystem",
            angle="Flujo completo de las 3 apps gratuitas open source en Rust (SafeTune → StreamLite → ClipCut)",
            title="3 apps open source en Rust para preparar, grabar y recortar en Windows",
            hook="Armé un flujo completo en Windows usando tres apps pequeñas hechas en Rust.",
            core_promise="Conectar SafeTune, StreamLite y ClipCut para optimizar, grabar y publicar clips sin suscripciones.",
            target_audience="Creadores, gamers y developers en Windows",
            music_mood="cyber_clean",
            hashtags=["#Rust", "#OpenSource", "#Windows11", "#FFmpeg", "#NTM"],
            keywords=["rust", "open source", "windows", "workflow", "ffmpeg", "gaming", "creator", "tools"],
            base_scores={
                "interest": 9.4,
                "originality": 9.2,
                "utility": 9.3,
                "demo_ease": 9.0,
                "retention": 9.2,
                "audience_fit": 9.5,
                "resource_availability": 9.4,
                "verifiability": 9.5,
            },
            scenes=[
                SceneTemplate(
                    scene_id="eco1_hook",
                    narration="Tres apps pequeñas en Rust cubren todo mi flujo de video en Windows.",
                    on_screen_title="Flujo 100% open source",
                    visual_type="hook_kinetic",
                    on_screen_bullets=["SafeTune → StreamLite → ClipCut"],
                    animation="pop_in",
                    transition="fade",
                    sfx="riser",
                    music_energy=0.80,
                ),
                SceneTemplate(
                    scene_id="eco1_grid",
                    narration="SafeTune limpia el sistema, StreamLite graba o transmite y ClipCut recorta o comprime.",
                    on_screen_title="Tres pasos simples",
                    visual_type="feature_grid",
                    on_screen_bullets=[
                        "1. SafeTune: {st_tweaks} tweaks HKCU",
                        "2. StreamLite: DXGI + RTMP",
                        "3. ClipCut: <10 MB y 9:16",
                        "Todas con licencia MIT",
                    ],
                    animation="stagger_cards",
                    transition="slideleft",
                    sfx="pop",
                    music_energy=0.66,
                ),
                SceneTemplate(
                    scene_id="eco1_terminal",
                    narration="Todas comparten el mismo stack nativo: Rust, iced cero trece y FFmpeg cuando toca video.",
                    on_screen_title="Stack ligero compartido",
                    visual_type="terminal_demo",
                    terminal_lines=[
                        "safetune   v{st_version}  // HKCU + winget",
                        "streamlite v{sl_version}  // GDI + tee muxer",
                        "clipcut    v{cc_version}  // -c copy + 9:16",
                    ],
                    animation="type_reveal",
                    transition="smoothup",
                    sfx="whoosh",
                    music_energy=0.62,
                ),
                SceneTemplate(
                    scene_id="eco1_metric",
                    narration="Tres herramientas enfocadas, cero suscripciones y todo procesado local en tu PC.",
                    on_screen_title="Suite modular",
                    visual_type="metric_highlight",
                    metric_value="3 apps",
                    metric_label="Rust · iced 0.13 · Licencia MIT",
                    animation="scale_punch",
                    transition="wipeleft",
                    sfx="pop",
                    music_energy=0.66,
                ),
                SceneTemplate(
                    scene_id="eco1_compare",
                    narration="No intentan reemplazar suites gigantes; resuelven rápido lo que usas casi todos los días.",
                    on_screen_title="Suite gigante vs modular",
                    visual_type="comparison_split",
                    on_screen_bullets=[
                        "Gigante: pesado y lleno de menús",
                        "NTM: tres apps pequeñas y claras",
                    ],
                    animation="split_slide",
                    transition="dissolve",
                    sfx="none",
                    music_energy=0.56,
                ),
                SceneTemplate(
                    scene_id="eco1_cta",
                    narration="Los tres repositorios están abiertos en GitHub bajo NTMatias.",
                    on_screen_title="github.com/NTMatias",
                    visual_type="cta_card",
                    on_screen_bullets=["SafeTune · StreamLite · ClipCut", "Open Source · MIT"],
                    animation="ease_out_up",
                    transition="fade",
                    sfx="chime",
                    music_energy=0.72,
                ),
            ],
            extra_horizontal_scene=SceneTemplate(
                scene_id="eco1_showcase",
                narration="Recuerda que StreamLite y ClipCut requieren FFmpeg instalado en el PATH de Windows.",
                on_screen_title="Requisitos claros",
                visual_type="app_showcase",
                on_screen_bullets=[
                    "SafeTune: 2 políticas piden Admin",
                    "StreamLite y ClipCut: requieren FFmpeg",
                    "Sin telemetría ni nube",
                ],
                animation="ease_out_up",
                transition="slideleft",
                sfx="none",
                music_energy=0.55,
            ),
        ),
        AngleBlueprint(
            slug="ecosystem_open_source_stack",
            app_key="ecosystem",
            angle="Por qué construir utilidades de escritorio pequeñas en Rust + iced 0.13",
            title="Por qué elegí Rust + iced 0.13 para 3 utilidades de Windows",
            hook="¿Cansado de utilidades de escritorio que consumen cientos de megas solo por abrirse?",
            core_promise="Mostrar las ventajas prácticas de usar Rust + iced 0.13 + FFmpeg en SafeTune, StreamLite y ClipCut.",
            target_audience="Programadores, fans de Rust y entusiastas open source",
            music_mood="focus_pulse",
            hashtags=["#RustLang", "#iced", "#OpenSource", "#Windows", "#DevLog"],
            keywords=["rust", "gui", "iced", "desktop", "electron", "performance", "open source", "ffmpeg"],
            base_scores={
                "interest": 8.9,
                "originality": 9.1,
                "utility": 8.6,
                "demo_ease": 8.6,
                "retention": 8.8,
                "audience_fit": 9.0,
                "resource_availability": 9.4,
                "verifiability": 9.6,
            },
            scenes=[
                SceneTemplate(
                    scene_id="eco2_hook",
                    narration="¿Por qué una app para recortar clips tendría que empaquetar un navegador completo?",
                    on_screen_title="Nativo con Rust",
                    visual_type="hook_kinetic",
                    on_screen_bullets=["Rust + iced 0.13 (wgpu)"],
                    animation="pop_in",
                    transition="fade",
                    sfx="riser",
                    music_energy=0.77,
                ),
                SceneTemplate(
                    scene_id="eco2_compare",
                    narration="En vez de arrastrar runtimes pesados, cada app compila nativo y llama herramientas del sistema.",
                    on_screen_title="Runtime pesado vs nativo",
                    visual_type="comparison_split",
                    on_screen_bullets=[
                        "Navegador embebido: más peso",
                        "Rust + wgpu: interfaz directa",
                    ],
                    animation="split_slide",
                    transition="slideleft",
                    sfx="whoosh",
                    music_energy=0.63,
                ),
                SceneTemplate(
                    scene_id="eco2_grid",
                    narration="SafeTune usa registro y winget; StreamLite y ClipCut delegan video y audio a FFmpeg.",
                    on_screen_title="Cada herramienta en su lugar",
                    visual_type="feature_grid",
                    on_screen_bullets=[
                        "SafeTune: HKCU + winget",
                        "StreamLite: Win32 GDI + Core Audio",
                        "ClipCut: FFmpeg + FFprobe",
                        "Código MIT auditable",
                    ],
                    animation="stagger_cards",
                    transition="wipeleft",
                    sfx="pop",
                    music_energy=0.58,
                ),
                SceneTemplate(
                    scene_id="eco2_metric",
                    narration="Las tres mantienen arquitectura limpia en Rust y son cien por ciento abiertas.",
                    on_screen_title="Repos públicos",
                    visual_type="metric_highlight",
                    metric_value="MIT",
                    metric_label="3 proyectos abiertos en Rust",
                    animation="scale_punch",
                    transition="smoothup",
                    sfx="pop",
                    music_energy=0.64,
                ),
                SceneTemplate(
                    scene_id="eco2_showcase",
                    narration="Si te interesa aprender GUI nativa en Windows, los tres proyectos son buen punto de partida.",
                    on_screen_title="Ecosistema NTM",
                    visual_type="app_showcase",
                    on_screen_bullets=[
                        "SafeTune v{st_version}",
                        "StreamLite v{sl_version}",
                        "ClipCut v{cc_version}",
                    ],
                    animation="ease_out_up",
                    transition="dissolve",
                    sfx="none",
                    music_energy=0.54,
                ),
                SceneTemplate(
                    scene_id="eco2_cta",
                    narration="Explora el código y manda tus ideas directo en GitHub.",
                    on_screen_title="github.com/NTMatias",
                    visual_type="cta_card",
                    on_screen_bullets=["NTMatias en GitHub", "Rust · iced 0.13 · MIT"],
                    animation="ease_out_up",
                    transition="fade",
                    sfx="chime",
                    music_energy=0.70,
                ),
            ],
        ),
    ]


class GroundedLocalProvider(AIProvider):
    """Offline deterministic provider strictly grounded in TruthBase and real TrendItems."""

    name = "local"

    def __init__(self) -> None:
        self._blueprints = _build_blueprints()
        self._by_slug: dict[str, AngleBlueprint] = {bp.slug: bp for bp in self._blueprints}

    def is_available(self) -> bool:
        return True

    def list_blueprints(self, app_filter: str = "auto") -> list[AngleBlueprint]:
        if not app_filter or app_filter == "auto":
            return list(self._blueprints)
        return [bp for bp in self._blueprints if bp.app_key == app_filter]

    def get_blueprint(self, slug: str) -> AngleBlueprint | None:
        if slug in self._by_slug:
            return self._by_slug[slug]
        # Support derived variation slugs formatted as "<base_slug>__<variant>"
        base = slug.split("__", 1)[0]
        return self._by_slug.get(base)

    def _context(self, truth_base: dict[str, AppTruth]) -> dict[str, Any]:
        st = truth_base.get("safetune")
        sl = truth_base.get("streamlite")
        cc = truth_base.get("clipcut")
        return {
            "st_version": st.version if st else "0.1.0",
            "st_tweaks": st.metrics.get("tweaks", 38) if st else 38,
            "st_winget": st.metrics.get("winget_apps", 12) if st else 12,
            "sl_version": sl.version if sl else "0.1.0",
            "cc_version": cc.version if cc else "0.1.0",
        }

    def _palette(self, app_key: str, truth_base: dict[str, AppTruth]) -> tuple[str, str]:
        if app_key == "ecosystem":
            return "#10B981", "#22C55E"
        app = truth_base.get(app_key)
        if app:
            return app.accent_hex, app.secondary_hex
        return "#10B981", "#22C55E"

    def _cta_url(self, app_key: str, truth_base: dict[str, AppTruth]) -> str:
        if app_key == "ecosystem":
            return "https://github.com/NTMatias"
        app = truth_base.get(app_key)
        return app.github_url if app else "https://github.com/NTMatias"

    def _trend_matches(self, bp: AngleBlueprint, trends: list[TrendItem]) -> tuple[list[str], float]:
        matched: list[str] = []
        kws = set(bp.keywords)
        for tr in trends:
            haystack = f"{tr.title} {tr.summary} {' '.join(tr.tags)}".lower()
            if any(k in haystack for k in kws):
                matched.append(tr.url or tr.title)
        boost = min(0.6, len(matched) * 0.25)
        return matched[:3], boost

    def generate_ideas(
        self,
        truth_base: dict[str, AppTruth],
        trends: list[TrendItem],
        app_filter: str = "auto",
        video_format: VideoFormat = VideoFormat.VERTICAL,
    ) -> list[IdeaCandidate]:
        selected_bps = self.list_blueprints(app_filter)
        candidates: list[IdeaCandidate] = []

        for idx, bp in enumerate(selected_bps, start=1):
            trend_refs, trend_boost = self._trend_matches(bp, trends)
            scores = dict(bp.base_scores)
            scores["interest"] = min(10.0, round(scores["interest"] + trend_boost, 2))
            breakdown = IdeaScoreBreakdown(**scores)
            candidates.append(
                IdeaCandidate(
                    id=f"idea_{bp.slug}_{idx}",
                    slug=bp.slug,
                    app_key=bp.app_key,
                    angle=bp.angle,
                    title=bp.title,
                    hook=bp.hook,
                    core_promise=bp.core_promise,
                    target_audience=bp.target_audience,
                    format=video_format,
                    trend_refs=trend_refs,
                    score=breakdown,
                    total_score=breakdown.total,
                    reasoning=(
                        f"Ángulo verificado en TruthBase para {bp.app_key}."
                        + (f" Reforzado por {len(trend_refs)} tendencia(s) reciente(s)." if trend_refs else "")
                    ),
                )
            )

        # Ensure at least 6 candidates even when --app filters to a single app (3 blueprints).
        if len(candidates) < 6 and selected_bps:
            variant_frames = [
                ("quick_tip", "Tip rápido en 30s", "Versión directa enfocada en un solo problema práctico.", -0.35),
                ("myth_check", "Mito vs realidad", "Enfoque honesto aclarando límites reales y qué sí resuelve.", -0.45),
                ("dev_angle", "Cómo funciona por dentro", "Mirada técnica al comando o decisión de diseño real.", -0.40),
                ("checklist", "Checklist práctico", "Resumen accionable paso a paso para probarlo hoy.", -0.50),
            ]
            for v_idx, (suffix, label, note, score_delta) in enumerate(variant_frames):
                if len(candidates) >= 6:
                    break
                base_bp = selected_bps[v_idx % len(selected_bps)]
                trend_refs, _ = self._trend_matches(base_bp, trends)
                scores = dict(base_bp.base_scores)
                scores["originality"] = max(6.0, round(scores["originality"] + score_delta, 2))
                scores["retention"] = max(6.0, round(scores["retention"] + score_delta * 0.6, 2))
                breakdown = IdeaScoreBreakdown(**scores)
                v_slug = f"{base_bp.slug}__{suffix}"
                candidates.append(
                    IdeaCandidate(
                        id=f"idea_{v_slug}",
                        slug=v_slug,
                        app_key=base_bp.app_key,
                        angle=f"{label}: {base_bp.angle}",
                        title=f"{label} — {base_bp.title}",
                        hook=base_bp.hook,
                        core_promise=base_bp.core_promise,
                        target_audience=base_bp.target_audience,
                        format=video_format,
                        trend_refs=trend_refs,
                        score=breakdown,
                        total_score=breakdown.total,
                        reasoning=note,
                    )
                )

        return candidates

    def _ensure_no_consecutive_visuals(self, scenes: list[SceneSpec]) -> list[SceneSpec]:
        fallback_cycle: list[VisualType] = [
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
                for cand in fallback_cycle:
                    if cand != prev_v and cand != next_v:
                        scenes[i].visual_type = cand
                        break
        return scenes

    def generate_storyboard(
        self,
        idea: IdeaCandidate,
        brief: ResearchBrief,
        truth_base: dict[str, AppTruth],
        video_format: VideoFormat = VideoFormat.VERTICAL,
    ) -> Storyboard:
        bp = self.get_blueprint(idea.slug)
        if bp is None:
            candidates = self.list_blueprints(idea.app_key)
            bp = candidates[0] if candidates else self._blueprints[0]

        ctx = self._context(truth_base)
        accent, secondary = self._palette(idea.app_key, truth_base)
        cta_url = self._cta_url(idea.app_key, truth_base)
        primary_sources = list(brief.primary_sources[:3]) or [cta_url]

        templates = list(bp.scenes)
        if video_format == VideoFormat.HORIZONTAL:
            if bp.extra_horizontal_scene and len(templates) < 8:
                templates.insert(len(templates) - 1, bp.extra_horizontal_scene)
            if len(templates) < 7:
                templates.insert(
                    len(templates) - 1,
                    SceneTemplate(
                        scene_id=f"{bp.slug}_limits",
                        narration=(
                            brief.limits_and_disclaimers[0]
                            if brief.limits_and_disclaimers
                            else "Todo está documentado con límites claros y código abierto."
                        ),
                        on_screen_title="Límites reales",
                        visual_type="comparison_split",
                        on_screen_bullets=brief.limits_and_disclaimers[:2] or ["Sin exageraciones"],
                        animation="split_slide",
                        transition="dissolve",
                        sfx="none",
                        music_energy=0.52,
                    ),
                )
        else:
            # Keep vertical strictly between 6 and 7 scenes
            templates = templates[:7]

        scenes: list[SceneSpec] = []
        for idx, tmpl in enumerate(templates):
            narration = _fmt(tmpl.narration, ctx)
            scene = SceneSpec(
                index=idx,
                scene_id=tmpl.scene_id,
                narration=narration,
                estimated_duration_s=_estimate_duration_s(narration),
                on_screen_title=_fmt(tmpl.on_screen_title, ctx),
                on_screen_bullets=[_fmt(b, ctx) for b in tmpl.on_screen_bullets],
                terminal_lines=[_fmt(line, ctx) for line in tmpl.terminal_lines],
                metric_value=_fmt(tmpl.metric_value, ctx),
                metric_label=_fmt(tmpl.metric_label, ctx),
                visual_type=tmpl.visual_type,
                animation=tmpl.animation,
                transition=tmpl.transition,
                sfx=tmpl.sfx,
                music_energy=tmpl.music_energy,
                accent_color=accent,
                secondary_color=secondary,
                app_key=idea.app_key,
                source_refs=primary_sources,
            )
            scenes.append(scene)

        scenes = self._ensure_no_consecutive_visuals(scenes)

        description_lines = [
            idea.core_promise,
            "",
            f"Código abierto (MIT): {cta_url}",
        ]
        if brief.limits_and_disclaimers:
            description_lines.append("")
            description_lines.append(f"Nota: {brief.limits_and_disclaimers[0]}")

        return Storyboard(
            idea_id=idea.id,
            title=idea.title,
            description="\n".join(description_lines),
            hashtags=list(bp.hashtags),
            app_key=idea.app_key,
            format=video_format,
            provider_used=self.name,
            music_mood=bp.music_mood,
            scenes=scenes,
            cta_url=cta_url,
        )

    def generate_json(
        self,
        prompt: str,
        schema_hint: str,
        system_prompt: str = "",
    ) -> dict[str, Any] | None:
        # Grounded local generation is invoked directly via generate_ideas/generate_storyboard.
        return None
