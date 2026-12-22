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

# ---------------------------------------------------------------------------
# Visual Themes (6), Voices (4), Music Moods (3), Transitions, Archetypes (6)
# ---------------------------------------------------------------------------

VISUAL_THEMES: dict[str, tuple[str, str]] = {
    "paper_studio": ("#FF6B1A", "#111111"),
    "cyber_emerald": ("#10B981", "#A3E635"),
    "studio_crimson": ("#FF3355", "#FFB020"),
    "electric_cobalt": ("#38BDF8", "#6366F1"),
    "sunset_amber": ("#F59E0B", "#FB7185"),
    "arctic_minimal": ("#0284C7", "#0F172A"),
    "neon_violet": ("#A855F7", "#F472B6"),
}

APP_THEME_PREFERENCES: dict[str, list[str]] = {
    "safetune": ["paper_studio", "arctic_minimal", "cyber_emerald"],
    "streamlite": ["studio_crimson", "paper_studio", "sunset_amber"],
    "clipcut": ["electric_cobalt", "paper_studio", "neon_violet"],
    "ecosystem": [
        "paper_studio",
        "neon_violet",
        "cyber_emerald",
        "electric_cobalt",
        "sunset_amber",
        "studio_crimson",
        "arctic_minimal",
    ],
}

VOICE_PERSONAS: list[str] = [
    "en-US-AndrewMultilingualNeural",
    "en-US-BrianMultilingualNeural",
    "en-US-AvaMultilingualNeural",
    "en-US-EmmaMultilingualNeural",
]

APP_VOICE_OFFSETS: dict[str, int] = {
    "safetune": 0,
    "streamlite": 1,
    "clipcut": 2,
    "ecosystem": 3,
}

MUSIC_MOODS: list[str] = [
    "upbeat_synth",
    "minimal_tech",
    "clean_lofi",
]

APP_DEFAULT_MUSIC: dict[str, str] = {
    "safetune": "clean_lofi",
    "streamlite": "upbeat_synth",
    "clipcut": "minimal_tech",
    "ecosystem": "upbeat_synth",
}

TRANSITION_POOL: list[TransitionType] = [
    "slideleft",
    "slideright",
    "slideup",
    "wipeleft",
    "wiperight",
    "circlecrop",
    "dissolve",
    "fade",
]

# 6 genuinely distinct narrative scene orders (exact visual sequences)
NARRATIVE_ARCHETYPES: dict[str, list[VisualType]] = {
    "mystery_discovery": [
        "hook_kinetic",
        "terminal_demo",
        "app_demo_video",
        "step_cascade",
        "waveform_callout",
        "cta_card",
    ],
    "pain_to_relief": [
        "comparison_split",
        "waveform_callout",
        "app_demo_video",
        "metric_highlight",
        "feature_grid",
        "cta_card",
    ],
    "myth_buster": [
        "hook_kinetic",
        "metric_highlight",
        "terminal_demo",
        "app_showcase",
        "comparison_split",
        "cta_card",
    ],
    "speedrun_demo": [
        "app_demo_video",
        "step_cascade",
        "metric_highlight",  # swapped to "frame_crop_demo" for clipcut
        "feature_grid",
        "waveform_callout",
        "cta_card",
    ],
    "behind_the_scenes": [
        "terminal_demo",
        "hook_kinetic",
        "app_showcase",
        "feature_grid",
        "metric_highlight",
        "cta_card",
    ],
    "rapid_list": [
        "hook_kinetic",
        "step_cascade",
        "app_demo_video",
        "comparison_split",
        "waveform_callout",
        "cta_card",
    ],
}

APP_ARCHETYPE_PREFERENCES: dict[str, list[str]] = {
    "safetune": [
        "mystery_discovery",
        "myth_buster",
        "behind_the_scenes",
        "rapid_list",
        "pain_to_relief",
        "speedrun_demo",
    ],
    "streamlite": [
        "pain_to_relief",
        "behind_the_scenes",
        "rapid_list",
        "mystery_discovery",
        "myth_buster",
        "speedrun_demo",
    ],
    "clipcut": [
        "speedrun_demo",
        "rapid_list",
        "pain_to_relief",
        "myth_buster",
        "mystery_discovery",
        "behind_the_scenes",
    ],
    "ecosystem": [
        "myth_buster",
        "rapid_list",
        "mystery_discovery",
        "behind_the_scenes",
        "pain_to_relief",
        "speedrun_demo",
    ],
}


def get_archetype_sequence(archetype: str, app_key: str) -> list[VisualType]:
    seq = list(NARRATIVE_ARCHETYPES.get(archetype, NARRATIVE_ARCHETYPES["mystery_discovery"]))
    if archetype == "speedrun_demo" and app_key == "clipcut":
        seq[2] = "frame_crop_demo"
    return seq


def get_scene_prosody(visual_type: VisualType, index: int) -> tuple[str, str]:
    """Return (voice_pitch, voice_rate) with ZERO pitch warping for natural human speech."""
    if index == 0 or visual_type == "hook_kinetic":
        return "+0Hz", "+5%"
    if visual_type in {"metric_highlight", "comparison_split", "waveform_callout"}:
        return "+0Hz", "+3%"
    if visual_type == "cta_card":
        return "+0Hz", "+2%"
    return "+0Hz", "+1%"


def apply_dynamic_prosody(scenes: list[SceneSpec]) -> None:
    for idx, scene in enumerate(scenes):
        pitch, rate = get_scene_prosody(scene.visual_type, idx)
        scene.voice_pitch = pitch
        scene.voice_rate = rate


def select_visual_theme(
    app_key: str,
    used_themes: list[str] | None = None,
    theme_override: str | None = None,
) -> str:
    if theme_override and theme_override in VISUAL_THEMES:
        return theme_override
    recent = list(used_themes or [])
    prefs = APP_THEME_PREFERENCES.get(app_key, list(VISUAL_THEMES.keys()))
    for candidate in prefs:
        if candidate not in recent:
            return candidate
    for candidate in VISUAL_THEMES:
        if candidate not in recent:
            return candidate
    # All themes recently used: pick the least recently used preferred theme
    for candidate in prefs:
        if candidate == recent[0]:
            return candidate
    return prefs[0]


def select_voice_persona(
    app_key: str,
    used_voices: list[str] | None = None,
    voice_override: str | None = None,
) -> str:
    if voice_override and voice_override.strip():
        return voice_override.strip()
    recent = list(used_voices or [])
    offset = APP_VOICE_OFFSETS.get(app_key, 0)
    ordered = VOICE_PERSONAS[offset:] + VOICE_PERSONAS[:offset]
    for voice in ordered:
        if voice not in recent:
            return voice
    # Avoid repeating the very last voice
    if recent:
        for voice in ordered:
            if voice != recent[-1]:
                return voice
    return ordered[0]


def select_archetype(
    app_key: str,
    used_archetypes: list[str] | None = None,
) -> str:
    recent = list(used_archetypes or [])
    prefs = APP_ARCHETYPE_PREFERENCES.get(app_key, list(NARRATIVE_ARCHETYPES.keys()))
    for arch in prefs:
        if arch not in recent:
            return arch
    if recent:
        for arch in prefs:
            if arch != recent[-1]:
                return arch
    return prefs[0]


def select_music_mood(
    app_key: str,
    visual_theme: str,
    recent_moods: list[str] | None = None,
) -> str:
    recent = list(recent_moods or [])
    # Pair light editorial arctic_minimal with clean_lofi unless just used
    if visual_theme == "arctic_minimal" and (not recent or recent[-1] != "clean_lofi"):
        return "clean_lofi"
    default_mood = APP_DEFAULT_MUSIC.get(app_key, "minimal_tech")
    if not recent or recent[-1] != default_mood:
        return default_mood
    for mood in MUSIC_MOODS:
        if mood not in recent[-2:]:
            return mood
    return MUSIC_MOODS[(MUSIC_MOODS.index(default_mood) + 1) % len(MUSIC_MOODS)]


def _pick_transitions(scene_count: int, seed_offset: int) -> list[TransitionType]:
    if scene_count <= 0:
        return []
    out: list[TransitionType] = ["fade"]
    mid_pool: list[TransitionType] = [
        "slideleft",
        "slideright",
        "slideup",
        "wipeleft",
        "wiperight",
        "circlecrop",
        "dissolve",
    ]
    prev: TransitionType = "fade"
    for i in range(1, scene_count - 1):
        cand = mid_pool[(seed_offset + i * 2) % len(mid_pool)]
        if cand == prev:
            cand = mid_pool[(seed_offset + i * 2 + 1) % len(mid_pool)]
        out.append(cand)
        prev = cand
    if scene_count > 1:
        out.append("dissolve" if prev == "fade" else "fade")
    return out


# ---------------------------------------------------------------------------
# Blueprint Structures
# ---------------------------------------------------------------------------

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
    callout_tag: str = ""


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
    opening_narration: str
    scenes_by_type: dict[VisualType, SceneTemplate]
    extra_horizontal_scene: SceneTemplate | None = None
    cta_url: str = ""


def _estimate_duration_s(text: str, words_per_s: float = 2.6, min_s: float = 2.4, max_s: float = 7.8) -> float:
    words = len(text.split())
    raw = words / words_per_s + 0.35
    return round(min(max_s, max(min_s, raw)), 2)


def _fmt(text: str, ctx: dict[str, Any]) -> str:
    try:
        return text.format(**ctx)
    except Exception:
        return text


def _build_blueprints() -> list[AngleBlueprint]:
    """Curated, organic Latin American Spanish storytelling blueprints.

    Golden rule:
    - Scene 0 NEVER mentions the app name (starts with a real frustration, curiosity, or myth).
    - Mid-video organically introduces the free Rust open-source tool solving that exact problem.
    - Closing scene mentions GitHub naturally.
    - ZERO forbidden exaggeration phrases.
    """
    return [
        # ------------------------------------------------------------------
        # SAFETUNE (3 distinct angles)
        # ------------------------------------------------------------------
        AngleBlueprint(
            slug="safetune_taskbar_endtask",
            app_key="safetune",
            angle="Función oculta TaskbarEndTask, MenuShowDelay=0 y Reiniciar Explorer",
            title="El botón secreto de Windows 11 para cerrar apps trabadas",
            hook="¿Te ha pasado que una app se congela y terminas peleando con el Administrador de tareas?",
            core_promise="Activar TaskbarEndTask, bajar el retraso de menús a 0 ms y reiniciar Explorer con SafeTune.",
            target_audience="Usuarios de Windows 11 que buscan respuesta más ágil sin romper el sistema",
            music_mood="clean_lofi",
            hashtags=["#Windows11", "#TrucosPC", "#OpenSource", "#Rust", "#Productividad"],
            keywords=["windows", "taskbar", "explorer", "menu", "latency", "registry", "microsoft", "desktop"],
            base_scores={
                "interest": 9.4,
                "originality": 9.1,
                "utility": 9.3,
                "demo_ease": 9.2,
                "retention": 9.3,
                "audience_fit": 9.5,
                "resource_availability": 9.5,
                "verifiability": 9.6,
            },
            opening_narration=(
                "¿Te ha pasado que una app se congela y tienes que pelear con el Administrador de tareas? "
                "¡Windows 11 ya esconde una salida directa!"
            ),
            scenes_by_type={
                "hook_kinetic": SceneTemplate(
                    scene_id="st1_hook",
                    narration=(
                        "¿Sabías que Windows 11 esconde un botón para cerrar apps trabadas "
                        "directo desde la barra? ¡Y viene apagado!"
                    ),
                    on_screen_title="Truco oculto de Windows",
                    visual_type="hook_kinetic",
                    on_screen_bullets=["Clic derecho → Finalizar tarea"],
                    animation="pop_in",
                    sfx="riser",
                    music_energy=0.80,
                    callout_tag="DATO OCULTO",
                ),
                "terminal_demo": SceneTemplate(
                    scene_id="st1_terminal",
                    narration=(
                        "Mira el registro: solo cambia TaskbarEndTask a uno y baja MenuShowDelay a cero, "
                        "en tu propio usuario HKCU."
                    ),
                    on_screen_title="Dos claves en HKCU",
                    visual_type="terminal_demo",
                    terminal_lines=[
                        r"HKCU\...\TaskbarDeveloperSettings\TaskbarEndTask = 1",
                        r'HKCU\Control Panel\Desktop\MenuShowDelay = "0"',
                        "// 100% reversible con snapshot JSON",
                    ],
                    animation="type_reveal",
                    sfx="pop",
                    music_energy=0.62,
                    callout_tag="REGISTRO REAL",
                ),
                "app_demo_video": SceneTemplate(
                    scene_id="st1_demo",
                    narration=(
                        "Para no editar eso a mano, uso SafeTune: una app gratuita hecha en Rust "
                        "que simula cada ajuste en Dry-Run."
                    ),
                    on_screen_title="Así se ve en acción",
                    visual_type="app_demo_video",
                    on_screen_bullets=["Simulación Dry-Run", "Snapshot antes de aplicar"],
                    animation="ease_out_up",
                    sfx="whoosh",
                    music_energy=0.68,
                    callout_tag="DEMO EN VIVO",
                ),
                "step_cascade": SceneTemplate(
                    scene_id="st1_steps",
                    narration=(
                        "Es así de simple: eliges tu perfil, revisas qué clave cambia, "
                        "y aplicas sabiendo que puedes volver atrás."
                    ),
                    on_screen_title="En 3 pasos claros",
                    visual_type="step_cascade",
                    on_screen_bullets=[
                        "1. Elige un perfil seguro",
                        "2. Simula con Dry-Run",
                        "3. Guarda respaldo JSON",
                    ],
                    animation="stagger_cards",
                    sfx="pop",
                    music_energy=0.60,
                    callout_tag="SIN RIESGO",
                ),
                "waveform_callout": SceneTemplate(
                    scene_id="st1_callout",
                    narration=(
                        "Ojo con un detalle honesto: no toca drivers ni BIOS, "
                        "pero los menús se sienten muchísimo más inmediatos."
                    ),
                    on_screen_title="Cero humo, control real",
                    visual_type="waveform_callout",
                    on_screen_bullets=["Sin tocar kernel ni BIOS", "Solo ajustes auditables"],
                    animation="ease_out_up",
                    sfx="whoosh",
                    music_energy=0.64,
                    callout_tag="LO HONESTO",
                ),
                "comparison_split": SceneTemplate(
                    scene_id="st1_compare",
                    narration=(
                        "Los scripts raros de internet aplican cambios a ciegas; "
                        "SafeTune te muestra primero qué clave toca y guarda respaldo."
                    ),
                    on_screen_title="Script ciego vs respaldo",
                    visual_type="comparison_split",
                    on_screen_bullets=[
                        "Script ciego: sin vuelta atrás",
                        "SafeTune: Dry-Run + JSON",
                    ],
                    animation="split_slide",
                    sfx="whoosh",
                    music_energy=0.64,
                ),
                "metric_highlight": SceneTemplate(
                    scene_id="st1_metric",
                    narration=(
                        "MenuShowDelay pasa de cuatrocientos milisegundos a cero, "
                        "y además tienes {st_tweaks} ajustes auditables."
                    ),
                    on_screen_title="Respuesta al instante",
                    visual_type="metric_highlight",
                    metric_value="0 ms",
                    metric_label="retraso artificial en menús",
                    animation="scale_punch",
                    sfx="pop",
                    music_energy=0.68,
                ),
                "feature_grid": SceneTemplate(
                    scene_id="st1_grid",
                    narration=(
                        "Y si la barra se traba, incluye botones rápidos: reiniciar explorer, "
                        "limpiar temporales, vaciar DNS y energía."
                    ),
                    on_screen_title="Herramientas Pro",
                    visual_type="feature_grid",
                    on_screen_bullets=[
                        "Reiniciar explorer.exe",
                        "Limpiar %TEMP%",
                        "Vaciar caché DNS",
                        "Planes de energía",
                    ],
                    animation="stagger_cards",
                    sfx="pop",
                    music_energy=0.58,
                ),
                "app_showcase": SceneTemplate(
                    scene_id="st1_showcase",
                    narration=(
                        "SafeTune está escrito en Rust con iced cero trece, "
                        "no pide telemetría y es completamente de código abierto."
                    ),
                    on_screen_title="SafeTune v{st_version}",
                    visual_type="app_showcase",
                    on_screen_bullets=[
                        "{st_tweaks} tweaks reversibles",
                        "Rust + iced 0.13 (wgpu)",
                        "Licencia MIT",
                    ],
                    animation="ease_out_up",
                    sfx="none",
                    music_energy=0.56,
                ),
                "cta_card": SceneTemplate(
                    scene_id="st1_cta",
                    narration=(
                        "Si quieres revisar cada línea antes de usarlo, te dejo el proyecto "
                        "abierto en GitHub. ¡Pruébalo en Dry-Run!"
                    ),
                    on_screen_title="Código abierto en GitHub",
                    visual_type="cta_card",
                    on_screen_bullets=["github.com/NTMatias/safetune", "Gratis · Open Source · MIT"],
                    animation="ease_out_up",
                    sfx="chime",
                    music_energy=0.72,
                ),
            },
        ),
        AngleBlueprint(
            slug="safetune_reversible_dryrun",
            app_key="safetune",
            angle="Optimizador reversible con Dry-Run, snapshots JSON y manejo seguro de Admin",
            title="Optimizar Windows sin miedo a romper nada",
            hook="¿Alguna vez corriste un script para optimizar Windows y terminaste rogando que todo arrancara?",
            core_promise="Simular con Dry-Run, guardar snapshot JSON y omitir cambios de Admin en modo estándar.",
            target_audience="Usuarios cuidadosos de Windows 10 y 11",
            music_mood="minimal_tech",
            hashtags=["#Windows", "#Privacidad", "#OpenSource", "#Rust", "#PC"],
            keywords=["privacy", "windows", "copilot", "recall", "backup", "security", "debloat", "admin"],
            base_scores={
                "interest": 9.0,
                "originality": 8.9,
                "utility": 9.4,
                "demo_ease": 8.9,
                "retention": 8.9,
                "audience_fit": 9.2,
                "resource_availability": 9.5,
                "verifiability": 9.7,
            },
            opening_narration=(
                "¿Alguna vez corriste un script raro para limpiar Windows, "
                "y después rogaste que el menú de inicio volviera a abrir? ¡No tienes que arriesgarte!"
            ),
            scenes_by_type={
                "hook_kinetic": SceneTemplate(
                    scene_id="st2_hook",
                    narration=(
                        "¡Dejemos de correr scripts a ciegas! "
                        "Optimizar Windows no debería sentirse como desactivar una bomba."
                    ),
                    on_screen_title="Optimiza sin sustos",
                    visual_type="hook_kinetic",
                    on_screen_bullets=["Primero simula · luego aplica"],
                    animation="pop_in",
                    sfx="riser",
                    music_energy=0.78,
                    callout_tag="MITO COMÚN",
                ),
                "comparison_split": SceneTemplate(
                    scene_id="st2_compare",
                    narration=(
                        "Un script común toca servicios críticos sin avisar. "
                        "Con SafeTune, primero simulas en Dry-Run y guardas respaldo."
                    ),
                    on_screen_title="Script vs Dry-Run",
                    visual_type="comparison_split",
                    on_screen_bullets=[
                        "Script común: cambios a ciegas",
                        "SafeTune: simulación + JSON",
                    ],
                    animation="split_slide",
                    sfx="whoosh",
                    music_energy=0.64,
                ),
                "terminal_demo": SceneTemplate(
                    scene_id="st2_terminal",
                    narration=(
                        "Solo dos políticas de Recall y Copilot piden Administrador; "
                        "si la abres normal, simplemente las omite seguras."
                    ),
                    on_screen_title="Privilegios bajo control",
                    visual_type="terminal_demo",
                    terminal_lines=[
                        "// Modo Estándar: omite 2 políticas HKLM",
                        "// Snapshot guardado en JSON local",
                        "// Restore: 1 clic revierte todo",
                    ],
                    animation="type_reveal",
                    sfx="pop",
                    music_energy=0.58,
                ),
                "app_demo_video": SceneTemplate(
                    scene_id="st2_demo",
                    narration=(
                        "Por eso se armó SafeTune en Rust: una herramienta gratuita que te deja "
                        "auditar todo antes de escribir una clave."
                    ),
                    on_screen_title="Dry-Run antes de tocar",
                    visual_type="app_demo_video",
                    on_screen_bullets=["Vista previa de cambios", "Reversión en 1 clic"],
                    animation="ease_out_up",
                    sfx="whoosh",
                    music_energy=0.66,
                    callout_tag="APP EN RUST",
                ),
                "step_cascade": SceneTemplate(
                    scene_id="st2_steps",
                    narration=(
                        "Primero haces la simulación, luego activas solo lo que sí te sirve, "
                        "y guardas tu snapshot local."
                    ),
                    on_screen_title="Flujo reversible",
                    visual_type="step_cascade",
                    on_screen_bullets=[
                        "1. Simular en Dry-Run",
                        "2. Elegir 1 de 5 perfiles",
                        "3. Revertir si no convence",
                    ],
                    animation="stagger_cards",
                    sfx="pop",
                    music_energy=0.60,
                ),
                "waveform_callout": SceneTemplate(
                    scene_id="st2_callout",
                    narration=(
                        "Y algo clave: no te promete duplicar FPS ni milagros; "
                        "se enfoca en privacidad, inicio limpio y respuesta diaria."
                    ),
                    on_screen_title="Transparencia total",
                    visual_type="waveform_callout",
                    on_screen_bullets=["No toca kernel ni BIOS", "Resultados reales y honestos"],
                    animation="ease_out_up",
                    sfx="whoosh",
                    music_energy=0.62,
                    callout_tag="SIN HUMO",
                ),
                "metric_highlight": SceneTemplate(
                    scene_id="st2_metric",
                    narration=(
                        "Son {st_tweaks} ajustes auditables en HKCU, "
                        "agrupados en cinco perfiles claros según cómo uses tu PC."
                    ),
                    on_screen_title="Ajustes verificables",
                    visual_type="metric_highlight",
                    metric_value="{st_tweaks}",
                    metric_label="tweaks reversibles en HKCU",
                    animation="scale_punch",
                    sfx="pop",
                    music_energy=0.66,
                ),
                "feature_grid": SceneTemplate(
                    scene_id="st2_grid",
                    narration=(
                        "Tienes Anti-IA y Privacidad, PC Modesta, Gaming Seguro, "
                        "Power User Pro y Ultra Clean, todos listos para revisar."
                    ),
                    on_screen_title="5 perfiles listos",
                    visual_type="feature_grid",
                    on_screen_bullets=[
                        "Anti-IA y Privacidad",
                        "PC Modesta",
                        "Gaming Seguro",
                        "Ultra Clean",
                    ],
                    animation="stagger_cards",
                    sfx="pop",
                    music_energy=0.58,
                ),
                "app_showcase": SceneTemplate(
                    scene_id="st2_showcase",
                    narration=(
                        "Además incluye gestor de programas de inicio y lista blanca de apps Appx, "
                        "todo en Rust nativo."
                    ),
                    on_screen_title="SafeTune v{st_version}",
                    visual_type="app_showcase",
                    on_screen_bullets=[
                        "Inicio reversible",
                        "Lista blanca Appx segura",
                        "Licencia MIT",
                    ],
                    animation="ease_out_up",
                    sfx="none",
                    music_energy=0.55,
                ),
                "cta_card": SceneTemplate(
                    scene_id="st2_cta",
                    narration=(
                        "El código completo está libre en GitHub para que lo audites sin prisa. "
                        "¡Cuéntame qué ajuste te preocupa más!"
                    ),
                    on_screen_title="Audítalo en GitHub",
                    visual_type="cta_card",
                    on_screen_bullets=["github.com/NTMatias/safetune", "Reversible · MIT"],
                    animation="ease_out_up",
                    sfx="chime",
                    music_energy=0.70,
                ),
            },
        ),
        AngleBlueprint(
            slug="safetune_winget_apps",
            app_key="safetune",
            angle="Apps Recomendadas: 12 utilidades ligeras con winget en 1 clic",
            title="Deja de bajar instaladores llenos de anuncios al formatear Windows",
            hook="Acabas de formatear Windows y abres diez pestañas buscando instaladores sin anuncios.",
            core_promise="Instalar 12 utilidades ligeras usando winget oficial directo desde SafeTune.",
            target_audience="Usuarios que formatean su PC o arman un setup limpio",
            music_mood="clean_lofi",
            hashtags=["#winget", "#Windows", "#UtilidadesPC", "#OpenSource", "#Rust"],
            keywords=["winget", "installer", "tools", "windows", "setup", "utilities", "bloat", "apps"],
            base_scores={
                "interest": 8.9,
                "originality": 8.5,
                "utility": 9.3,
                "demo_ease": 9.2,
                "retention": 8.8,
                "audience_fit": 9.1,
                "resource_availability": 9.5,
                "verifiability": 9.5,
            },
            opening_narration=(
                "Formateas tu PC, abres el navegador, y terminas esquivando botones falsos de descarga "
                "durante media hora. ¡Qué pereza!"
            ),
            scenes_by_type={
                "hook_kinetic": SceneTemplate(
                    scene_id="st3_hook",
                    narration=(
                        "¿Por qué seguimos buscando instaladores en páginas llenas de anuncios "
                        "cuando Windows ya trae un gestor oficial?"
                    ),
                    on_screen_title="Instala sin anuncios",
                    visual_type="hook_kinetic",
                    on_screen_bullets=["Directo desde winget oficial"],
                    animation="pop_in",
                    sfx="riser",
                    music_energy=0.77,
                ),
                "terminal_demo": SceneTemplate(
                    scene_id="st3_terminal",
                    narration=(
                        "Por debajo llama a winget oficial de tu sistema. "
                        "Nada de binarios raros ni instaladores modificados."
                    ),
                    on_screen_title="Fuente oficial winget",
                    visual_type="terminal_demo",
                    terminal_lines=[
                        "// src/recommended.rs — {st_winget} apps",
                        "winget install --id <paquete> -e",
                        "// Sin adware ni empaquetados extra",
                    ],
                    animation="type_reveal",
                    sfx="pop",
                    music_energy=0.60,
                ),
                "app_demo_video": SceneTemplate(
                    scene_id="st3_demo",
                    narration=(
                        "SafeTune es una utilidad gratuita en Rust que reúne esas descargas "
                        "en una sola pestaña limpia."
                    ),
                    on_screen_title="Todo en 1 clic",
                    visual_type="app_demo_video",
                    on_screen_bullets=["{st_winget} apps ligeras", "Usa winget de Windows"],
                    animation="ease_out_up",
                    sfx="whoosh",
                    music_energy=0.66,
                ),
                "step_cascade": SceneTemplate(
                    scene_id="st3_steps",
                    narration=(
                        "Abres la pestaña, eliges solo las utilidades que te hacen falta, "
                        "y dejas que Windows las instale limpias."
                    ),
                    on_screen_title="Setup en minutos",
                    visual_type="step_cascade",
                    on_screen_bullets=[
                        "1. Abre Apps Recomendadas",
                        "2. Marca tus básicos",
                        "3. Instala vía winget",
                    ],
                    animation="stagger_cards",
                    sfx="pop",
                    music_energy=0.60,
                ),
                "waveform_callout": SceneTemplate(
                    scene_id="st3_callout",
                    narration=(
                        "Y si quieres afinar un poco más, también limpia temporales "
                        "y ordena qué programas arrancan solos."
                    ),
                    on_screen_title="Limpio desde el día uno",
                    visual_type="waveform_callout",
                    on_screen_bullets=["Sin telemetría", "Inicio reversible"],
                    animation="ease_out_up",
                    sfx="whoosh",
                    music_energy=0.60,
                ),
                "comparison_split": SceneTemplate(
                    scene_id="st3_compare",
                    narration=(
                        "En vez de abrir diez pestañas y evitar botones falsos, "
                        "lanzas todo desde el repositorio oficial de Microsoft."
                    ),
                    on_screen_title="Webs vs winget",
                    visual_type="comparison_split",
                    on_screen_bullets=[
                        "Manual: anuncios y riesgo de adware",
                        "SafeTune: 1 clic con winget oficial",
                    ],
                    animation="split_slide",
                    sfx="whoosh",
                    music_energy=0.62,
                ),
                "metric_highlight": SceneTemplate(
                    scene_id="st3_metric",
                    narration=(
                        "Trae {st_winget} utilidades ligeras curadas "
                        "para armar un Windows limpio sin perder la tarde."
                    ),
                    on_screen_title="Apps curadas",
                    visual_type="metric_highlight",
                    metric_value="{st_winget}",
                    metric_label="utilidades vía winget",
                    animation="scale_punch",
                    sfx="pop",
                    music_energy=0.65,
                ),
                "feature_grid": SceneTemplate(
                    scene_id="st3_grid",
                    narration=(
                        "Además incluye limpieza de temporales, caché DNS, "
                        "planes de energía y lista blanca de bloatware."
                    ),
                    on_screen_title="Más que instalador",
                    visual_type="feature_grid",
                    on_screen_bullets=[
                        "Apps Recomendadas",
                        "Limpieza %TEMP%",
                        "Caché DNS",
                        "Inicio reversible",
                    ],
                    animation="stagger_cards",
                    sfx="pop",
                    music_energy=0.58,
                ),
                "app_showcase": SceneTemplate(
                    scene_id="st3_showcase",
                    narration=(
                        "Todo vive en una app nativa en Rust con licencia MIT, "
                        "sin anuncios ni rastreo."
                    ),
                    on_screen_title="SafeTune v{st_version}",
                    visual_type="app_showcase",
                    on_screen_bullets=["Rust + iced 0.13", "Sin telemetría", "MIT"],
                    animation="ease_out_up",
                    sfx="none",
                    music_energy=0.54,
                ),
                "cta_card": SceneTemplate(
                    scene_id="st3_cta",
                    narration=(
                        "Lo tienes abierto en GitHub para descargarlo o revisar el código "
                        "la próxima vez que formatees."
                    ),
                    on_screen_title="NTMatias/safetune",
                    visual_type="cta_card",
                    on_screen_bullets=["github.com/NTMatias/safetune", "Gratis · MIT"],
                    animation="ease_out_up",
                    sfx="chime",
                    music_energy=0.70,
                ),
            },
        ),
        # ------------------------------------------------------------------
        # STREAMLITE (3 distinct angles)
        # ------------------------------------------------------------------
        AngleBlueprint(
            slug="streamlite_minimal_obs",
            app_key="streamlite",
            angle="Grabador y stream minimalista estilo OBS con vista previa GDI y VU meters Core Audio",
            title="Grabar pantalla sin perderte entre cien menús",
            hook="Solo quieres grabar una partida o una demo rápida, pero abres tu grabador y parece cabina de avión.",
            core_promise="Vista previa real Win32 GDI y VU meters reales Core Audio en una interfaz minimalista en Rust.",
            target_audience="Gamers, creadores y devs que graban demos o streams simples",
            music_mood="upbeat_synth",
            hashtags=["#Streaming", "#OBS", "#Rust", "#FFmpeg", "#GamingPC"],
            keywords=["obs", "stream", "record", "audio", "capture", "gaming", "twitch", "youtube", "rust"],
            base_scores={
                "interest": 9.3,
                "originality": 9.2,
                "utility": 9.1,
                "demo_ease": 9.0,
                "retention": 9.1,
                "audience_fit": 9.4,
                "resource_availability": 9.3,
                "verifiability": 9.5,
            },
            opening_narration=(
                "Solo quieres grabar una demo rápida, abres el programa de siempre, "
                "y te pierdes entre cuarenta paneles que nunca usas. ¡Qué desgaste!"
            ),
            scenes_by_type={
                "hook_kinetic": SceneTemplate(
                    scene_id="sl1_hook",
                    narration=(
                        "¡No necesitas una cabina de avión solo para grabar tu pantalla! "
                        "A veces menos botones significa grabar mejor."
                    ),
                    on_screen_title="Simple y al grano",
                    visual_type="hook_kinetic",
                    on_screen_bullets=["Escenas · Fuentes · Mezclador"],
                    animation="pop_in",
                    sfx="riser",
                    music_energy=0.80,
                ),
                "comparison_split": SceneTemplate(
                    scene_id="sl1_compare",
                    narration=(
                        "Una suite gigante te da croma y plugins VST que quizá ni usas. "
                        "¿No sería mejor tener solo lo esencial a la vista?"
                    ),
                    on_screen_title="Cien menús vs lo esencial",
                    visual_type="comparison_split",
                    on_screen_bullets=[
                        "Suite full: croma, VST y capas",
                        "StreamLite: rápido, claro y directo",
                    ],
                    animation="split_slide",
                    sfx="whoosh",
                    music_energy=0.66,
                ),
                "waveform_callout": SceneTemplate(
                    scene_id="sl1_callout",
                    narration=(
                        "El mezclador mide audio real con Windows Core Audio, "
                        "desde menos sesenta hasta cero decibeles, ¡con mute y ganancia!"
                    ),
                    on_screen_title="Audio real en vivo",
                    visual_type="waveform_callout",
                    on_screen_bullets=["Core Audio -60 a 0 dB", "Ganancia 0% a 200%"],
                    animation="ease_out_up",
                    sfx="pop",
                    music_energy=0.68,
                    callout_tag="CORE AUDIO",
                ),
                "app_demo_video": SceneTemplate(
                    scene_id="sl1_demo",
                    narration=(
                        "Así nació StreamLite: una herramienta gratuita en Rust y FFmpeg "
                        "con vista previa real Win32 GDI que apagas al jugar."
                    ),
                    on_screen_title="Vista previa 16:9 real",
                    visual_type="app_demo_video",
                    on_screen_bullets=["Win32 GDI en vivo", "Apágala para ahorrar recursos"],
                    animation="ease_out_up",
                    sfx="whoosh",
                    music_energy=0.64,
                    callout_tag="RUST + FFMPEG",
                ),
                "terminal_demo": SceneTemplate(
                    scene_id="sl1_terminal",
                    narration=(
                        "Antes de grabar, prueba un frame real en tu GPU "
                        "para elegir QSV, NVENC o AMF antes de caer a x264."
                    ),
                    on_screen_title="Sondeo real de GPU",
                    visual_type="terminal_demo",
                    terminal_lines=[
                        "// Prueba 1 frame: h264_qsv / nvenc / amf",
                        "// Fallback seguro: libx264 CRF",
                        "// Salida: MKV seguro, MP4 o RTMP",
                    ],
                    animation="type_reveal",
                    sfx="pop",
                    music_energy=0.62,
                ),
                "step_cascade": SceneTemplate(
                    scene_id="sl1_steps",
                    narration=(
                        "Eliges fuente, revisas tu barra de decibeles, "
                        "y en un clic ya estás grabando en MKV seguro ante cortes."
                    ),
                    on_screen_title="Listo en segundos",
                    visual_type="step_cascade",
                    on_screen_bullets=[
                        "1. Selecciona tu pantalla",
                        "2. Chequea el VU meter",
                        "3. Graba en MKV o transmite",
                    ],
                    animation="stagger_cards",
                    sfx="pop",
                    music_energy=0.60,
                ),
                "metric_highlight": SceneTemplate(
                    scene_id="sl1_metric",
                    narration=(
                        "Puedes grabar hasta sesenta FPS con cuatro presets limpios, "
                        "o sacar una captura PNG al instante."
                    ),
                    on_screen_title="Escala profesional",
                    visual_type="metric_highlight",
                    metric_value="-60 a 0 dB",
                    metric_label="medidor VU real Core Audio",
                    animation="scale_punch",
                    sfx="pop",
                    music_energy=0.66,
                ),
                "feature_grid": SceneTemplate(
                    scene_id="sl1_grid",
                    narration=(
                        "Todo en una ventana: mute, ganancia hasta doscientos por ciento, "
                        "cuatro presets y captura instantánea. Solo pide FFmpeg en PATH."
                    ),
                    on_screen_title="Todo sin ruido",
                    visual_type="feature_grid",
                    on_screen_bullets=[
                        "Ganancia 0% a 200%",
                        "4 presets hasta 60 FPS",
                        "Captura PNG al instante",
                        "Requiere FFmpeg en PATH",
                    ],
                    animation="stagger_cards",
                    sfx="pop",
                    music_energy=0.58,
                ),
                "app_showcase": SceneTemplate(
                    scene_id="sl1_showcase",
                    narration=(
                        "No pretende reemplazar plugins avanzados de OBS, "
                        "pero para grabar limpio y rápido va directo al punto."
                    ),
                    on_screen_title="StreamLite v{sl_version}",
                    visual_type="app_showcase",
                    on_screen_bullets=["Rust + iced 0.13", "Sin plugins pesados", "MIT"],
                    animation="ease_out_up",
                    sfx="none",
                    music_energy=0.55,
                ),
                "cta_card": SceneTemplate(
                    scene_id="sl1_cta",
                    narration=(
                        "El proyecto está abierto con licencia MIT en GitHub. "
                        "¡Si usas FFmpeg, échale un vistazo!"
                    ),
                    on_screen_title="NTMatias/streamlite",
                    visual_type="cta_card",
                    on_screen_bullets=["github.com/NTMatias/streamlite", "Requiere FFmpeg en PATH"],
                    animation="ease_out_up",
                    sfx="chime",
                    music_energy=0.72,
                ),
            },
        ),
        AngleBlueprint(
            slug="streamlite_dual_tee_gpu",
            app_key="streamlite",
            angle="Grabar y transmitir a la vez con tee muxer y detección real de GPU",
            title="Grabar en MKV y transmitir en vivo con un solo encode",
            hook="¿Sabías que mucha gente castiga el doble a su PC por grabar y transmitir por separado?",
            core_promise="Salida dual con tee muxer y sondeo real de 1 frame para QSV, NVENC, AMF o x264.",
            target_audience="Streamers técnicos y devs que cuidan su CPU/GPU",
            music_mood="upbeat_synth",
            hashtags=["#FFmpeg", "#NVENC", "#Streaming", "#Rust", "#TechTips"],
            keywords=["gpu", "nvenc", "qsv", "amf", "x264", "ffmpeg", "rtmp", "twitch", "mkv"],
            base_scores={
                "interest": 9.1,
                "originality": 9.4,
                "utility": 9.0,
                "demo_ease": 8.7,
                "retention": 9.0,
                "audience_fit": 9.1,
                "resource_availability": 9.3,
                "verifiability": 9.6,
            },
            opening_narration=(
                "Mucha gente castiga el doble a su PC al grabar y transmitir a la vez. "
                "¡Un solo comando de FFmpeg puede hacer ambas cosas!"
            ),
            scenes_by_type={
                "hook_kinetic": SceneTemplate(
                    scene_id="sl2_hook",
                    narration=(
                        "¡No codifiques el mismo video dos veces! "
                        "Con tee muxer haces grabación local y stream en una sola pasada."
                    ),
                    on_screen_title="Un solo encode, 2 salidas",
                    visual_type="hook_kinetic",
                    on_screen_bullets=["MKV local + RTMP en vivo"],
                    animation="pop_in",
                    sfx="riser",
                    music_energy=0.80,
                ),
                "terminal_demo": SceneTemplate(
                    scene_id="sl2_terminal",
                    narration=(
                        "Además prueba un frame real para detectar si QSV, NVENC o AMF "
                        "funcionan de verdad antes de pasar a CPU x264."
                    ),
                    on_screen_title="Sondeo real de GPU",
                    visual_type="terminal_demo",
                    terminal_lines=[
                        "// Prueba 1 frame: qsv / nvenc / amf",
                        "// Respaldo limpio: libx264 CRF",
                        "// tee muxer: MKV + RTMP",
                    ],
                    animation="type_reveal",
                    sfx="pop",
                    music_energy=0.64,
                ),
                "app_demo_video": SceneTemplate(
                    scene_id="sl2_demo",
                    narration=(
                        "StreamLite, una app gratuita en Rust, automatiza ese flujo: "
                        "elige el encoder que sí responde y guarda tu copia en MKV."
                    ),
                    on_screen_title="Detección sin adivinanzas",
                    visual_type="app_demo_video",
                    on_screen_bullets=["QSV / NVENC / AMF / x264", "DXGI + fallback GDI"],
                    animation="ease_out_up",
                    sfx="whoosh",
                    music_energy=0.66,
                ),
                "step_cascade": SceneTemplate(
                    scene_id="sl2_steps",
                    narration=(
                        "Primero captura por DXGI, si tu laptop híbrida falla cambia a GDI, "
                        "y envía a Twitch, YouTube o Kick."
                    ),
                    on_screen_title="Pensado para no cortarse",
                    visual_type="step_cascade",
                    on_screen_bullets=[
                        "1. Captura DXGI (ddagrab)",
                        "2. Fallback GDI automático",
                        "3. MKV seguro ante apagones",
                    ],
                    animation="stagger_cards",
                    sfx="pop",
                    music_energy=0.60,
                ),
                "waveform_callout": SceneTemplate(
                    scene_id="sl2_callout",
                    narration=(
                        "Si se va la luz en pleno stream, un MP4 suele corromperse; "
                        "el MKV se salva hasta el último segundo."
                    ),
                    on_screen_title="Por qué grabar en MKV",
                    visual_type="waveform_callout",
                    on_screen_bullets=["Resistente a cortes", "Un solo encode"],
                    animation="ease_out_up",
                    sfx="whoosh",
                    music_energy=0.64,
                ),
                "comparison_split": SceneTemplate(
                    scene_id="sl2_compare",
                    narration=(
                        "En vez de confiar en que el driver existe, "
                        "probar un frame evita crashes justo cuando empiezas en vivo."
                    ),
                    on_screen_title="Suponer vs probar 1 frame",
                    visual_type="comparison_split",
                    on_screen_bullets=[
                        "Suponer: fallos al iniciar live",
                        "StreamLite: sondeo real previo",
                    ],
                    animation="split_slide",
                    sfx="whoosh",
                    music_energy=0.62,
                ),
                "metric_highlight": SceneTemplate(
                    scene_id="sl2_metric",
                    narration=(
                        "Trabaja en tres modos claros: grabar local, transmitir RTMP "
                        "o los dos en paralelo con tee muxer."
                    ),
                    on_screen_title="Modos de salida",
                    visual_type="metric_highlight",
                    metric_value="3 modos",
                    metric_label="MKV/MP4 · RTMP · Dual tee",
                    animation="scale_punch",
                    sfx="pop",
                    music_energy=0.66,
                ),
                "feature_grid": SceneTemplate(
                    scene_id="sl2_grid",
                    narration=(
                        "Compatible con Twitch, YouTube y Kick, "
                        "con respaldo GDI automático y FFmpeg directo en tu PC."
                    ),
                    on_screen_title="Listo para salir en vivo",
                    visual_type="feature_grid",
                    on_screen_bullets=[
                        "Twitch / YouTube / Kick",
                        "DXGI + fallback GDI",
                        "MKV resistente",
                        "Requiere FFmpeg en PATH",
                    ],
                    animation="stagger_cards",
                    sfx="pop",
                    music_energy=0.58,
                ),
                "app_showcase": SceneTemplate(
                    scene_id="sl2_showcase",
                    narration=(
                        "Todo escrito en Rust con iced cero trece y licencia abierta, "
                        "sin cajas negras ni servicios extra."
                    ),
                    on_screen_title="StreamLite v{sl_version}",
                    visual_type="app_showcase",
                    on_screen_bullets=["Rust + iced 0.13", "Sin falsos positivos GPU", "MIT"],
                    animation="ease_out_up",
                    sfx="none",
                    music_energy=0.54,
                ),
                "cta_card": SceneTemplate(
                    scene_id="sl2_cta",
                    narration=(
                        "Los comandos exactos y el código están disponibles en GitHub "
                        "por si quieres estudiarlos o usarlo."
                    ),
                    on_screen_title="Explóralo en GitHub",
                    visual_type="cta_card",
                    on_screen_bullets=["github.com/NTMatias/streamlite", "Open Source · MIT"],
                    animation="ease_out_up",
                    sfx="chime",
                    music_energy=0.70,
                ),
            },
        ),
        AngleBlueprint(
            slug="streamlite_dshow_audio_lag",
            app_key="streamlite",
            angle="Por qué el audio DirectShow causa lag y cómo lo evita (-audio_buffer_size 50)",
            title="El flag de FFmpeg que quita el retraso de tu micrófono",
            hook="¿Tu voz llega medio segundo tarde cada vez que grabas con FFmpeg en Windows?",
            core_promise="Explicar -rtbufsize 100M y -audio_buffer_size 50 para evitar desfase en DirectShow.",
            target_audience="Desarrolladores y creadores que usan FFmpeg en Windows",
            music_mood="minimal_tech",
            hashtags=["#FFmpeg", "#Audio", "#Windows", "#DevTips", "#OpenSource"],
            keywords=["audio", "latency", "lag", "ffmpeg", "windows", "microphone", "dshow", "sync"],
            base_scores={
                "interest": 9.0,
                "originality": 9.4,
                "utility": 9.1,
                "demo_ease": 8.8,
                "retention": 9.0,
                "audience_fit": 9.0,
                "resource_availability": 9.3,
                "verifiability": 9.7,
            },
            opening_narration=(
                "¿Tu micrófono llega medio segundo tarde al grabar con FFmpeg en Windows? "
                "El culpable casi siempre es el buffer por defecto."
            ),
            scenes_by_type={
                "hook_kinetic": SceneTemplate(
                    scene_id="sl3_hook",
                    narration=(
                        "¿Grabas un clip y tu voz parece doblada tarde? "
                        "¡No es tu micrófono, es el buffer de DirectShow!"
                    ),
                    on_screen_title="El culpable del lag",
                    visual_type="hook_kinetic",
                    on_screen_bullets=["Buffer por defecto en dshow"],
                    animation="pop_in",
                    sfx="riser",
                    music_energy=0.77,
                ),
                "terminal_demo": SceneTemplate(
                    scene_id="sl3_terminal",
                    narration=(
                        "Baja audio buffer size a cincuenta milisegundos y reserva "
                        "rtbufsize en cien megas. ¡Cambia por completo la sincronía!"
                    ),
                    on_screen_title="Flags reales de FFmpeg",
                    visual_type="terminal_demo",
                    terminal_lines=[
                        "ffmpeg -rtbufsize 100M",
                        "  -audio_buffer_size 50 -f dshow",
                        "// Menos latencia, audio estable",
                    ],
                    animation="type_reveal",
                    sfx="pop",
                    music_energy=0.64,
                ),
                "app_demo_video": SceneTemplate(
                    scene_id="sl3_demo",
                    narration=(
                        "StreamLite, una app gratuita hecha en Rust, ya aplica esa "
                        "configuración mientras ves niveles reales en pantalla."
                    ),
                    on_screen_title="Ya configurado",
                    visual_type="app_demo_video",
                    on_screen_bullets=["Buffer 50 ms", "VU meter Core Audio"],
                    animation="ease_out_up",
                    sfx="whoosh",
                    music_energy=0.64,
                ),
                "step_cascade": SceneTemplate(
                    scene_id="sl3_steps",
                    narration=(
                        "Mientras monitoreas tu volumen por Core Audio, "
                        "la pista grabada entra por DirectShow con buffer corto."
                    ),
                    on_screen_title="Doble capa limpia",
                    visual_type="step_cascade",
                    on_screen_bullets=[
                        "1. Monitoreo Core Audio",
                        "2. Captura dshow 50 ms",
                        "3. Buffer estable 100M",
                    ],
                    animation="stagger_cards",
                    sfx="pop",
                    music_energy=0.60,
                ),
                "waveform_callout": SceneTemplate(
                    scene_id="sl3_callout",
                    narration=(
                        "Cincuenta milisegundos bastan para evitar cortes sin ir "
                        "acumulando retraso en sesiones largas."
                    ),
                    on_screen_title="Punto justo: 50 ms",
                    visual_type="waveform_callout",
                    on_screen_bullets=["Sin cortes", "Sin desfase largo"],
                    animation="ease_out_up",
                    sfx="whoosh",
                    music_energy=0.65,
                ),
                "comparison_split": SceneTemplate(
                    scene_id="sl3_compare",
                    narration=(
                        "Con buffer por defecto la voz se atrasa sola; "
                        "ajustarlo mantiene imagen y audio pegados."
                    ),
                    on_screen_title="Default vs 50 ms",
                    visual_type="comparison_split",
                    on_screen_bullets=[
                        "Por defecto: voz desfasada",
                        "Con 50 ms: sincronía firme",
                    ],
                    animation="split_slide",
                    sfx="whoosh",
                    music_energy=0.62,
                ),
                "metric_highlight": SceneTemplate(
                    scene_id="sl3_metric",
                    narration=(
                        "Ese número exacto —cincuenta milisegundos— "
                        "evita el desfase molesto sin saturar tu CPU."
                    ),
                    on_screen_title="Latencia contenida",
                    visual_type="metric_highlight",
                    metric_value="50 ms",
                    metric_label="audio_buffer_size en dshow",
                    animation="scale_punch",
                    sfx="pop",
                    music_energy=0.66,
                ),
                "feature_grid": SceneTemplate(
                    scene_id="sl3_grid",
                    narration=(
                        "Además trae vista previa apagable, ganancia hasta doscientos por ciento "
                        "y grabación MKV."
                    ),
                    on_screen_title="Detalle que suma",
                    visual_type="feature_grid",
                    on_screen_bullets=[
                        "Core Audio en vivo",
                        "dshow con buffer 50 ms",
                        "Mute y ganancia 200%",
                        "Requiere FFmpeg en PATH",
                    ],
                    animation="stagger_cards",
                    sfx="pop",
                    music_energy=0.58,
                ),
                "app_showcase": SceneTemplate(
                    scene_id="sl3_showcase",
                    narration=(
                        "Un proyecto simple en Rust y FFmpeg local, "
                        "sin cuentas ni telemetría."
                    ),
                    on_screen_title="StreamLite v{sl_version}",
                    visual_type="app_showcase",
                    on_screen_bullets=["Rust + FFmpeg local", "MIT"],
                    animation="ease_out_up",
                    sfx="none",
                    music_energy=0.54,
                ),
                "cta_card": SceneTemplate(
                    scene_id="sl3_cta",
                    narration=(
                        "Guarda ese flag o revisa el código completo en GitHub. "
                        "¡Te ahorra varios dolores de cabeza!"
                    ),
                    on_screen_title="Código en GitHub",
                    visual_type="cta_card",
                    on_screen_bullets=["github.com/NTMatias/streamlite", "Licencia MIT"],
                    animation="ease_out_up",
                    sfx="chime",
                    music_energy=0.70,
                ),
            },
        ),
        # ------------------------------------------------------------------
        # CLIPCUT (3 distinct angles — includes authentic frame_crop_demo!)
        # ------------------------------------------------------------------
        AngleBlueprint(
            slug="clipcut_discord_10mb",
            app_key="clipcut",
            angle="Comprimir clips para Discord <10 MB sin webs con anuncios (Quitar audio = 100% video)",
            title="Bajar cualquier clip a menos de 10 MB para Discord sin subirlo a ninguna web",
            hook="¿Otra vez Discord te rechazó el clip por pasarse de diez megas?",
            core_promise="Comprimir clips locales bajo 10 MB con cálculo automático de bitrate y opción de quitar audio.",
            target_audience="Gamers y usuarios de Discord / WhatsApp",
            music_mood="minimal_tech",
            hashtags=["#Discord", "#GamingClips", "#FFmpeg", "#Rust", "#OpenSource"],
            keywords=["discord", "compress", "video", "clip", "whatsapp", "mb", "gaming", "ffmpeg", "upload"],
            base_scores={
                "interest": 9.5,
                "originality": 9.0,
                "utility": 9.6,
                "demo_ease": 9.3,
                "retention": 9.5,
                "audience_fit": 9.6,
                "resource_availability": 9.4,
                "verifiability": 9.6,
            },
            opening_narration=(
                "¿Otra vez Discord te dijo que tu clip pesa demasiado, y terminaste en una web "
                "llena de anuncios esperando una cola eterna? ¡Hay una forma mil veces mejor!"
            ),
            scenes_by_type={
                "hook_kinetic": SceneTemplate(
                    scene_id="cc1_hook",
                    narration=(
                        "¡Deja de subir tus clips a webs con colas solo para bajarlos de diez megas! "
                        "Tu PC ya tiene todo para hacerlo local."
                    ),
                    on_screen_title="Bajo 10 MB en tu PC",
                    visual_type="hook_kinetic",
                    on_screen_bullets=["Sin webs ni marcas de agua"],
                    animation="pop_in",
                    sfx="riser",
                    music_energy=0.80,
                ),
                "app_demo_video": SceneTemplate(
                    scene_id="cc1_demo",
                    narration=(
                        "Mira qué rápido: cargas el video, ves Inicio, Mitad y Fin "
                        "en la línea de tiempo, y todo corre local sin internet."
                    ),
                    on_screen_title="Vista previa real local",
                    visual_type="app_demo_video",
                    on_screen_bullets=["Inicio · Mitad · Fin", "Sin subir archivos a la nube"],
                    animation="ease_out_up",
                    sfx="whoosh",
                    music_energy=0.68,
                    callout_tag="SIN NUBE",
                ),
                "step_cascade": SceneTemplate(
                    scene_id="cc1_steps",
                    narration=(
                        "Con ClipCut, una app gratuita en Rust, marcas el límite de Discord "
                        "y calcula solito el bitrate y la resolución."
                    ),
                    on_screen_title="3 clics y listo",
                    visual_type="step_cascade",
                    on_screen_bullets=[
                        "1. Arrastra tu clip",
                        "2. Elige Discord (<10 MB)",
                        "3. Exporta con FFmpeg local",
                    ],
                    animation="stagger_cards",
                    sfx="pop",
                    music_energy=0.64,
                ),
                "frame_crop_demo": SceneTemplate(
                    scene_id="cc1_crop",
                    narration=(
                        "Y si también lo quieres para Shorts o Reels, "
                        "recorta al centro en vertical nueve dieciséis o cuadrado uno a uno."
                    ),
                    on_screen_title="16:9 → 9:16 exacto",
                    visual_type="frame_crop_demo",
                    on_screen_bullets=["Vertical 9:16", "Cuadrado 1:1"],
                    animation="scale_punch",
                    sfx="whoosh",
                    music_energy=0.68,
                    callout_tag="AUTO CROP",
                ),
                "waveform_callout": SceneTemplate(
                    scene_id="cc1_callout",
                    narration=(
                        "Tip clave: si el audio no importa, quítalo con un clic "
                        "y el cien por ciento del bitrate se va directo a la imagen."
                    ),
                    on_screen_title="Truco de nitidez",
                    visual_type="waveform_callout",
                    on_screen_bullets=["Sin audio = más bitrate visual", "Límite opcional 30 FPS"],
                    animation="ease_out_up",
                    sfx="pop",
                    music_energy=0.66,
                    callout_tag="PRO TIP",
                ),
                "comparison_split": SceneTemplate(
                    scene_id="cc1_compare",
                    narration=(
                        "Las webs online te ponen colas, anuncios y límites diarios. "
                        "Hacerlo en local con FFmpeg es privado y sin marca de agua."
                    ),
                    on_screen_title="Webs vs local",
                    visual_type="comparison_split",
                    on_screen_bullets=[
                        "Webs: colas y anuncios",
                        "ClipCut: local y privado",
                    ],
                    animation="split_slide",
                    sfx="whoosh",
                    music_energy=0.62,
                ),
                "metric_highlight": SceneTemplate(
                    scene_id="cc1_metric",
                    narration=(
                        "Tienes preset Discord bajo diez megas, WhatsApp bajo veinticinco, "
                        "o el tamaño exacto que tú quieras escribir."
                    ),
                    on_screen_title="Tamaño exacto",
                    visual_type="metric_highlight",
                    metric_value="< 10 MB",
                    metric_label="cálculo automático de bitrate",
                    animation="scale_punch",
                    sfx="pop",
                    music_energy=0.66,
                ),
                "feature_grid": SceneTemplate(
                    scene_id="cc1_grid",
                    narration=(
                        "Además controla velocidad, volumen, quita audio, "
                        "limita a treinta FPS o saca GIFs optimizados."
                    ),
                    on_screen_title="7 modos integrados",
                    visual_type="feature_grid",
                    on_screen_bullets=[
                        "Discord <10 MB",
                        "WhatsApp <25 MB",
                        "Vertical 9:16",
                        "GIF / MP3 / Opus",
                    ],
                    animation="stagger_cards",
                    sfx="pop",
                    music_energy=0.60,
                ),
                "terminal_demo": SceneTemplate(
                    scene_id="cc1_terminal",
                    narration=(
                        "Por debajo orquesta FFmpeg directo en tu equipo, "
                        "con recorte exacto y detección real de GPU."
                    ),
                    on_screen_title="Motor FFmpeg local",
                    visual_type="terminal_demo",
                    terminal_lines=[
                        "// Objetivo Discord: <10 MB auto bitrate",
                        "// Vertical: crop=ih*9/16:ih:(iw-ih*9/16)/2:0",
                        "// Lossless: -ss <ini> -t <dur> -c copy",
                    ],
                    animation="type_reveal",
                    sfx="pop",
                    music_energy=0.60,
                ),
                "app_showcase": SceneTemplate(
                    scene_id="cc1_showcase",
                    narration=(
                        "Aclaro: no es un editor multipista con capas. "
                        "Es una navaja rápida en Rust para sacar clips listos."
                    ),
                    on_screen_title="ClipCut v{cc_version}",
                    visual_type="app_showcase",
                    on_screen_bullets=["Rust + iced 0.13", "Requiere FFmpeg y FFprobe", "MIT"],
                    animation="ease_out_up",
                    sfx="none",
                    music_energy=0.56,
                ),
                "cta_card": SceneTemplate(
                    scene_id="cc1_cta",
                    narration=(
                        "Está gratis y abierto en GitHub. "
                        "¡La próxima vez que Discord te rechace un clip, ya sabes!"
                    ),
                    on_screen_title="NTMatias/clipcut",
                    visual_type="cta_card",
                    on_screen_bullets=["github.com/NTMatias/clipcut", "Gratis · Open Source · MIT"],
                    animation="ease_out_up",
                    sfx="chime",
                    music_energy=0.72,
                ),
            },
        ),
        AngleBlueprint(
            slug="clipcut_vertical_9x16",
            app_key="clipcut",
            angle="Convertir clips horizontales a vertical 9:16 para Shorts/TikTok/Reels",
            title="Pasar jugadas 16:9 a vertical 9:16 sin abrir un editor pesado",
            hook="Abrir un editor gigante solo para recortar una jugada a vertical te roba diez minutos.",
            core_promise="Recorte centrado 9:16 o 1:1 con velocidad (0.5x–2x) y volumen (50%–200%) en local.",
            target_audience="Creadores de Shorts, TikTok y Reels",
            music_mood="upbeat_synth",
            hashtags=["#Shorts", "#TikTok", "#Reels", "#FFmpeg", "#OpenSource"],
            keywords=["vertical", "shorts", "tiktok", "reels", "crop", "video", "editing", "clips"],
            base_scores={
                "interest": 9.3,
                "originality": 8.9,
                "utility": 9.4,
                "demo_ease": 9.2,
                "retention": 9.2,
                "audience_fit": 9.5,
                "resource_availability": 9.4,
                "verifiability": 9.5,
            },
            opening_narration=(
                "¿De verdad abres un editor gigante que tarda un minuto en cargar "
                "solo para pasar un clip horizontal a vertical? ¡No tiene sentido!"
            ),
            scenes_by_type={
                "hook_kinetic": SceneTemplate(
                    scene_id="cc2_hook",
                    narration=(
                        "Subir un clip horizontal tal cual a Shorts mata toda la pantalla. "
                        "¡Y recortarlo al centro toma segundos!"
                    ),
                    on_screen_title="16:9 → Vertical 9:16",
                    visual_type="hook_kinetic",
                    on_screen_bullets=["Sin editores pesados"],
                    animation="pop_in",
                    sfx="riser",
                    music_energy=0.79,
                ),
                "app_demo_video": SceneTemplate(
                    scene_id="cc2_demo",
                    narration=(
                        "Eliges el tramo con fotogramas reales de inicio, mitad y fin, "
                        "y exportas directo desde tu equipo."
                    ),
                    on_screen_title="Corte rápido local",
                    visual_type="app_demo_video",
                    on_screen_bullets=["Línea de tiempo simple", "Sin marcas de agua"],
                    animation="ease_out_up",
                    sfx="whoosh",
                    music_energy=0.66,
                ),
                "step_cascade": SceneTemplate(
                    scene_id="cc2_steps",
                    narration=(
                        "Con ClipCut, hecha en Rust, marcas tus segundos, "
                        "eliges nueve dieciséis y ajustas velocidad si hace falta."
                    ),
                    on_screen_title="Listo para publicar",
                    visual_type="step_cascade",
                    on_screen_bullets=[
                        "1. Marca inicio y fin",
                        "2. Activa vertical 9:16",
                        "3. Exporta con FFmpeg",
                    ],
                    animation="stagger_cards",
                    sfx="pop",
                    music_energy=0.62,
                ),
                "frame_crop_demo": SceneTemplate(
                    scene_id="cc2_crop",
                    narration=(
                        "Así centra el encuadre nueve dieciséis exacto para TikTok, Shorts o Reels, "
                        "¡o cuadrado si lo prefieres!"
                    ),
                    on_screen_title="Encuadre exacto 9:16",
                    visual_type="frame_crop_demo",
                    on_screen_bullets=["crop=ih*9/16:ih", "Opción 1:1"],
                    animation="scale_punch",
                    sfx="whoosh",
                    music_energy=0.68,
                    callout_tag="SHORTS / REELS",
                ),
                "waveform_callout": SceneTemplate(
                    scene_id="cc2_callout",
                    narration=(
                        "¿Tu clip suena bajito? Sube el volumen hasta doscientos por ciento "
                        "o acelera a uno punto cinco x antes de exportar."
                    ),
                    on_screen_title="Audio y ritmo al punto",
                    visual_type="waveform_callout",
                    on_screen_bullets=["Volumen 50% a 200%", "Velocidad 0.5x a 2x"],
                    animation="ease_out_up",
                    sfx="pop",
                    music_energy=0.64,
                ),
                "terminal_demo": SceneTemplate(
                    scene_id="cc2_terminal",
                    narration=(
                        "Por debajo ejecuta el filtro crop exacto de FFmpeg "
                        "sin subir un solo byte a internet."
                    ),
                    on_screen_title="Filtro crop exacto",
                    visual_type="terminal_demo",
                    terminal_lines=[
                        "crop=ih*9/16:ih:(iw-ih*9/16)/2:0",
                        "// Velocidad: 0.5x | 1x | 1.5x | 2x",
                        "// Volumen: 50% a 200%",
                    ],
                    animation="type_reveal",
                    sfx="pop",
                    music_energy=0.62,
                ),
                "comparison_split": SceneTemplate(
                    scene_id="cc2_compare",
                    narration=(
                        "Un editor multipista sirve para proyectos largos; "
                        "para sacar clips verticales diarios, una tool ligera vuela."
                    ),
                    on_screen_title="Editor pesado vs ClipCut",
                    visual_type="comparison_split",
                    on_screen_bullets=[
                        "Multipista: capas y espera",
                        "ClipCut: 9:16 en segundos",
                    ],
                    animation="split_slide",
                    sfx="whoosh",
                    music_energy=0.62,
                ),
                "metric_highlight": SceneTemplate(
                    scene_id="cc2_metric",
                    narration=(
                        "Reúne siete modos distintos: vertical nueve dieciséis, cuadrado, "
                        "corte sin pérdida, Discord y GIF."
                    ),
                    on_screen_title="Formato nativo",
                    visual_type="metric_highlight",
                    metric_value="9:16",
                    metric_label="TikTok · Shorts · Reels",
                    animation="scale_punch",
                    sfx="pop",
                    music_energy=0.66,
                ),
                "feature_grid": SceneTemplate(
                    scene_id="cc2_grid",
                    narration=(
                        "Tienes velocidad de medio a dos x, volumen doscientos por ciento, "
                        "límite de treinta FPS y vista Inicio-Mitad-Fin."
                    ),
                    on_screen_title="Ajustes rápidos",
                    visual_type="feature_grid",
                    on_screen_bullets=[
                        "0.5x · 1x · 1.5x · 2x",
                        "Volumen 50% a 200%",
                        "Límite 30 FPS",
                        "Vista real de frames",
                    ],
                    animation="stagger_cards",
                    sfx="pop",
                    music_energy=0.58,
                ),
                "app_showcase": SceneTemplate(
                    scene_id="cc2_showcase",
                    narration=(
                        "Sin capas ni subtítulos integrados, honestamente: "
                        "hecha solo para recortes ágiles con licencia MIT."
                    ),
                    on_screen_title="ClipCut v{cc_version}",
                    visual_type="app_showcase",
                    on_screen_bullets=["Sin suscripción", "Requiere FFmpeg", "MIT"],
                    animation="ease_out_up",
                    sfx="none",
                    music_energy=0.54,
                ),
                "cta_card": SceneTemplate(
                    scene_id="cc2_cta",
                    narration=(
                        "Te dejo el repo abierto en GitHub por si quieres probarla "
                        "con tu próximo clip."
                    ),
                    on_screen_title="NTMatias/clipcut",
                    visual_type="cta_card",
                    on_screen_bullets=["github.com/NTMatias/clipcut", "Open Source · Local"],
                    animation="ease_out_up",
                    sfx="chime",
                    music_energy=0.70,
                ),
            },
        ),
        AngleBlueprint(
            slug="clipcut_lossless_copy",
            app_key="clipcut",
            angle="Recorte instantáneo sin pérdida (-c copy con -ss y -t exacto)",
            title="Cortar un video largo sin recodificar ni perder calidad",
            hook="Dejar la PC recodificando diez minutos solo para sacar un minuto de video es tirar tiempo.",
            core_promise="Recortar con -ss, -t y -c copy usando ClipCut sin tocar un solo píxel.",
            target_audience="Usuarios que recortan grabaciones largas, demos y VODs",
            music_mood="minimal_tech",
            hashtags=["#FFmpeg", "#Lossless", "#VideoTips", "#Rust", "#OpenSource"],
            keywords=["lossless", "ffmpeg", "copy", "trim", "cut", "video", "vod", "fast"],
            base_scores={
                "interest": 9.1,
                "originality": 9.1,
                "utility": 9.3,
                "demo_ease": 9.2,
                "retention": 9.0,
                "audience_fit": 9.2,
                "resource_availability": 9.4,
                "verifiability": 9.7,
            },
            opening_narration=(
                "Esperar diez minutos a que tu PC recodifique un video de una hora "
                "solo para cortar sesenta segundos, ¡no tiene ningún sentido!"
            ),
            scenes_by_type={
                "hook_kinetic": SceneTemplate(
                    scene_id="cc3_hook",
                    narration=(
                        "¿Sabías que puedes cortar un video en segundos "
                        "sin recodificar ni perder un solo píxel?"
                    ),
                    on_screen_title="Recorte sin pérdida",
                    visual_type="hook_kinetic",
                    on_screen_bullets=["Stream copy con -c copy"],
                    animation="pop_in",
                    sfx="riser",
                    music_energy=0.78,
                ),
                "terminal_demo": SceneTemplate(
                    scene_id="cc3_terminal",
                    narration=(
                        "El secreto es stream copy: FFmpeg copia audio y video tal cual, "
                        "con inicio y duración exactos."
                    ),
                    on_screen_title="Comando exacto",
                    visual_type="terminal_demo",
                    terminal_lines=[
                        "ffmpeg -ss <inicio> -t <duracion>",
                        "  -i clip.mp4 -c copy out.mp4",
                        "// Cero pérdida, casi instantáneo",
                    ],
                    animation="type_reveal",
                    sfx="pop",
                    music_energy=0.64,
                ),
                "app_demo_video": SceneTemplate(
                    scene_id="cc3_demo",
                    narration=(
                        "ClipCut pone una línea de tiempo limpia sobre ese comando "
                        "para no equivocarte con los segundos."
                    ),
                    on_screen_title="Interfaz visual en Rust",
                    visual_type="app_demo_video",
                    on_screen_bullets=["Inicio · Mitad · Fin", "Copia directa -c copy"],
                    animation="ease_out_up",
                    sfx="whoosh",
                    music_energy=0.64,
                ),
                "step_cascade": SceneTemplate(
                    scene_id="cc3_steps",
                    narration=(
                        "Abres tu VOD, marcas dónde empieza y termina el momento, "
                        "y guardas con la misma calidad del original."
                    ),
                    on_screen_title="Rápido y fiel",
                    visual_type="step_cascade",
                    on_screen_bullets=[
                        "1. Carga tu grabación larga",
                        "2. Marca inicio y fin",
                        "3. Exporta con -c copy",
                    ],
                    animation="stagger_cards",
                    sfx="pop",
                    music_energy=0.60,
                ),
                "frame_crop_demo": SceneTemplate(
                    scene_id="cc3_crop",
                    narration=(
                        "Y si luego sí quieres pasarlo a vertical nueve dieciséis, "
                        "solo cambias al modo recodificado en la misma ventana."
                    ),
                    on_screen_title="Modo recode si lo pides",
                    visual_type="frame_crop_demo",
                    on_screen_bullets=["Lossless vs 9:16", "Todo en local"],
                    animation="scale_punch",
                    sfx="whoosh",
                    music_energy=0.64,
                ),
                "waveform_callout": SceneTemplate(
                    scene_id="cc3_callout",
                    narration=(
                        "Nota honesta: en modo sin pérdida no se aplican filtros "
                        "de velocidad ni recorte vertical; ahí sí toca recodificar."
                    ),
                    on_screen_title="Límite claro",
                    visual_type="waveform_callout",
                    on_screen_bullets=["Lossless: copia exacta", "Recode: filtros y 9:16"],
                    animation="ease_out_up",
                    sfx="whoosh",
                    music_energy=0.60,
                ),
                "comparison_split": SceneTemplate(
                    scene_id="cc3_compare",
                    narration=(
                        "Lossless copia flujos y conserva la calidad intacta; "
                        "el modo recodificado habilita nueve dieciséis, velocidad y Discord."
                    ),
                    on_screen_title="Lossless vs Recode",
                    visual_type="comparison_split",
                    on_screen_bullets=[
                        "Lossless: máxima fidelidad",
                        "Recode: 9:16, velocidad y <10 MB",
                    ],
                    animation="split_slide",
                    sfx="whoosh",
                    music_energy=0.62,
                ),
                "metric_highlight": SceneTemplate(
                    scene_id="cc3_metric",
                    narration=(
                        "Son siete modos reunidos en una sola interfaz nativa, "
                        "desde corte directo hasta GIF con paleta adaptativa."
                    ),
                    on_screen_title="7 modos locales",
                    visual_type="metric_highlight",
                    metric_value="7 modos",
                    metric_label="Lossless · Discord · 9:16 · GIF",
                    animation="scale_punch",
                    sfx="pop",
                    music_energy=0.65,
                ),
                "feature_grid": SceneTemplate(
                    scene_id="cc3_grid",
                    narration=(
                        "También extrae solo audio en MP3 o Opus "
                        "y muestra fotogramas reales antes de exportar."
                    ),
                    on_screen_title="Extras útiles",
                    visual_type="feature_grid",
                    on_screen_bullets=["MP3 192 / Opus 96", "GIF optimizado", "Vista real", "FFmpeg local"],
                    animation="stagger_cards",
                    sfx="pop",
                    music_energy=0.58,
                ),
                "app_showcase": SceneTemplate(
                    scene_id="cc3_showcase",
                    narration=(
                        "Hecho en Rust con iced cero trece, gratuito y bajo licencia MIT."
                    ),
                    on_screen_title="ClipCut v{cc_version}",
                    visual_type="app_showcase",
                    on_screen_bullets=["Rust + iced 0.13", "Requiere FFmpeg y FFprobe", "MIT"],
                    animation="ease_out_up",
                    sfx="none",
                    music_energy=0.54,
                ),
                "cta_card": SceneTemplate(
                    scene_id="cc3_cta",
                    narration=(
                        "Lo encuentras abierto en GitHub para cortar tus grabaciones "
                        "en una fracción del tiempo."
                    ),
                    on_screen_title="NTMatias/clipcut",
                    visual_type="cta_card",
                    on_screen_bullets=["github.com/NTMatias/clipcut", "Gratis · MIT"],
                    animation="ease_out_up",
                    sfx="chime",
                    music_energy=0.70,
                ),
            },
        ),
        # ------------------------------------------------------------------
        # ECOSYSTEM (2 distinct angles)
        # ------------------------------------------------------------------
        AngleBlueprint(
            slug="ecosystem_rust_workflow",
            app_key="ecosystem",
            angle="Flujo completo de 3 apps gratuitas open source en Rust",
            title="3 apps ligeras en Rust para preparar, grabar y recortar en Windows",
            hook="¿Por qué seguimos instalando tres programas pesados de gigas para tareas que duran un minuto?",
            core_promise="Conectar SafeTune, StreamLite y ClipCut para optimizar, grabar y publicar clips sin suscripciones.",
            target_audience="Creadores, gamers y developers en Windows",
            music_mood="upbeat_synth",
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
            opening_narration=(
                "¿Te has fijado en cuántos gigas ocupan tres programas distintos "
                "solo para preparar tu PC, grabar pantalla y cortar un clip?"
            ),
            scenes_by_type={
                "hook_kinetic": SceneTemplate(
                    scene_id="eco1_hook",
                    narration=(
                        "¡No hace falta una suite gigante para grabar y compartir clips limpios! "
                        "Tres utilidades pequeñas lo resuelven todo."
                    ),
                    on_screen_title="Flujo ligero en Rust",
                    visual_type="hook_kinetic",
                    on_screen_bullets=["Preparar → Grabar → Recortar"],
                    animation="pop_in",
                    sfx="riser",
                    music_energy=0.80,
                ),
                "terminal_demo": SceneTemplate(
                    scene_id="eco1_terminal",
                    narration=(
                        "Las tres comparten el mismo stack nativo: Rust, iced cero trece "
                        "y FFmpeg local cuando toca video."
                    ),
                    on_screen_title="Stack compartido",
                    visual_type="terminal_demo",
                    terminal_lines=[
                        "safetune   v{st_version}  // HKCU + winget",
                        "streamlite v{sl_version}  // GDI + tee muxer",
                        "clipcut    v{cc_version}  // -c copy + 9:16",
                    ],
                    animation="type_reveal",
                    sfx="pop",
                    music_energy=0.62,
                ),
                "app_demo_video": SceneTemplate(
                    scene_id="eco1_demo",
                    narration=(
                        "Primero limpias el sistema con SafeTune, grabas o transmites con StreamLite, "
                        "y recortas o comprimes con ClipCut."
                    ),
                    on_screen_title="De punta a punta",
                    visual_type="app_demo_video",
                    on_screen_bullets=["SafeTune → StreamLite → ClipCut", "Todo local"],
                    animation="ease_out_up",
                    sfx="whoosh",
                    music_energy=0.66,
                ),
                "step_cascade": SceneTemplate(
                    scene_id="eco1_steps",
                    narration=(
                        "Uno: SafeTune afina Windows con respaldo. "
                        "Dos: StreamLite graba en MKV. Tres: ClipCut deja el clip bajo diez megas."
                    ),
                    on_screen_title="3 pasos, 0 suscripciones",
                    visual_type="step_cascade",
                    on_screen_bullets=[
                        "1. SafeTune: {st_tweaks} tweaks HKCU",
                        "2. StreamLite: DXGI + RTMP",
                        "3. ClipCut: <10 MB y 9:16",
                    ],
                    animation="stagger_cards",
                    sfx="pop",
                    music_energy=0.62,
                ),
                "waveform_callout": SceneTemplate(
                    scene_id="eco1_callout",
                    narration=(
                        "No buscan reemplazar software gigante de estudio; "
                        "solo hacen bien y rápido lo que usas todos los días."
                    ),
                    on_screen_title="Enfoque modular",
                    visual_type="waveform_callout",
                    on_screen_bullets=["Sin telemetría", "Licencia MIT"],
                    animation="ease_out_up",
                    sfx="whoosh",
                    music_energy=0.60,
                ),
                "comparison_split": SceneTemplate(
                    scene_id="eco1_compare",
                    narration=(
                        "Una suite gigante carga funciones que no abres en meses; "
                        "tres apps enfocadas se abren y terminan rápido."
                    ),
                    on_screen_title="Suite gigante vs modular",
                    visual_type="comparison_split",
                    on_screen_bullets=[
                        "Gigante: pesada y llena de menús",
                        "NTM: tres herramientas claras",
                    ],
                    animation="split_slide",
                    sfx="whoosh",
                    music_energy=0.60,
                ),
                "metric_highlight": SceneTemplate(
                    scene_id="eco1_metric",
                    narration=(
                        "Tres herramientas gratuitas, cero suscripciones y procesamiento "
                        "cien por ciento local en tu equipo."
                    ),
                    on_screen_title="Suite modular",
                    visual_type="metric_highlight",
                    metric_value="3 apps",
                    metric_label="Rust · iced 0.13 · Licencia MIT",
                    animation="scale_punch",
                    sfx="pop",
                    music_energy=0.66,
                ),
                "feature_grid": SceneTemplate(
                    scene_id="eco1_grid",
                    narration=(
                        "SafeTune usa registro y winget; StreamLite y ClipCut delegan "
                        "video y audio al FFmpeg que ya tienes en Windows."
                    ),
                    on_screen_title="Cada pieza en su sitio",
                    visual_type="feature_grid",
                    on_screen_bullets=[
                        "SafeTune: HKCU + winget",
                        "StreamLite: Win32 GDI + Core Audio",
                        "ClipCut: -c copy + <10 MB",
                        "Código MIT auditable",
                    ],
                    animation="stagger_cards",
                    sfx="pop",
                    music_energy=0.58,
                ),
                "app_showcase": SceneTemplate(
                    scene_id="eco1_showcase",
                    narration=(
                        "Todas están publicadas con requisitos claros: "
                        "StreamLite y ClipCut piden FFmpeg en PATH."
                    ),
                    on_screen_title="Ecosistema abierto",
                    visual_type="app_showcase",
                    on_screen_bullets=[
                        "SafeTune v{st_version}",
                        "StreamLite v{sl_version}",
                        "ClipCut v{cc_version}",
                    ],
                    animation="ease_out_up",
                    sfx="none",
                    music_energy=0.55,
                ),
                "cta_card": SceneTemplate(
                    scene_id="eco1_cta",
                    narration=(
                        "Los tres repositorios están abiertos en GitHub bajo NTMatias. "
                        "¡Pruébalos y cuéntame cuál te ahorra más tiempo!"
                    ),
                    on_screen_title="github.com/NTMatias",
                    visual_type="cta_card",
                    on_screen_bullets=["SafeTune · StreamLite · ClipCut", "Open Source · MIT"],
                    animation="ease_out_up",
                    sfx="chime",
                    music_energy=0.72,
                ),
            },
        ),
        AngleBlueprint(
            slug="ecosystem_open_source_stack",
            app_key="ecosystem",
            angle="Por qué construir utilidades de escritorio pequeñas en Rust + iced 0.13",
            title="Por qué usar Rust nativo en vez de empaquetar un navegador",
            hook="¿De verdad una app simple para recortar clips necesita cargar un navegador entero en memoria?",
            core_promise="Mostrar el valor práctico de Rust + iced 0.13 + FFmpeg en tres utilidades reales.",
            target_audience="Programadores, fans de Rust y entusiastas open source",
            music_mood="minimal_tech",
            hashtags=["#RustLang", "#iced", "#OpenSource", "#Windows", "#DevLog"],
            keywords=["rust", "gui", "iced", "desktop", "electron", "performance", "open source", "ffmpeg"],
            base_scores={
                "interest": 9.0,
                "originality": 9.1,
                "utility": 8.7,
                "demo_ease": 8.6,
                "retention": 8.9,
                "audience_fit": 9.0,
                "resource_availability": 9.4,
                "verifiability": 9.6,
            },
            opening_narration=(
                "¿Por qué una herramienta para cortar un video tendría que abrir "
                "un navegador completo en segundo plano? ¡Se puede hacer mucho más limpio!"
            ),
            scenes_by_type={
                "hook_kinetic": SceneTemplate(
                    scene_id="eco2_hook",
                    narration=(
                        "¡Una utilidad de escritorio no debería pesar cientos de megas "
                        "solo para dibujar cuatro botones!"
                    ),
                    on_screen_title="Nativo con Rust",
                    visual_type="hook_kinetic",
                    on_screen_bullets=["Rust + iced 0.13 (wgpu)"],
                    animation="pop_in",
                    sfx="riser",
                    music_energy=0.78,
                ),
                "comparison_split": SceneTemplate(
                    scene_id="eco2_compare",
                    narration=(
                        "En vez de arrastrar runtimes pesados, compila nativo "
                        "y llama directo a herramientas que ya viven en tu sistema."
                    ),
                    on_screen_title="Runtime pesado vs nativo",
                    visual_type="comparison_split",
                    on_screen_bullets=[
                        "Navegador embebido: más memoria",
                        "Rust + wgpu: interfaz directa",
                    ],
                    animation="split_slide",
                    sfx="whoosh",
                    music_energy=0.63,
                ),
                "terminal_demo": SceneTemplate(
                    scene_id="eco2_terminal",
                    narration=(
                        "SafeTune habla con registro y winget; StreamLite y ClipCut "
                        "orquestan FFmpeg sin inventar codecs nuevos."
                    ),
                    on_screen_title="Arquitectura honesta",
                    visual_type="terminal_demo",
                    terminal_lines=[
                        "safetune   // Rust + iced 0.13 + HKCU",
                        "streamlite // Rust + GDI + Core Audio",
                        "clipcut    // Rust + FFmpeg local",
                    ],
                    animation="type_reveal",
                    sfx="pop",
                    music_energy=0.60,
                ),
                "app_demo_video": SceneTemplate(
                    scene_id="eco2_demo",
                    narration=(
                        "Así se ven tres proyectos reales hechos con esa filosofía: "
                        "SafeTune, StreamLite y ClipCut."
                    ),
                    on_screen_title="Apps reales en producción",
                    visual_type="app_demo_video",
                    on_screen_bullets=["Interfaz iced 0.13", "Sin telemetría"],
                    animation="ease_out_up",
                    sfx="whoosh",
                    music_energy=0.64,
                ),
                "step_cascade": SceneTemplate(
                    scene_id="eco2_steps",
                    narration=(
                        "La regla es simple: interfaz nativa rápida, cero dependencias innecesarias, "
                        "y delegar trabajo pesado al sistema."
                    ),
                    on_screen_title="3 principios simples",
                    visual_type="step_cascade",
                    on_screen_bullets=[
                        "1. UI nativa en Rust",
                        "2. Herramientas del sistema",
                        "3. Código MIT auditable",
                    ],
                    animation="stagger_cards",
                    sfx="pop",
                    music_energy=0.58,
                ),
                "waveform_callout": SceneTemplate(
                    scene_id="eco2_callout",
                    narration=(
                        "Si estás aprendiendo GUI en Rust, tener proyectos reales pequeños "
                        "vale oro para ver cómo se arma todo."
                    ),
                    on_screen_title="Aprendizaje real",
                    visual_type="waveform_callout",
                    on_screen_bullets=["Código legible", "Repos públicos MIT"],
                    animation="ease_out_up",
                    sfx="whoosh",
                    music_energy=0.60,
                ),
                "metric_highlight": SceneTemplate(
                    scene_id="eco2_metric",
                    narration=(
                        "Tres repositorios públicos con licencia MIT, "
                        "listos para leer, compilar o proponer mejoras."
                    ),
                    on_screen_title="100% abierto",
                    visual_type="metric_highlight",
                    metric_value="MIT",
                    metric_label="3 proyectos abiertos en Rust",
                    animation="scale_punch",
                    sfx="pop",
                    music_energy=0.64,
                ),
                "feature_grid": SceneTemplate(
                    scene_id="eco2_grid",
                    narration=(
                        "Cada app resuelve una sola tarea: SafeTune afina Windows, "
                        "StreamLite graba pantalla y ClipCut recorta o comprime."
                    ),
                    on_screen_title="Una tarea por app",
                    visual_type="feature_grid",
                    on_screen_bullets=[
                        "SafeTune: HKCU + winget",
                        "StreamLite: Win32 GDI",
                        "ClipCut: FFmpeg + FFprobe",
                        "Licencia MIT",
                    ],
                    animation="stagger_cards",
                    sfx="pop",
                    music_energy=0.58,
                ),
                "app_showcase": SceneTemplate(
                    scene_id="eco2_showcase",
                    narration=(
                        "Si quieres probar GUI nativa en Windows, "
                        "los tres proyectos son un buen punto de partida."
                    ),
                    on_screen_title="Ecosistema NTM",
                    visual_type="app_showcase",
                    on_screen_bullets=[
                        "SafeTune v{st_version}",
                        "StreamLite v{sl_version}",
                        "ClipCut v{cc_version}",
                    ],
                    animation="ease_out_up",
                    sfx="none",
                    music_energy=0.54,
                ),
                "cta_card": SceneTemplate(
                    scene_id="eco2_cta",
                    narration=(
                        "Tienes el código abierto en GitHub bajo NTMatias. "
                        "¡Pásate y manda tus ideas!"
                    ),
                    on_screen_title="github.com/NTMatias",
                    visual_type="cta_card",
                    on_screen_bullets=["NTMatias en GitHub", "Rust · iced 0.13 · MIT"],
                    animation="ease_out_up",
                    sfx="chime",
                    music_energy=0.70,
                ),
            },
        ),
    ]


class GroundedLocalProvider(AIProvider):
    """Offline deterministic provider with organic storytelling and auto-rotation."""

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

        if len(candidates) < 6 and selected_bps:
            variant_frames = [
                ("quick_tip", "Tip rápido", "Versión directa enfocada en un solo problema práctico.", -0.35),
                ("myth_check", "Mito vs realidad", "Enfoque honesto aclarando límites reales.", -0.45),
                ("dev_angle", "Por dentro", "Mirada técnica al comando o decisión de diseño real.", -0.40),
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

    def _scrub_app_name_for_hook(self, narration: str, app_key: str, opening_fallback: str) -> str:
        """Guarantee scene 0 NEVER drops the app name (organic problem-first opening)."""
        names = ("safetune", "streamlite", "clipcut")
        low = narration.lower()
        if any(n in low for n in names):
            return opening_fallback
        return narration

    def _ensure_no_consecutive_visuals(self, scenes: list[SceneSpec]) -> list[SceneSpec]:
        fallback_cycle: list[VisualType] = [
            "app_showcase",
            "feature_grid",
            "comparison_split",
            "metric_highlight",
            "terminal_demo",
            "step_cascade",
            "waveform_callout",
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
        *,
        theme_override: str | None = None,
        voice_override: str | None = None,
        used_themes: list[str] | None = None,
        used_voices: list[str] | None = None,
        used_archetypes: list[str] | None = None,
        recent_moods: list[str] | None = None,
        archetype_override: str | None = None,
    ) -> Storyboard:
        bp = self.get_blueprint(idea.slug)
        if bp is None:
            candidates = self.list_blueprints(idea.app_key)
            bp = candidates[0] if candidates else self._blueprints[0]

        ctx = self._context(truth_base)
        cta_url = self._cta_url(idea.app_key, truth_base)
        primary_sources = list(brief.primary_sources[:3]) or [cta_url]

        visual_theme = select_visual_theme(idea.app_key, used_themes=used_themes, theme_override=theme_override)
        voice_persona = select_voice_persona(idea.app_key, used_voices=used_voices, voice_override=voice_override)
        archetype = (
            archetype_override
            if archetype_override in NARRATIVE_ARCHETYPES
            else select_archetype(idea.app_key, used_archetypes=used_archetypes)
        )
        music_mood = select_music_mood(idea.app_key, visual_theme, recent_moods=recent_moods)
        accent, secondary = VISUAL_THEMES[visual_theme]

        seq = get_archetype_sequence(archetype, idea.app_key)

        # Build ordered SceneTemplates from archetype sequence
        templates: list[SceneTemplate] = []
        used_vtypes: set[VisualType] = set()
        for vtype in seq:
            tmpl = bp.scenes_by_type.get(vtype)
            if tmpl is None:
                # Fallback to any unused template in bank
                for alt_vt, alt_t in bp.scenes_by_type.items():
                    if alt_vt not in used_vtypes and alt_vt != "cta_card":
                        tmpl = alt_t
                        break
            if tmpl is not None:
                templates.append(tmpl)
                used_vtypes.add(tmpl.visual_type)

        # For horizontal videos, insert 1 extra informative scene before CTA
        if video_format == VideoFormat.HORIZONTAL and len(templates) < 7:
            for extra_vt in ("app_showcase", "comparison_split", "metric_highlight", "feature_grid"):
                if extra_vt not in used_vtypes and extra_vt in bp.scenes_by_type:
                    templates.insert(len(templates) - 1, bp.scenes_by_type[extra_vt])
                    used_vtypes.add(extra_vt)
                    break

        transitions = _pick_transitions(len(templates), seed_offset=len(used_archetypes or []) + APP_VOICE_OFFSETS.get(idea.app_key, 0))

        scenes: list[SceneSpec] = []
        for idx, tmpl in enumerate(templates):
            raw_narration = _fmt(tmpl.narration, ctx)
            if idx == 0:
                if tmpl.visual_type != "hook_kinetic":
                    raw_narration = _fmt(bp.opening_narration, ctx)
                raw_narration = self._scrub_app_name_for_hook(
                    raw_narration, idea.app_key, _fmt(bp.opening_narration, ctx)
                )
            pitch, rate = get_scene_prosody(tmpl.visual_type, idx)
            scene = SceneSpec(
                index=idx,
                scene_id=tmpl.scene_id,
                narration=raw_narration,
                estimated_duration_s=_estimate_duration_s(raw_narration),
                on_screen_title=_fmt(tmpl.on_screen_title, ctx),
                on_screen_bullets=[_fmt(b, ctx) for b in tmpl.on_screen_bullets],
                terminal_lines=[_fmt(line, ctx) for line in tmpl.terminal_lines],
                metric_value=_fmt(tmpl.metric_value, ctx),
                metric_label=_fmt(tmpl.metric_label, ctx),
                visual_type=tmpl.visual_type,
                animation=tmpl.animation,
                transition=transitions[idx],
                sfx=("riser" if idx == 0 else ("chime" if idx == len(templates) - 1 else tmpl.sfx)),
                music_energy=tmpl.music_energy,
                accent_color=accent,
                secondary_color=secondary,
                app_key=idea.app_key,
                source_refs=primary_sources,
                voice_pitch=pitch,
                voice_rate=rate,
                callout_tag=tmpl.callout_tag,
            )
            scenes.append(scene)

        scenes = self._ensure_no_consecutive_visuals(scenes)
        apply_dynamic_prosody(scenes)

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
            music_mood=music_mood,
            visual_theme=visual_theme,
            voice_persona=voice_persona,
            narrative_archetype=archetype,
            scenes=scenes,
            cta_url=cta_url,
        )

    def generate_json(
        self,
        prompt: str,
        schema_hint: str,
        system_prompt: str = "",
    ) -> dict[str, Any] | None:
        return None
