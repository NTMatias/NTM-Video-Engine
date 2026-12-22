from __future__ import annotations

import html
import json
import logging
import math
import re
import shutil
import subprocess
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from core.config import EngineConfig
from core.models import SceneSpec, Storyboard, VideoFormat, VoiceClip
from core.truth_base import AppTruth
from engines.visuals.themes import VisualTheme, get_theme, hex_to_rgb

logger = logging.getLogger("ntm_engine.hyperframes_composer")

RUNTIME_FILES = (
    ("motion.js", "motion.js"),
    ("fonts.css", "fonts.css"),
    ("vendor/gsap.min.js", "vendor/gsap.min.js"),
    ("fonts/InterVariable.woff2", "fonts/InterVariable.woff2"),
)


@dataclass
class HyperFramesProject:
    project_dir: Path
    index_html: Path
    assets_dir: Path
    duration_s: float
    width: int
    height: int
    fps: int
    used_authentic_media_count: int
    scene_count: int
    theme_name: str
    sfx_events: list[dict[str, Any]] = field(default_factory=list)


def _esc(text: str) -> str:
    return html.escape(str(text or ""), quote=True)


def _compute_rms_envelope(wav_path: Path | None, fps: int, duration_s: float) -> list[float]:
    """Compute a normalized [0.0..1.0] RMS audio envelope sampled at `fps`."""
    n_frames = max(1, int(math.ceil(duration_s * fps)))
    if wav_path is None or not Path(wav_path).is_file():
        return [round(0.35 + 0.25 * math.sin(i * 0.28), 3) for i in range(n_frames)]
    try:
        with wave.open(str(wav_path), "rb") as wf:
            n_ch = wf.getnchannels()
            sw = wf.getsampwidth()
            sr = wf.getframerate()
            raw = wf.readframes(wf.getnframes())
        if not raw or sr <= 0:
            return [0.3] * n_frames
        if sw == 2:
            arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        elif sw == 4:
            arr = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
        else:
            return [0.3] * n_frames
        if n_ch > 1:
            arr = arr.reshape(-1, n_ch).mean(axis=1)
        win = max(1, int(sr / fps))
        out: list[float] = []
        for i in range(n_frames):
            s = i * win
            chunk = arr[s : s + win]
            if chunk.size == 0:
                out.append(0.0)
            else:
                out.append(float(np.sqrt(np.mean(chunk * chunk))))
        peak = max(out) if out else 1.0
        if peak < 1e-5:
            return [0.15] * n_frames
        # Slight power curve so speech peaks look lively
        return [round(min(1.0, (v / peak) ** 0.72), 3) for v in out]
    except Exception as exc:
        logger.debug("RMS envelope fallback: %s", exc)
        return [round(0.35 + 0.25 * math.sin(i * 0.28), 3) for i in range(n_frames)]


def _copy_runtime(cfg: EngineConfig, hf_root: Path) -> None:
    src_runtime = cfg.root / "skills" / "motionmaxxing" / "runtime"
    dst_runtime = hf_root / "runtime"
    dst_runtime.mkdir(parents=True, exist_ok=True)
    for rel_src, rel_dst in RUNTIME_FILES:
        s = src_runtime / rel_src
        d = dst_runtime / rel_dst
        if not s.is_file():
            raise FileNotFoundError(f"Missing MotionMaxxing runtime asset: {s}")
        d.parent.mkdir(parents=True, exist_ok=True)
        if not d.is_file() or d.stat().st_size != s.stat().st_size:
            shutil.copy2(s, d)

    disney_src = cfg.root / "engines" / "visuals" / "disney_choreography.js"
    if not disney_src.is_file():
        raise FileNotFoundError(f"Missing Disney choreography module: {disney_src}")
    shutil.copy2(disney_src, dst_runtime / "disney_choreography.js")


def _extract_demo_frames(
    demo_mp4: Path,
    out_dir: Path,
    fps: int = 12,
    max_width: int = 960,
    max_frames: int = 72,
) -> list[str]:
    """Pre-extract real app demo MP4 into lightweight JPEGs for 100% deterministic 0ms seek."""
    out_dir.mkdir(parents=True, exist_ok=True)
    existing = sorted(out_dir.glob("f_*.jpg"))
    if len(existing) >= 8:
        return [f"assets/{out_dir.name}/{p.name}" for p in existing]
    for old in existing:
        old.unlink(missing_ok=True)
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(demo_mp4),
        "-vf", f"fps={fps},scale='min({max_width},iw)':-2",
        "-frames:v", str(max_frames),
        "-q:v", "3",
        str(out_dir / "f_%03d.jpg"),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
    if res.returncode != 0:
        logger.warning("Failed extracting demo frames from %s: %s", demo_mp4, res.stderr.strip())
        return []
    frames = sorted(out_dir.glob("f_*.jpg"))
    return [f"assets/{out_dir.name}/{p.name}" for p in frames]


def _prepare_app_media(
    app_key: str,
    truth_base: dict[str, AppTruth] | None,
    cfg: EngineConfig,
    hf_assets: Path,
) -> tuple[list[str], list[str]]:
    """Copy authentic app screenshots and extract demo JPEG frames into hf_assets.

    Returns (rel_screenshot_paths, rel_demo_frame_paths).
    """
    app_keys = [app_key] if app_key != "ecosystem" else ["safetune", "streamlite", "clipcut"]
    rel_shots: list[str] = []
    rel_demo_frames: list[str] = []

    for ak in app_keys:
        shot_candidates: list[Path] = []
        demo_candidates: list[Path] = []
        if truth_base and ak in truth_base:
            shot_candidates.extend(Path(p) for p in truth_base[ak].screenshots)
        shot_dir = cfg.screenshots_dir / ak
        if shot_dir.is_dir():
            shot_candidates.extend(sorted(shot_dir.glob("*.png")))
        demo_dir = cfg.demos_dir / ak
        if demo_dir.is_dir():
            demo_candidates.extend(sorted(demo_dir.glob("*.mp4")))

        # Deduplicate while preserving order
        seen: set[str] = set()
        dst_shot_dir = hf_assets / f"shots_{ak}"
        dst_shot_dir.mkdir(parents=True, exist_ok=True)
        for p in shot_candidates:
            rp = str(p.resolve())
            if rp in seen or not p.is_file():
                continue
            seen.add(rp)
            dst = dst_shot_dir / p.name
            if not dst.is_file() or dst.stat().st_size != p.stat().st_size:
                shutil.copy2(p, dst)
            rel_shots.append(f"assets/shots_{ak}/{p.name}")

        if demo_candidates and not rel_demo_frames:
            frames_dir = hf_assets / f"demo_frames_{ak}"
            rel_demo_frames = _extract_demo_frames(demo_candidates[0], frames_dir, fps=12, max_width=960, max_frames=72)

    return rel_shots, rel_demo_frames


def _build_subtitle_chunks(
    storyboard: Storyboard,
    voice_clips: list[VoiceClip],
    total_duration_s: float,
    max_words_per_chunk: int = 4,
) -> list[dict[str, Any]]:
    """Build clean word-by-word subtitle chunks aligned to exact TTS word_timings."""
    clip_map = {vc.scene_index: vc for vc in voice_clips}
    chunks: list[dict[str, Any]] = []

    for scene in storyboard.scenes:
        vc = clip_map.get(scene.index)
        if vc is None:
            continue
        words_timed: list[dict[str, Any]] = []
        if vc.word_timings:
            for wt in vc.word_timings:
                w = str(wt.get("word") or "").strip()
                if not w:
                    continue
                s = float(wt.get("start_s", vc.start_s))
                e = float(wt.get("end_s", s + 0.25))
                words_timed.append({"w": w, "s": round(s, 3), "e": round(max(s + 0.06, e), 3)})

        if not words_timed:
            raw_words = [w for w in scene.narration.split() if w.strip()]
            if not raw_words:
                continue
            span = max(0.3, (vc.end_s - vc.start_s) or vc.duration_s)
            total_chars = max(1, sum(max(2, len(w)) for w in raw_words))
            cur = vc.start_s
            for w in raw_words:
                frac = max(2, len(w)) / total_chars
                dur = max(0.08, span * frac)
                words_timed.append({"w": w, "s": round(cur, 3), "e": round(cur + dur, 3)})
                cur += dur

        # Split into punchy 2-4 word chunks (breaks softly on punctuation)
        cur_group: list[dict[str, Any]] = []
        for idx, wt in enumerate(words_timed):
            cur_group.append(wt)
            ends_sentence = wt["w"].endswith((".", "!", "?", ";", ":"))
            ends_comma = wt["w"].endswith(",") and len(cur_group) >= 2
            remaining = len(words_timed) - (idx + 1)
            if (
                ends_sentence
                or ends_comma
                or len(cur_group) >= max_words_per_chunk
                or (len(cur_group) == max_words_per_chunk - 1 and remaining == 1)
            ):
                chunks.append({
                    "s": cur_group[0]["s"],
                    "e": round(min(total_duration_s, cur_group[-1]["e"] + 0.14), 3),
                    "words": cur_group,
                })
                cur_group = []
        if cur_group:
            chunks.append({
                "s": cur_group[0]["s"],
                "e": round(min(total_duration_s, cur_group[-1]["e"] + 0.14), 3),
                "words": cur_group,
            })

    # Ensure zero overlaps between sequential subtitle chunks
    for i in range(len(chunks) - 1):
        if chunks[i]["e"] > chunks[i + 1]["s"]:
            chunks[i]["e"] = round(max(chunks[i]["s"] + 0.05, chunks[i + 1]["s"] - 0.02), 3)
    return chunks


def _scene_windows(
    storyboard: Storyboard,
    voice_clips: list[VoiceClip],
    total_duration_s: float,
) -> list[tuple[SceneSpec, float, float]]:
    """Compute contiguous [start_s, end_s] windows covering [0, total_duration_s] without gaps."""
    clip_map = {vc.scene_index: vc for vc in voice_clips}
    scenes = storyboard.scenes
    windows: list[tuple[SceneSpec, float, float]] = []
    if not scenes:
        return windows

    starts: list[float] = []
    for i, sc in enumerate(scenes):
        if i == 0:
            starts.append(0.0)
        elif sc.index in clip_map:
            starts.append(max(starts[-1] + 0.4, round(float(clip_map[sc.index].start_s) - 0.08, 3)))
        else:
            prev_est = scenes[i - 1].estimated_duration_s
            starts.append(round(starts[-1] + max(1.5, prev_est), 3))

    for i, sc in enumerate(scenes):
        s = starts[i]
        e = starts[i + 1] if (i + 1 < len(scenes)) else round(total_duration_s, 3)
        if e <= s + 0.25:
            e = s + 0.5
        windows.append((sc, s, e))
    return windows


def _split_display_headline(title: str) -> tuple[str, str]:
    """Split a short title into (primary_part, accent_part) for bold editorial two-tone styling."""
    words = [w for w in (title or "").strip().split() if w]
    if not words:
        return "", ""
    if len(words) == 1:
        return "", words[0]
    if len(words) == 2:
        return words[0], words[1]
    # Highlight numeric/key tail words in accent color like the reference video
    cut = 1 if words[0][0].isdigit() else max(1, len(words) - max(1, len(words) // 2))
    return " ".join(words[:cut]), " ".join(words[cut:])


def _extract_numeric_metric(metric_value: str) -> tuple[float, str, str, bool]:
    """Parse e.g. '<10 MB' or '38' or '100%' -> (number, prefix, suffix, is_int)."""
    raw = (metric_value or "").strip()
    m = re.match(r"^([^0-9.-]*)(-?\d+(?:[.,]\d+)?)(.*)$", raw)
    if not m:
        return 0.0, "", raw, True
    prefix, num_s, suffix = m.group(1), m.group(2).replace(",", "."), m.group(3)
    val = float(num_s)
    is_int = "." not in num_s
    return val, prefix, suffix, is_int


def _theme_css_vars(theme: VisualTheme) -> str:
    tr, tg, tb = hex_to_rgb(theme.text_primary)
    ar, ag, ab = hex_to_rgb(theme.accent)
    sr, sg, sb = hex_to_rgb(theme.secondary)
    if theme.is_light:
        grid_line = f"rgba({tr},{tg},{tb},0.065)"
        shadow_col = f"rgba({tr},{tg},{tb},0.14)"
        ink_border = theme.border if theme.name == "paper_studio" else theme.text_primary
        code_bg = "#141418"
        code_ink = "#F5F5F4"
        ped_top = "#FFFFFF"
        ped_side = "#EAE6DA" if theme.name == "paper_studio" else theme.surface_alt
        sub_bg = "transparent"
        chip_white = "#FFFFFF"
        chip_dark = "#141418"
    else:
        grid_line = f"rgba({ar},{ag},{ab},0.10)"
        shadow_col = "rgba(0,0,0,0.45)"
        ink_border = f"rgba(255,255,255,0.20)"
        code_bg = "#0B0D14"
        code_ink = "#F8FAFC"
        ped_top = theme.surface_alt
        ped_side = theme.surface
        sub_bg = "rgba(6,8,14,0.45)"
        chip_white = theme.surface_alt
        chip_dark = theme.accent

    return f"""
    --bg-top: {theme.bg_top};
    --bg-bottom: {theme.bg_bottom};
    --grid-line: {grid_line};
    --accent: {theme.accent};
    --accent-rgb: {ar},{ag},{ab};
    --secondary: {theme.secondary};
    --secondary-rgb: {sr},{sg},{sb};
    --ink: {theme.text_primary};
    --ink-soft: {theme.text_secondary};
    --ink-muted: {theme.text_muted};
    --surface: {theme.surface};
    --surface-alt: {theme.surface_alt};
    --border-ink: {ink_border};
    --shadow: {shadow_col};
    --code-bg: {code_bg};
    --code-ink: {code_ink};
    --ped-top: {ped_top};
    --ped-side: {ped_side};
    --sub-bg: {sub_bg};
    --chip-white: {chip_white};
    --chip-dark: {chip_dark};
    """


def _svg_cursor(cursor_id: str, accent: str) -> str:
    return (
        f'<svg id="{cursor_id}" class="cursor-svg" viewBox="0 0 64 64" width="68" height="68" '
        f'aria-hidden="true">'
        f'<path d="M10 6 L10 52 L22 40 L31 58 L39 54 L30 37 L46 37 Z" '
        f'fill="#FFFFFF" stroke="#111111" stroke-width="4" stroke-linejoin="round"/>'
        f'<circle cx="13" cy="10" r="3" fill="{accent}"/>'
        f'</svg>'
    )


def _svg_icon(kind: str, color: str) -> str:
    icons = {
        "bolt": f'<path d="M36 6 L12 36 H30 L28 58 L52 28 H34 Z" fill="{color}" stroke="#111111" stroke-width="3.5" stroke-linejoin="round"/>',
        "shield": f'<path d="M32 6 L54 14 V31 C54 45 43 54 32 58 C21 54 10 45 10 31 V14 Z" fill="{color}" stroke="#111111" stroke-width="3.5" stroke-linejoin="round"/><path d="M22 32 L29 39 L43 24" fill="none" stroke="#FFFFFF" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>',
        "video": f'<rect x="6" y="16" width="36" height="32" rx="7" fill="{color}" stroke="#111111" stroke-width="3.5"/><path d="M42 26 L58 18 V46 L42 38 Z" fill="#FFFFFF" stroke="#111111" stroke-width="3.5" stroke-linejoin="round"/>',
        "scissors": f'<circle cx="18" cy="20" r="8" fill="none" stroke="{color}" stroke-width="5"/><circle cx="18" cy="44" r="8" fill="none" stroke="{color}" stroke-width="5"/><path d="M24 25 L54 46 M24 39 L54 18" stroke="#111111" stroke-width="5" stroke-linecap="round"/>',
        "check": f'<circle cx="32" cy="32" r="24" fill="{color}" stroke="#111111" stroke-width="3.5"/><path d="M20 33 L28 41 L45 23" fill="none" stroke="#FFFFFF" stroke-width="5.5" stroke-linecap="round" stroke-linejoin="round"/>',
        "bookmark": f'<path d="M16 10 H48 V54 L32 42 L16 54 Z" fill="{color}" stroke="#111111" stroke-width="4" stroke-linejoin="round"/>',
        "layers": f'<polygon points="32,8 56,22 32,36 8,22" fill="{color}" stroke="#111111" stroke-width="3.5" stroke-linejoin="round"/><polyline points="8,34 32,48 56,34" fill="none" stroke="#111111" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>',
        "sliders": f'<line x1="12" y1="20" x2="52" y2="20" stroke="#111111" stroke-width="4" stroke-linecap="round"/><circle cx="24" cy="20" r="7" fill="{color}" stroke="#111111" stroke-width="3.5"/><line x1="12" y1="44" x2="52" y2="44" stroke="#111111" stroke-width="4" stroke-linecap="round"/><circle cx="42" cy="44" r="7" fill="{color}" stroke="#111111" stroke-width="3.5"/>',
    }
    return f'<svg viewBox="0 0 64 64" width="54" height="54" aria-hidden="true">{icons.get(kind, icons["bolt"])}</svg>'


def _pedestal_html(ped_id: str, width_px: int, height_px: int = 58, accent_band: bool = True) -> str:
    band_col = "var(--accent)" if accent_band else "var(--ink)"
    return f"""
    <div class="pedestal" id="{ped_id}" style="width:{width_px}px;height:{height_px}px;" aria-hidden="true">
      <div class="ped-shadow"></div>
      <div class="ped-base"></div>
      <div class="ped-band" style="background:{band_col};"></div>
      <div class="ped-top"></div>
    </div>
    """


def _render_headline_html(title: str, el_id: str, size_px: int, accent_first: bool = False) -> str:
    p1, p2 = _split_display_headline(title)
    if accent_first and p2:
        p1_cls, p2_cls = "hl-accent", "hl-ink"
    else:
        p1_cls, p2_cls = "hl-ink", "hl-accent"
    parts: list[str] = []
    if p1:
        parts.append(f'<span class="{p1_cls}">{_esc(p1)}</span>')
    if p2:
        parts.append(f'<span class="{p2_cls}">{_esc(p2)}</span>')
    return (
        f'<h1 id="{el_id}" class="display-headline" style="font-size:{size_px}px;">'
        + " ".join(parts)
        + "</h1>"
    )


def _floating_chips_html(scene_idx: int, count: int = 6) -> str:
    """Floating tactile editorial rounded squares for depth & continuous alive motion."""
    positions = [
        (8, 17, 26, "accent", -12),
        (86, 20, 22, "white", 16),
        (13, 62, 20, "dark", 20),
        (88, 56, 28, "accent", -18),
        (19, 34, 18, "white", 10),
        (78, 40, 20, "dark", -14),
        (26, 70, 16, "accent", 8),
        (74, 14, 18, "white", -8),
    ]
    out: list[str] = []
    for k in range(min(count, len(positions))):
        px, py, sz, kind, rot = positions[(k + scene_idx * 2) % len(positions)]
        cls = f"deco-chip deco-{kind}"
        out.append(
            f'<div id="chip-{scene_idx}-{k}" class="{cls}" '
            f'style="left:{px}%;top:{py}%;width:{sz}px;height:{sz}px;transform:rotate({rot}deg);" '
            f'aria-hidden="true"></div>'
        )
    return "\n".join(out)


def _build_scene_markup_and_js(
    scene: SceneSpec,
    idx: int,
    start_s: float,
    end_s: float,
    fps: int,
    w: int,
    h: int,
    theme: VisualTheme,
    shots: list[str],
    demo_frames: list[str],
    rms_env: list[float],
    shot_cursor: list[int],
    is_last: bool,
) -> tuple[str, str, bool]:
    """Generate HTML markup and seek-safe GSAP/Disney/MotionMaxxing JS for one scene."""
    is_vertical = h > w
    f0 = int(round(start_s * fps))
    f1 = int(round(end_s * fps))
    dur_f = max(18, f1 - f0)
    used_real = False

    def next_shot() -> str | None:
        if not shots:
            return None
        p = shots[shot_cursor[0] % len(shots)]
        shot_cursor[0] += 1
        return p

    vtype = scene.visual_type
    if vtype == "app_demo_video" and not demo_frames:
        vtype = "app_showcase" if shots else "feature_grid"
    if vtype in ("app_showcase", "frame_crop_demo") and not shots:
        vtype = "feature_grid"

    hl_size = int(min(104 if is_vertical else 92, max(68, w * (0.088 if is_vertical else 0.056))))
    chips = _floating_chips_html(idx, count=6)
    bullets = [b.strip() for b in scene.on_screen_bullets if b.strip()][:4]
    app_label = {"safetune": "SafeTune", "streamlite": "StreamLite", "clipcut": "ClipCut"}.get(scene.app_key, "NTM")

    body_html = ""
    js_lines: list[str] = []

    # Animate ambient floating chips for every scene (living background, zero dead frames)
    for k in range(6):
        amp_y = 10 + (k % 3) * 5
        amp_x = 5 + (k % 2) * 4
        rot_d = 6 if k % 2 == 0 else -6
        js_lines.append(
            f"D.livingDrift(M, '#chip-{idx}-{k}', {f0}, {f1}, {amp_x}, {amp_y}, {rot_d}, {0.06 + (k % 3) * 0.015:.3f});"
        )

    # Cut-in event for look.py
    if idx > 0:
        js_lines.append(f"M.mark({f0}, 'cut', 'scene_{idx}_{vtype}');")

    # ------------------------------------------------------------------
    # 1. HOOK KINETIC — Tactile 3D numbered pedestals + oversize display
    # ------------------------------------------------------------------
    if vtype == "hook_kinetic":
        # Tactile numbered pedestals inspired by reference video frame 01
        cards_html = []
        for ci in range(3):
            is_hi = ci == 2
            c_cls = "tactile-cube cube-accent" if is_hi else "tactile-cube cube-white"
            cards_html.append(
                f'<div class="ped-col" id="hk-col-{idx}-{ci}">'
                f'  <div class="{c_cls}" id="hk-cube-{idx}-{ci}" data-ui="1">'
                f'    <span class="cube-num">{ci + 1}</span>'
                f'  </div>'
                f'  {_pedestal_html(f"hk-ped-{idx}-{ci}", 220 if is_vertical else 210, 56, accent_band=is_hi)}'
                f'</div>'
            )
        hl_html = _render_headline_html(scene.on_screen_title, f"hk-hl-{idx}", hl_size + 10, accent_first=True)
        tag_html = (
            f'<div class="hero-pill" id="hk-pill-{idx}" data-ui="1">{_esc(scene.callout_tag)}</div>'
            if scene.callout_tag else ""
        )
        body_html = f"""
        <div class="scene-stage stage-center" id="wrap-{idx}">
          <div class="hk-top">
            {tag_html}
            {hl_html}
          </div>
          <div class="ped-row">
            {''.join(cards_html)}
          </div>
        </div>
        """
        js_lines += [
            f"D.oversizeArrival(M, '#hk-hl-{idx}', {f0 + 1}, 1.58, {{ frames: 10, fromY: -20 }});",
        ]
        if scene.callout_tag:
            js_lines.append(f"D.squashLand(M, '#hk-pill-{idx}', {f0 + 2}, {{ dropY: -40, enterFrames: 6 }});")
        js_lines += [
            f"D.squashLand(M, '#hk-col-{idx}-0', {f0 + 5}, {{ dropY: -78, enterFrames: 7 }});",
            f"D.squashLand(M, '#hk-col-{idx}-1', {f0 + 9}, {{ dropY: -92, enterFrames: 7 }});",
            f"D.squashLand(M, '#hk-col-{idx}-2', {f0 + 13}, {{ dropY: -108, enterFrames: 8 }});",
            f"D.squashPress(M, '#hk-cube-{idx}-2', {f0 + 30}, {{ scaleX: 1.09, scaleY: 0.87, yDip: 8 }});",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 3, 6, 0.4, 0.065);",
        ]

    # ------------------------------------------------------------------
    # 2. APP SHOWCASE — Huge real UI window (>=84% W) + Bezier cursor click
    # ------------------------------------------------------------------
    elif vtype == "app_showcase":
        shot_rel = next_shot()
        used_real = shot_rel is not None
        frame_w = int(w * (0.90 if is_vertical else 0.72))
        hl_html = _render_headline_html(scene.on_screen_title, f"as-hl-{idx}", hl_size - 6)
        pill_text = bullets[0] if bullets else (scene.callout_tag or f"{app_label} · Real UI")
        body_html = f"""
        <div class="scene-stage stage-center" id="wrap-{idx}">
          <div class="stage-head">{hl_html}</div>
          <div class="app-stage-3d" id="as-card-wrap-{idx}">
            <div class="app-frame-tactile" id="as-frame-{idx}" data-ui="captured" style="width:{frame_w}px;">
              <img class="app-img" src="{shot_rel}" alt="{_esc(app_label)} real interface" />
              <div class="click-ripple" id="as-rip-{idx}" aria-hidden="true"></div>
            </div>
            <div class="floating-pill-tag" id="as-pill-{idx}" data-ui="1">{_esc(pill_text)}</div>
            <div class="ground-shadow" style="width:{int(frame_w * 0.84)}px;"></div>
          </div>
          {_svg_cursor(f"as-cur-{idx}", theme.accent)}
        </div>
        """
        click_f = min(f1 - 12, f0 + max(24, int(dur_f * 0.52)))
        cx_to = int(w * (0.58 if is_vertical else 0.54))
        cy_to = int(h * (0.48 if is_vertical else 0.54))
        js_lines += [
            f"D.oversizeArrival(M, '#as-hl-{idx}', {f0}, 1.42, {{ frames: 9 }});",
            f"D.squashLand(M, '#as-frame-{idx}', {f0 + 4}, {{ dropY: -55, enterFrames: 8, squashX: 1.04, squashY: 0.94 }});",
            f"M.kf('#as-card-wrap-{idx}', 'scale', [[{f0}, 0.96, 'cruise'], [{f0 + 18}, 1.02, 'softLand'], [{f1}, 1.055, 'cruise']]);",
            f"D.anticipateLaunch(M, '#as-pill-{idx}', {f0 + 12}, -90, 0, {{ mode: 'enter', launchFrames: 10 }});",
            f"D.arcCursor(M, '#as-cur-{idx}', {{ x: {int(w * 0.88)}, y: {int(h * 0.68)} }}, {{ x: {cx_to}, y: {cy_to} }}, {f0 + 14}, 16, {click_f}, {{ targetEl: '#as-frame-{idx}', rippleEl: '#as-rip-{idx}', rippleSize: 120, hideAt: {f1} }});",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 2, 5, 0.25, 0.055);",
        ]

    # ------------------------------------------------------------------
    # 3. APP DEMO VIDEO — Deterministic 0ms-seek real JPEG frame sequence
    # ------------------------------------------------------------------
    elif vtype == "app_demo_video":
        used_real = True
        frame_w = int(w * (0.91 if is_vertical else 0.74))
        hl_html = _render_headline_html(scene.on_screen_title, f"dm-hl-{idx}", hl_size - 6)
        pill_text = bullets[0] if bullets else f"{app_label} en acción"
        img_tags = "\n".join(
            f'<img class="demo-seq-img" id="dm-{idx}-{fi}" src="{src}" '
            f'style="display:{"block" if fi == 0 else "none"};" alt="" />'
            for fi, src in enumerate(demo_frames)
        )
        body_html = f"""
        <div class="scene-stage stage-center" id="wrap-{idx}">
          <div class="stage-head">{hl_html}</div>
          <div class="app-stage-3d" id="dm-card-wrap-{idx}">
            <div class="app-frame-tactile" id="dm-frame-{idx}" data-ui="captured" style="width:{frame_w}px;">
              <div class="demo-seq-box">{img_tags}</div>
            </div>
            <div class="floating-pill-tag pill-right" id="dm-pill-{idx}" data-ui="1">{_esc(pill_text)}</div>
            <div class="ground-shadow" style="width:{int(frame_w * 0.86)}px;"></div>
          </div>
        </div>
        """
        n_df = len(demo_frames)
        js_lines += [
            f"D.oversizeArrival(M, '#dm-hl-{idx}', {f0}, 1.4, {{ frames: 9 }});",
            f"D.squashLand(M, '#dm-frame-{idx}', {f0 + 3}, {{ dropY: -48, enterFrames: 7, squashX: 1.04, squashY: 0.95 }});",
            f"D.anticipateLaunch(M, '#dm-pill-{idx}', {f0 + 12}, 90, 0, {{ mode: 'enter', launchFrames: 10 }});",
            f"M.kf('#dm-card-wrap-{idx}', 'scale', [[{f0}, 0.97, 'cruise'], [{f1}, 1.05, 'cruise']]);",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 2, 4, 0.2, 0.055);",
            f"""(function() {{
              var imgs = Array.prototype.slice.call(document.querySelectorAll('#dm-frame-{idx} .demo-seq-img'));
              var n = {n_df}, startF = {f0}, endF = {f1}, lastIdx = -1;
              if (!n) return;
              window.__customRenderers.push(function(t, fr) {{
                var fi = Math.max(0, Math.min(n - 1, Math.floor(((fr - startF) / Math.max(1, endF - startF)) * (n * 1.4)) % n));
                if (fi !== lastIdx) {{
                  if (lastIdx >= 0 && imgs[lastIdx]) imgs[lastIdx].style.display = 'none';
                  if (imgs[fi]) imgs[fi].style.display = 'block';
                  lastIdx = fi;
                }}
              }});
            }})();""",
        ]

    # ------------------------------------------------------------------
    # 4. COMPARISON SPLIT — Reference frame 09 style: tactile cards + bold X
    # ------------------------------------------------------------------
    elif vtype == "comparison_split":
        hl_html = _render_headline_html(scene.on_screen_title, f"cp-hl-{idx}", hl_size - 4)
        left_txt = bullets[0] if len(bullets) >= 1 else "Lento y pesado"
        right_txt = bullets[1] if len(bullets) >= 2 else (bullets[0] if bullets else f"{app_label} liviano")
        cw = 390 if is_vertical else 420
        body_html = f"""
        <div class="scene-stage stage-center" id="wrap-{idx}">
          <div class="stage-head">{hl_html}</div>
          <div class="compare-row">
            <div class="ped-col" id="cp-old-{idx}">
              <div class="cmp-card cmp-bad" data-ui="1" style="width:{cw}px;">
                <div class="cmp-label">{_esc(left_txt)}</div>
                <svg class="cross-svg" viewBox="0 0 120 120" width="110" height="110" aria-hidden="true">
                  <path id="cp-x1-{idx}" d="M22 22 L98 98" stroke="#111111" stroke-width="24" stroke-linecap="round"/>
                  <path id="cp-x2-{idx}" d="M98 22 L22 98" stroke="#111111" stroke-width="24" stroke-linecap="round"/>
                  <path id="cp-x3-{idx}" d="M22 22 L98 98" stroke="{theme.accent}" stroke-width="14" stroke-linecap="round"/>
                  <path id="cp-x4-{idx}" d="M98 22 L22 98" stroke="{theme.accent}" stroke-width="14" stroke-linecap="round"/>
                </svg>
              </div>
              {_pedestal_html(f"cp-ped-a-{idx}", cw - 40, 52, accent_band=False)}
            </div>
            <div class="ped-col" id="cp-new-{idx}">
              <div class="cmp-card cmp-good" data-ui="1" style="width:{cw}px;">
                <div class="cmp-label cmp-label-good">{_esc(right_txt)}</div>
                <div class="check-badge">{_svg_icon("check", theme.accent)}</div>
              </div>
              {_pedestal_html(f"cp-ped-b-{idx}", cw - 40, 52, accent_band=True)}
            </div>
          </div>
        </div>
        """
        strike_f = f0 + max(16, int(dur_f * 0.32))
        js_lines += [
            f"D.oversizeArrival(M, '#cp-hl-{idx}', {f0}, 1.45, {{ frames: 9 }});",
            f"D.squashLand(M, '#cp-old-{idx}', {f0 + 4}, {{ dropY: -65, enterFrames: 7 }});",
            f"D.squashLand(M, '#cp-new-{idx}', {f0 + 11}, {{ dropY: -80, enterFrames: 8 }});",
            f"D.drawStroke(M, '#cp-x1-{idx}', {strike_f}, 6);",
            f"D.drawStroke(M, '#cp-x2-{idx}', {strike_f + 3}, 6);",
            f"D.drawStroke(M, '#cp-x3-{idx}', {strike_f + 1}, 6);",
            f"D.drawStroke(M, '#cp-x4-{idx}', {strike_f + 4}, 6);",
            f"D.squashPress(M, '#cp-new-{idx} .cmp-good', {strike_f + 12}, {{ scaleX: 1.07, scaleY: 0.90, yDip: 6 }});",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 3, 5, 0.35, 0.06);",
        ]

    # ------------------------------------------------------------------
    # 5. METRIC HIGHLIGHT — Tactile progress bar + easing curve SVG
    # ------------------------------------------------------------------
    elif vtype == "metric_highlight":
        num, pfx, sfx, is_int = _extract_numeric_metric(scene.metric_value or "100%")
        hl_html = _render_headline_html(scene.on_screen_title, f"mt-hl-{idx}", hl_size - 4)
        metric_lbl = scene.metric_label or (bullets[0] if bullets else app_label)
        card_w = int(w * (0.86 if is_vertical else 0.62))
        body_html = f"""
        <div class="scene-stage stage-center" id="wrap-{idx}">
          <div class="stage-head">{hl_html}</div>
          <div class="metric-card-tactile" id="mt-card-{idx}" data-ui="1" style="width:{card_w}px;">
            <div class="metric-top-row">
              <div class="metric-big" id="mt-num-{idx}">{_esc(scene.metric_value or "0")}</div>
              <div class="metric-lbl">{_esc(metric_lbl)}</div>
            </div>
            <div class="tactile-track">
              <div class="tactile-fill" id="mt-bar-{idx}"></div>
            </div>
            <svg class="ease-svg" viewBox="0 0 600 170" width="100%" height="150" aria-hidden="true">
              <line x1="20" y1="145" x2="580" y2="25" stroke="var(--ink-muted)" stroke-width="5" stroke-dasharray="14 12" opacity="0.45"/>
              <path id="mt-curve-{idx}" d="M20 145 C 160 145, 220 25, 580 25" fill="none" stroke="{theme.accent}" stroke-width="11" stroke-linecap="round"/>
              <circle id="mt-dot-{idx}" cx="580" cy="25" r="14" fill="var(--ink)" stroke="#FFFFFF" stroke-width="4"/>
            </svg>
          </div>
          {_pedestal_html(f"mt-ped-{idx}", int(card_w * 0.72), 54, accent_band=True)}
        </div>
        """
        if num > 0:
            fmt_js = (
                f"v => {json.dumps(pfx)} + (v) + {json.dumps(sfx)}"
                if is_int
                else f"v => {json.dumps(pfx)} + v.toFixed(1) + {json.dumps(sfx)}"
            )
            js_lines.append(
                f"M.count('#mt-num-{idx}', {{ from: 0, to: {int(num) if is_int else num}, at: {f0 + 6}, frames: {min(34, max(16, dur_f - 18))}, round: {'true' if is_int else 'false'}, format: {fmt_js} }});"
            )
        js_lines += [
            f"D.oversizeArrival(M, '#mt-hl-{idx}', {f0}, 1.48, {{ frames: 9 }});",
            f"D.squashLand(M, '#mt-card-{idx}', {f0 + 3}, {{ dropY: -65, enterFrames: 8 }});",
            f"M.kf('#mt-bar-{idx}', 'scaleX', [[{f0 + 6}, 0.04, 'cruise'], [{f0 + 34}, 0.88, 'softLand']]);",
            f"D.drawStroke(M, '#mt-curve-{idx}', {f0 + 8}, 24, {{ ease: 'softLand' }});",
            f"D.oversizeArrival(M, '#mt-dot-{idx}', {f0 + 28}, 2.1, {{ frames: 8 }});",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 3, 5, 0.3, 0.06);",
        ]

    # ------------------------------------------------------------------
    # 6. STEP CASCADE — Numbered 3D cards stacking on tactile rails
    # ------------------------------------------------------------------
    elif vtype == "step_cascade":
        hl_html = _render_headline_html(scene.on_screen_title, f"sc-hl-{idx}", hl_size - 6)
        items = bullets if bullets else ["Analiza", "Aplica con respaldo", "Revierte en un clic"]
        card_w = int(w * (0.86 if is_vertical else 0.62))
        rows_html = []
        for si, txt in enumerate(items[:4]):
            is_hi = si == len(items[:4]) - 1
            badge_cls = "step-num step-num-hi" if is_hi else "step-num"
            rows_html.append(
                f'<div class="step-card" id="sc-item-{idx}-{si}" data-ui="1" style="width:{card_w}px;">'
                f'  <span class="{badge_cls}">{si + 1}</span>'
                f'  <span class="step-txt">{_esc(txt)}</span>'
                f'</div>'
            )
        body_html = f"""
        <div class="scene-stage stage-center" id="wrap-{idx}">
          <div class="stage-head">{hl_html}</div>
          <div class="step-stack">{''.join(rows_html)}</div>
        </div>
        """
        n_items = len(items[:4])
        stagger = max(6, min(14, int((dur_f - 18) / max(1, n_items))))
        js_lines += [
            f"D.oversizeArrival(M, '#sc-hl-{idx}', {f0}, 1.44, {{ frames: 9 }});",
            f"D.overlapGroup(M, '#sc-item-{idx}-0, #sc-item-{idx}-1, #sc-item-{idx}-2, #sc-item-{idx}-3', {f0 + 6}, {stagger}, {{ fromY: 56, fromScale: 0.92, tiltDeg: 1.8 }});",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 2, 5, 0.25, 0.055);",
        ]

    # ------------------------------------------------------------------
    # 7. TERMINAL DEMO — Reference frame 03 style: tilted 3D dark code card
    # ------------------------------------------------------------------
    elif vtype == "terminal_demo":
        hl_html = _render_headline_html(scene.on_screen_title, f"tm-hl-{idx}", hl_size - 6)
        code_lines = [ln for ln in scene.terminal_lines if ln.strip()][:6]
        if not code_lines:
            code_lines = [f"$ {scene.app_key} --status", "ok: modo reversible activo", "snapshot: backup.json"]
        code_text = "\n".join(code_lines)
        tw = int(w * (0.82 if is_vertical else 0.56))
        p_left = bullets[0] if len(bullets) >= 1 else app_label
        p_right = bullets[1] if len(bullets) >= 2 else "Rust · MIT"
        body_html = f"""
        <div class="scene-stage stage-center" id="wrap-{idx}">
          <div class="stage-head">{hl_html}</div>
          <div class="term-stage-3d">
            <div class="term-card-3d" id="tm-card-{idx}" data-ui="1" style="width:{tw}px;">
              <div class="term-dots" aria-hidden="true"><span></span><span></span><span></span></div>
              <pre class="term-code" id="tm-code-{idx}">{_esc(code_text)}</pre>
              <div class="term-pill-btn">RUN</div>
            </div>
            <div class="float-badge badge-left" id="tm-pl-{idx}" data-ui="1">{_esc(p_left)}</div>
            <div class="float-badge badge-right" id="tm-pr-{idx}" data-ui="1">{_esc(p_right)}</div>
          </div>
          <div class="ground-shadow" style="width:{int(tw * 0.78)}px;"></div>
        </div>
        """
        js_lines += [
            f"D.oversizeArrival(M, '#tm-hl-{idx}', {f0}, 1.44, {{ frames: 9 }});",
            f"D.squashLand(M, '#tm-card-{idx}', {f0 + 4}, {{ dropY: -60, enterFrames: 8, squashX: 1.06, squashY: 0.93 }});",
            f"M.type('#tm-code-{idx}', {{ at: {f0 + 10}, cps: 38, style: 'compose', seed: {idx + 7} }});",
            f"D.anticipateLaunch(M, '#tm-pl-{idx}', {f0 + 14}, -110, 0, {{ mode: 'enter', launchFrames: 10 }});",
            f"D.anticipateLaunch(M, '#tm-pr-{idx}', {f0 + 20}, 110, 0, {{ mode: 'enter', launchFrames: 10 }});",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 3, 6, 0.45, 0.058);",
        ]

    # ------------------------------------------------------------------
    # 8. FEATURE GRID — Tactile 2x2 rounded cards with crisp SVG icons
    # ------------------------------------------------------------------
    elif vtype == "feature_grid":
        hl_html = _render_headline_html(scene.on_screen_title, f"fg-hl-{idx}", hl_size - 6)
        feats = bullets if bullets else ["Ligero", "Reversible", "Gratis", "Open source"]
        while len(feats) < 4:
            feats.append(app_label)
        icon_keys = ["shield", "bolt", "layers", "sliders"] if scene.app_key == "safetune" else (
            ["video", "bolt", "sliders", "layers"] if scene.app_key == "streamlite" else
            ["scissors", "bolt", "check", "layers"]
        )
        grid_w = int(w * (0.86 if is_vertical else 0.66))
        tiles = []
        for fi, ftxt in enumerate(feats[:4]):
            is_hi = fi == 0
            tcls = "feat-tile feat-tile-hi" if is_hi else "feat-tile"
            tiles.append(
                f'<div class="{tcls}" id="fg-t-{idx}-{fi}" data-ui="1">'
                f'  <div class="feat-ico">{_svg_icon(icon_keys[fi % 4], theme.accent if not is_hi else "#111111")}</div>'
                f'  <div class="feat-txt">{_esc(ftxt)}</div>'
                f'</div>'
            )
        body_html = f"""
        <div class="scene-stage stage-center" id="wrap-{idx}">
          <div class="stage-head">{hl_html}</div>
          <div class="feat-grid-2x2" style="width:{grid_w}px;">{''.join(tiles)}</div>
        </div>
        """
        js_lines += [
            f"D.oversizeArrival(M, '#fg-hl-{idx}', {f0}, 1.44, {{ frames: 9 }});",
            f"D.overlapGroup(M, '#fg-t-{idx}-0, #fg-t-{idx}-1, #fg-t-{idx}-2, #fg-t-{idx}-3', {f0 + 6}, 5, {{ fromY: 50, fromScale: 0.9, tiltDeg: 2.2 }});",
            f"D.squashPress(M, '#fg-t-{idx}-0', {f0 + 28}, {{ scaleX: 1.06, scaleY: 0.91, yDip: 5 }});",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 3, 5, 0.3, 0.06);",
        ]

    # ------------------------------------------------------------------
    # 9. WAVEFORM CALLOUT — Live audio-RMS-reactive tactile bars
    # ------------------------------------------------------------------
    elif vtype == "waveform_callout":
        hl_html = _render_headline_html(scene.on_screen_title, f"wf-hl-{idx}", hl_size - 4)
        n_bars = 18
        bars_html = "".join(f'<div class="wf-bar" id="wf-b-{idx}-{bi}"></div>' for bi in range(n_bars))
        tag_txt = scene.callout_tag or (bullets[0] if bullets else app_label)
        card_w = int(w * (0.86 if is_vertical else 0.62))
        body_html = f"""
        <div class="scene-stage stage-center" id="wrap-{idx}">
          <div class="stage-head">{hl_html}</div>
          <div class="wf-card-tactile" id="wf-card-{idx}" data-ui="1" style="width:{card_w}px;">
            <div class="wf-bars">{bars_html}</div>
            <div class="wf-caption">{_esc(tag_txt)}</div>
          </div>
          {_pedestal_html(f"wf-ped-{idx}", int(card_w * 0.68), 52, accent_band=True)}
        </div>
        """
        env_slice = [round(rms_env[min(len(rms_env) - 1, max(0, f))] if rms_env else 0.4, 3) for f in range(f0, f1)]
        js_lines += [
            f"D.oversizeArrival(M, '#wf-hl-{idx}', {f0}, 1.46, {{ frames: 9 }});",
            f"D.squashLand(M, '#wf-card-{idx}', {f0 + 3}, {{ dropY: -65, enterFrames: 8 }});",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 2, 5, 0.28, 0.06);",
            f"""(function() {{
              var env = {json.dumps(env_slice)};
              var bars = Array.prototype.slice.call(document.querySelectorAll('#wf-card-{idx} .wf-bar'));
              var startF = {f0};
              window.__customRenderers.push(function(t, fr) {{
                var rel = fr - startF;
                var amp = (rel >= 0 && rel < env.length) ? env[rel] : 0.2;
                for (var i = 0; i < bars.length; i++) {{
                  var wave = 0.45 + 0.55 * Math.abs(Math.sin(rel * 0.22 + i * 0.55));
                  var sc = Math.max(0.18, Math.min(1.0, 0.22 + amp * wave * 0.95));
                  bars[i].style.transform = 'scaleY(' + sc.toFixed(3) + ')';
                }}
              }});
            }})();""",
        ]

    # ------------------------------------------------------------------
    # 10. FRAME CROP DEMO — Real screenshot with animated 9:16 crop box
    # ------------------------------------------------------------------
    elif vtype == "frame_crop_demo":
        shot_rel = next_shot()
        used_real = shot_rel is not None
        frame_w = int(w * (0.88 if is_vertical else 0.70))
        hl_html = _render_headline_html(scene.on_screen_title, f"cr-hl-{idx}", hl_size - 6)
        body_html = f"""
        <div class="scene-stage stage-center" id="wrap-{idx}">
          <div class="stage-head">{hl_html}</div>
          <div class="app-stage-3d" id="cr-wrap-{idx}">
            <div class="app-frame-tactile" id="cr-frame-{idx}" data-ui="captured" style="width:{frame_w}px;">
              <img class="app-img" src="{shot_rel}" alt="{_esc(app_label)} crop demo" />
              <div class="crop-overlay" id="cr-box-{idx}" aria-hidden="true"></div>
            </div>
            <div class="ground-shadow" style="width:{int(frame_w * 0.84)}px;"></div>
          </div>
          {_svg_cursor(f"cr-cur-{idx}", theme.accent)}
        </div>
        """
        click_f = f0 + max(20, int(dur_f * 0.45))
        js_lines += [
            f"D.oversizeArrival(M, '#cr-hl-{idx}', {f0}, 1.42, {{ frames: 9 }});",
            f"D.squashLand(M, '#cr-frame-{idx}', {f0 + 4}, {{ dropY: -50, enterFrames: 8, squashX: 1.04, squashY: 0.94 }});",
            f"M.kf('#cr-box-{idx}', 'scaleX', [[{f0}, 1.0, 'cruise'], [{click_f + 12}, 0.44, 'snapSettle']]);",
            f"D.arcCursor(M, '#cr-cur-{idx}', {{ x: {int(w * 0.84)}, y: {int(h * 0.62)} }}, {{ x: {int(w * 0.50)}, y: {int(h * 0.50)} }}, {f0 + 12}, 15, {click_f}, {{ targetEl: '#cr-box-{idx}', hideAt: {f1} }});",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 2, 5, 0.25, 0.055);",
        ]

    # ------------------------------------------------------------------
    # 11. CTA CARD — Reference frames 15-16: tactile pill + cursor click
    #     Keeps motion alive close to the end -> Gate G3 end-hold <= 1.2s!
    # ------------------------------------------------------------------
    else:
        cta_btn = scene.on_screen_title.strip() or f"Prueba {app_label}"
        sub_pill = bullets[0] if bullets else f"{app_label} · Gratis y Open Source"
        click_f = max(f0 + 16, f1 - 24)
        body_html = f"""
        <div class="scene-stage stage-center" id="wrap-{idx}">
          <div class="cta-emblem" id="cta-logo-{idx}" data-ui="1">
            <div class="cta-ring"></div>
            <span class="cta-glyph">{_esc(app_label[0].upper())}</span>
          </div>
          <div class="cta-brand" id="cta-brand-{idx}">{_esc(app_label.upper())}</div>
          <div class="cta-btn-pill" id="cta-btn-{idx}" data-ui="1">
            {_svg_icon("bookmark", theme.accent)}
            <span>{_esc(cta_btn)}</span>
          </div>
          <div class="cta-accent-pill" id="cta-sub-{idx}" data-ui="1">{_esc(sub_pill)}</div>
          <div class="click-ripple" id="cta-rip-{idx}" aria-hidden="true"></div>
          {_svg_cursor(f"cta-cur-{idx}", theme.accent)}
        </div>
        """
        btn_x = int(w * 0.53)
        btn_y = int(h * (0.55 if is_vertical else 0.62))
        js_lines += [
            f"D.oversizeArrival(M, '#cta-logo-{idx}', {f0}, 1.85, {{ frames: 10, fromRotation: -12 }});",
            f"D.oversizeArrival(M, '#cta-brand-{idx}', {f0 + 4}, 1.38, {{ frames: 9 }});",
            f"D.squashLand(M, '#cta-btn-{idx}', {f0 + 8}, {{ dropY: -45, enterFrames: 8 }});",
            f"D.anticipateLaunch(M, '#cta-sub-{idx}', {f0 + 14}, 0, 50, {{ mode: 'enter', launchFrames: 10 }});",
            f"D.arcCursor(M, '#cta-cur-{idx}', {{ x: {int(w * 0.85)}, y: {int(h * 0.72)} }}, {{ x: {btn_x}, y: {btn_y} }}, {max(f0 + 10, click_f - 18)}, 16, {click_f}, {{ targetEl: '#cta-btn-{idx}', rippleEl: '#cta-rip-{idx}', rippleSize: 140, hideAt: {f1} }});",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 3, 6, 0.4, 0.08);",
        ]

    # Scene visibility cut (no generic full-screen fade between scenes!)
    scene_html = f"""
    <section class="clip scene" id="scene-{idx}" data-start="{start_s:.3f}" data-duration="{(end_s - start_s):.3f}">
      {chips}
      {body_html}
    </section>
    """
    scene_js = (
        f"M.show('#scene-{idx}', {f0}, {f1 if not is_last else 'Infinity'});\n"
        + "\n".join(js_lines)
    )
    return scene_html, scene_js, used_real


def build_hyperframes_project(
    storyboard: Storyboard,
    voice_clips: list[VoiceClip],
    cfg: EngineConfig,
    truth_base: dict[str, AppTruth] | None,
    project_dir: Path,
    total_duration_s: float,
    narration_wav: Path | None = None,
) -> HyperFramesProject:
    """Build a self-contained HyperFrames + MotionMaxxing + Disney 12 HTML composition."""
    hf_root = Path(project_dir) / "hyperframes"
    hf_assets = hf_root / "assets"
    hf_root.mkdir(parents=True, exist_ok=True)
    hf_assets.mkdir(parents=True, exist_ok=True)

    _copy_runtime(cfg, hf_root)

    fmt: VideoFormat = storyboard.format
    w, h = fmt.width, fmt.height
    fps = cfg.fps
    theme = get_theme(storyboard.visual_theme)
    shots, demo_frames = _prepare_app_media(storyboard.app_key, truth_base, cfg, hf_assets)
    rms_env = _compute_rms_envelope(narration_wav, fps, total_duration_s)
    sub_chunks = _build_subtitle_chunks(storyboard, voice_clips, total_duration_s, max_words_per_chunk=4)
    windows = _scene_windows(storyboard, voice_clips, total_duration_s)

    shot_cursor = [0]
    sections_html: list[str] = []
    scripts_js: list[str] = []
    used_real_count = 0

    for idx, (sc, s_start, s_end) in enumerate(windows):
        is_last = idx == len(windows) - 1
        sec_html, sec_js, used_real = _build_scene_markup_and_js(
            scene=sc,
            idx=idx,
            start_s=s_start,
            end_s=s_end,
            fps=fps,
            w=w,
            h=h,
            theme=theme,
            shots=shots,
            demo_frames=demo_frames,
            rms_env=rms_env,
            shot_cursor=shot_cursor,
            is_last=is_last,
        )
        if used_real:
            used_real_count += 1
        sections_html.append(sec_html)
        scripts_js.append(sec_js)

    # Subtitle safe position: strictly above y=0.86 to satisfy MotionMaxxing Gate G5 (C1)
    sub_top_pct = 74 if h > w else 77
    sub_font_px = 50 if h > w else 40
    total_dur_r = round(float(total_duration_s), 3)

    index_html = f"""<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width={w}, height={h}, initial-scale=1.0" />
  <title>{_esc(storyboard.title)}</title>
  <link rel="stylesheet" href="./runtime/fonts.css" />
  <style>
    :root {{
      {_theme_css_vars(theme)}
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    html, body {{
      width: {w}px;
      height: {h}px;
      overflow: hidden;
      background: linear-gradient(180deg, var(--bg-top) 0%, var(--bg-bottom) 100%);
      color: var(--ink);
      font-family: "Inter", "Segoe UI", system-ui, sans-serif;
      -webkit-font-smoothing: antialiased;
    }}
    #main {{
      position: relative;
      width: {w}px;
      height: {h}px;
      overflow: hidden;
    }}
    .paper-grid {{
      position: absolute;
      inset: -64px;
      background-image:
        linear-gradient(to right, var(--grid-line) 1.5px, transparent 1.5px),
        linear-gradient(to bottom, var(--grid-line) 1.5px, transparent 1.5px);
      background-size: 54px 54px;
      pointer-events: none;
    }}
    .bg-glow {{
      position: absolute;
      width: {int(w * 0.9)}px;
      height: {int(w * 0.9)}px;
      border-radius: 50%;
      left: 50%;
      top: 38%;
      transform: translate(-50%, -50%);
      background: radial-gradient(circle, rgba(var(--accent-rgb), 0.14) 0%, rgba(var(--accent-rgb), 0) 68%);
      pointer-events: none;
    }}
    .scene {{
      position: absolute;
      inset: 0;
      width: 100%;
      height: 100%;
      overflow: hidden;
    }}
    .scene-stage {{
      position: absolute;
      inset: 0;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      padding: 60px 48px {int(h * 0.25)}px 48px;
      gap: 42px;
      perspective: 1200px;
    }}
    .stage-head {{
      display: flex;
      justify-content: center;
      align-items: center;
      text-align: center;
      max-width: 92%;
    }}
    .hk-top {{
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 28px;
      text-align: center;
      max-width: 94%;
    }}
    .display-headline {{
      font-weight: 900;
      line-height: 0.96;
      letter-spacing: -0.035em;
      text-align: center;
      word-break: break-word;
    }}
    .hl-ink {{ color: var(--ink); }}
    .hl-accent {{ color: var(--accent); }}
    .hero-pill {{
      background: var(--ink);
      color: #FFFFFF;
      font-size: 28px;
      font-weight: 800;
      padding: 14px 30px;
      border-radius: 999px;
      border: 3px solid var(--border-ink);
      box-shadow: 0 10px 24px var(--shadow);
    }}
    /* Floating editorial chips */
    .deco-chip {{
      position: absolute;
      border-radius: 9px;
      pointer-events: none;
    }}
    .deco-accent {{
      background: var(--accent);
      border: 2.5px solid var(--border-ink);
    }}
    .deco-white {{
      background: var(--chip-white);
      border: 2.5px solid var(--border-ink);
    }}
    .deco-dark {{
      background: var(--chip-dark);
      border: 2.5px solid var(--border-ink);
    }}
    /* 3D Tactile pedestals (reference video signature!) */
    .ped-row {{
      display: flex;
      align-items: flex-end;
      justify-content: center;
      gap: 34px;
      margin-top: 26px;
    }}
    .ped-col {{
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 0px;
    }}
    .tactile-cube {{
      width: {206 if h > w else 196}px;
      height: {206 if h > w else 196}px;
      border-radius: 30px;
      border: 4px solid var(--border-ink);
      display: flex;
      align-items: center;
      justify-content: center;
      margin-bottom: -14px;
      position: relative;
      z-index: 2;
      box-shadow: 0 18px 34px var(--shadow);
    }}
    .cube-white {{ background: var(--surface); color: var(--accent); }}
    .cube-accent {{ background: var(--accent); color: #FFFFFF; }}
    .cube-num {{
      font-size: 92px;
      font-weight: 900;
      line-height: 1;
    }}
    .pedestal {{
      position: relative;
      z-index: 1;
    }}
    .ped-shadow {{
      position: absolute;
      left: 6%;
      right: 6%;
      bottom: -12px;
      height: 30px;
      border-radius: 50%;
      background: var(--shadow);
      filter: blur(8px);
    }}
    .ped-base {{
      position: absolute;
      left: 0; right: 0; bottom: 0;
      height: 46px;
      border-radius: 50%;
      background: var(--ped-side);
      border: 4px solid var(--border-ink);
    }}
    .ped-band {{
      position: absolute;
      left: 2px; right: 2px; bottom: 13px;
      height: 30px;
      border-radius: 50%;
      border: 3px solid var(--border-ink);
    }}
    .ped-top {{
      position: absolute;
      left: 0; right: 0; top: 0;
      height: 38px;
      border-radius: 50%;
      background: var(--ped-top);
      border: 4px solid var(--border-ink);
    }}
    /* Authentic app frames */
    .app-stage-3d {{
      display: flex;
      flex-direction: column;
      align-items: center;
      position: relative;
    }}
    .app-frame-tactile {{
      position: relative;
      border-radius: 26px;
      border: 4.5px solid var(--border-ink);
      background: var(--surface);
      padding: 12px;
      box-shadow: 0 28px 60px var(--shadow);
      overflow: hidden;
    }}
    .app-img, .demo-seq-img {{
      display: block;
      width: 100%;
      height: auto;
      border-radius: 16px;
    }}
    .demo-seq-box {{
      width: 100%;
      border-radius: 16px;
      overflow: hidden;
      background: #0F1117;
    }}
    .floating-pill-tag {{
      position: absolute;
      left: 28px;
      bottom: 4px;
      z-index: 10;
      background: var(--accent);
      color: #FFFFFF;
      font-size: 32px;
      font-weight: 800;
      padding: 14px 30px;
      border-radius: 18px;
      border: 3.5px solid var(--border-ink);
      box-shadow: 0 12px 28px var(--shadow);
    }}
    .pill-right {{
      left: auto;
      right: 28px;
    }}
    .ground-shadow {{
      height: 32px;
      border-radius: 50%;
      background: var(--shadow);
      filter: blur(12px);
      margin-top: 26px;
    }}
    /* Comparison split */
    .compare-row {{
      display: flex;
      align-items: flex-end;
      justify-content: center;
      gap: 44px;
      margin-top: 18px;
    }}
    .cmp-card {{
      position: relative;
      min-height: 330px;
      border-radius: 30px;
      border: 4.5px solid var(--border-ink);
      background: var(--surface);
      padding: 34px 26px 28px 26px;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: space-between;
      gap: 20px;
      text-align: center;
      margin-bottom: -10px;
      z-index: 2;
      box-shadow: 0 20px 38px var(--shadow);
    }}
    .cmp-good {{
      background: var(--surface);
      border-color: var(--accent);
      box-shadow: 0 20px 44px rgba(var(--accent-rgb), 0.25);
    }}
    .cmp-label {{
      font-size: 36px;
      font-weight: 800;
      line-height: 1.15;
      color: var(--ink);
    }}
    .cmp-label-good {{
      color: var(--accent);
    }}
    .cross-svg {{
      position: relative;
      width: 96px;
      height: 96px;
      pointer-events: none;
    }}
    .check-badge {{
      width: 82px;
      height: 82px;
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    /* Metric tactile card */
    .metric-card-tactile {{
      background: var(--surface);
      border: 4.5px solid var(--border-ink);
      border-radius: 32px;
      padding: 40px 44px;
      display: flex;
      flex-direction: column;
      gap: 28px;
      box-shadow: 0 26px 52px var(--shadow);
      margin-bottom: -16px;
      z-index: 2;
    }}
    .metric-top-row {{
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      gap: 24px;
    }}
    .metric-big {{
      font-size: 92px;
      font-weight: 900;
      color: var(--accent);
      line-height: 1;
      font-variant-numeric: tabular-nums;
    }}
    .metric-lbl {{
      font-size: 36px;
      font-weight: 800;
      color: var(--ink);
      text-align: right;
    }}
    .tactile-track {{
      width: 100%;
      height: 36px;
      border-radius: 999px;
      background: var(--surface-alt);
      border: 3px solid var(--border-ink);
      overflow: hidden;
      padding: 4px;
    }}
    .tactile-fill {{
      width: 100%;
      height: 100%;
      border-radius: 999px;
      background: var(--accent);
      transform-origin: left center;
    }}
    .ease-svg {{ display: block; width: 100%; }}
    /* Step cascade */
    .step-stack {{
      display: flex;
      flex-direction: column;
      gap: 26px;
      align-items: center;
    }}
    .step-card {{
      display: flex;
      align-items: center;
      gap: 28px;
      background: var(--surface);
      border: 4px solid var(--border-ink);
      border-radius: 26px;
      padding: 26px 34px;
      box-shadow: 0 16px 34px var(--shadow);
    }}
    .step-num {{
      flex-shrink: 0;
      width: 72px;
      height: 72px;
      border-radius: 20px;
      background: var(--surface-alt);
      border: 3.5px solid var(--border-ink);
      color: var(--ink);
      font-size: 40px;
      font-weight: 900;
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    .step-num-hi {{
      background: var(--accent);
      color: #FFFFFF;
    }}
    .step-txt {{
      font-size: 38px;
      font-weight: 800;
      color: var(--ink);
      line-height: 1.15;
    }}
    /* 3D Terminal code card (reference frame 03!) */
    .term-stage-3d {{
      position: relative;
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    .term-card-3d {{
      position: relative;
      background: var(--code-bg);
      color: var(--code-ink);
      border: 4.5px solid var(--border-ink);
      border-radius: 30px;
      padding: 36px 40px 44px 40px;
      transform: perspective(1100px) rotateY(-8deg) rotateX(4deg);
      box-shadow: 0 32px 60px var(--shadow);
      display: flex;
      flex-direction: column;
      gap: 24px;
      min-height: 360px;
    }}
    .term-dots {{
      display: flex;
      gap: 12px;
    }}
    .term-dots span {{
      width: 16px; height: 16px; border-radius: 50%;
      background: var(--accent);
    }}
    .term-dots span:nth-child(2) {{ background: #FACC15; }}
    .term-dots span:nth-child(3) {{ background: #22C55E; }}
    .term-code {{
      font-family: "Consolas", "Cascadia Code", monospace;
      font-size: 30px;
      font-weight: 700;
      line-height: 1.48;
      color: #F8FAFC;
      white-space: pre-wrap;
      word-break: break-word;
    }}
    .term-pill-btn {{
      align-self: center;
      background: var(--accent);
      color: #FFFFFF;
      font-size: 26px;
      font-weight: 900;
      padding: 12px 42px;
      border-radius: 999px;
      margin-top: auto;
    }}
    .float-badge {{
      position: absolute;
      padding: 16px 32px;
      border-radius: 18px;
      border: 3.5px solid var(--border-ink);
      font-size: 32px;
      font-weight: 900;
      box-shadow: 0 14px 30px var(--shadow);
      white-space: nowrap;
    }}
    .badge-left {{
      left: 20px;
      top: -32px;
      background: var(--accent);
      color: #FFFFFF;
      transform: rotate(-2.5deg);
      z-index: 12;
    }}
    .badge-right {{
      right: 20px;
      bottom: -30px;
      background: var(--surface);
      color: var(--ink);
      transform: rotate(2.5deg);
      z-index: 12;
    }}
    /* Feature 2x2 grid */
    .feat-grid-2x2 {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 28px;
    }}
    .feat-tile {{
      background: var(--surface);
      border: 4px solid var(--border-ink);
      border-radius: 28px;
      padding: 36px 28px;
      display: flex;
      flex-direction: column;
      align-items: center;
      text-align: center;
      gap: 20px;
      box-shadow: 0 18px 34px var(--shadow);
    }}
    .feat-tile-hi {{
      background: var(--accent);
      color: #FFFFFF;
    }}
    .feat-tile-hi .feat-txt {{ color: #FFFFFF; }}
    .feat-ico {{
      width: 78px;
      height: 78px;
      border-radius: 22px;
      background: var(--surface-alt);
      border: 3px solid var(--border-ink);
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    .feat-txt {{
      font-size: 34px;
      font-weight: 800;
      color: var(--ink);
      line-height: 1.15;
    }}
    /* Waveform card */
    .wf-card-tactile {{
      background: var(--surface);
      border: 4.5px solid var(--border-ink);
      border-radius: 32px;
      padding: 46px 40px;
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 32px;
      box-shadow: 0 24px 48px var(--shadow);
      margin-bottom: -14px;
      z-index: 2;
    }}
    .wf-bars {{
      width: 100%;
      height: 220px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
    }}
    .wf-bar {{
      flex: 1;
      height: 100%;
      border-radius: 999px;
      background: var(--accent);
      border: 2.5px solid var(--border-ink);
      transform-origin: center center;
    }}
    .wf-caption {{
      font-size: 38px;
      font-weight: 800;
      color: var(--ink);
      text-align: center;
    }}
    /* Crop overlay */
    .crop-overlay {{
      position: absolute;
      left: 50%;
      top: 12px;
      bottom: 12px;
      width: calc(100% - 24px);
      transform: translateX(-50%);
      border: 6px solid var(--accent);
      border-radius: 18px;
      box-shadow: 0 0 0 999px rgba(17,17,17,0.28);
      pointer-events: none;
    }}
    /* CTA (reference frames 15-16!) */
    .cta-emblem {{
      position: relative;
      width: 188px;
      height: 188px;
      border-radius: 50%;
      background: #141418;
      border: 6px solid var(--accent);
      display: flex;
      align-items: center;
      justify-content: center;
      box-shadow: 0 20px 44px var(--shadow);
    }}
    .cta-ring {{
      position: absolute;
      inset: -24px;
      border-radius: 50%;
      border: 3px dashed rgba(var(--accent-rgb), 0.55);
    }}
    .cta-glyph {{
      font-size: 98px;
      font-weight: 900;
      color: #FFFFFF;
      line-height: 1;
    }}
    .cta-brand {{
      font-size: 86px;
      font-weight: 900;
      letter-spacing: -0.03em;
      color: var(--ink);
      text-align: center;
    }}
    .cta-btn-pill {{
      display: flex;
      align-items: center;
      gap: 20px;
      background: var(--surface);
      color: var(--ink);
      border: 4.5px solid var(--border-ink);
      border-radius: 999px;
      padding: 26px 52px;
      font-size: 46px;
      font-weight: 900;
      box-shadow: 0 18px 36px var(--shadow);
    }}
    .cta-accent-pill {{
      background: var(--accent);
      color: #FFFFFF;
      border: 4px solid var(--border-ink);
      border-radius: 999px;
      padding: 20px 44px;
      font-size: 36px;
      font-weight: 800;
      box-shadow: 0 14px 30px var(--shadow);
    }}
    /* Cursor & click ripple */
    .cursor-svg {{
      position: absolute;
      left: 0;
      top: 0;
      z-index: 30;
      pointer-events: none;
      filter: drop-shadow(0 8px 14px rgba(0,0,0,0.28));
    }}
    .click-ripple {{
      position: absolute;
      border-radius: 50%;
      border: 6px solid var(--accent);
      pointer-events: none;
      z-index: 25;
    }}
    /* Native word-by-word inline subtitles (positioned safely above y=0.86) */
    #subtitle-layer {{
      position: absolute;
      left: 7%;
      right: 7%;
      top: {sub_top_pct}%;
      display: flex;
      align-items: center;
      justify-content: center;
      text-align: center;
      z-index: 40;
      pointer-events: none;
    }}
    #subtitle-box {{
      display: inline-block;
      padding: 12px 26px;
      border-radius: 18px;
      background: var(--sub-bg);
      font-size: {sub_font_px}px;
      font-weight: 900;
      line-height: 1.18;
      letter-spacing: -0.02em;
      color: var(--ink);
    }}
    .sw {{
      display: inline-block;
      margin: 0 0.14em;
      transform-origin: center bottom;
      transition: none;
    }}
    .sw-active {{
      color: var(--accent);
      transform: scale(1.08);
    }}
  </style>
</head>
<body>
  <div id="main" data-composition-id="main" data-start="0" data-duration="{total_dur_r}" data-width="{w}" data-height="{h}">
    <div class="paper-grid" id="bg-grid" aria-hidden="true"></div>
    <div class="bg-glow" id="bg-glow" aria-hidden="true"></div>
    {''.join(sections_html)}
    <div id="subtitle-layer" data-ui="1">
      <div id="subtitle-box"></div>
    </div>
  </div>
  <script src="./runtime/vendor/gsap.min.js"></script>
  <script src="./runtime/motion.js"></script>
  <script src="./runtime/disney_choreography.js"></script>
  <script>
    (function() {{
      var M = Motion.film({{
        fps: {fps},
        duration: {total_dur_r},
        width: {w},
        height: {h},
        clock: 'smooth'
      }});
      var D = window.Disney;
      window.__customRenderers = [];

      // Subtle living background parallax (zero dead frames!)
      M.drift('#bg-grid', {{ prop: 'y', from: 0, to: -64, start: 0, end: Math.ceil({total_dur_r} * {fps}) }});
      M.drift('#bg-glow', {{ prop: 'scale', from: 0.94, to: 1.12, start: 0, end: Math.ceil({total_dur_r} * {fps}) }});

      // Scenes
      {chr(10).join(scripts_js)}

      // Word-by-word synced subtitles (100% seek-safe pure renderer)
      var SUB_CHUNKS = {json.dumps(sub_chunks, ensure_ascii=False)};
      var subBox = document.getElementById('subtitle-box');
      var lastSubKey = '';
      function updateSubs(t) {{
        var active = null;
        for (var i = 0; i < SUB_CHUNKS.length; i++) {{
          var c = SUB_CHUNKS[i];
          if (t >= c.s && t <= c.e) {{ active = c; break; }}
        }}
        if (!active) {{
          if (lastSubKey !== 'NONE') {{
            subBox.innerHTML = '';
            subBox.style.visibility = 'hidden';
            lastSubKey = 'NONE';
          }}
          return;
        }}
        var activeIdx = -1;
        for (var j = 0; j < active.words.length; j++) {{
          var wt = active.words[j];
          if (t >= wt.s) activeIdx = j;
        }}
        var key = active.s + ':' + activeIdx;
        if (key === lastSubKey) return;
        lastSubKey = key;
        subBox.style.visibility = 'visible';
        var htmlParts = [];
        for (var k = 0; k < active.words.length; k++) {{
          var cls = (k === activeIdx) ? 'sw sw-active' : 'sw';
          var wtxt = String(active.words[k].w)
            .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
          htmlParts.push('<span class="' + cls + '">' + wtxt + '</span>');
        }}
        subBox.innerHTML = htmlParts.join(' ');
      }}

      var origSeek = window.__seek;
      window.__seek = function(t) {{
        var clamped = Math.max(0, Math.min({total_dur_r}, t));
        origSeek(clamped);
        var fr = Math.floor(clamped * {fps} + 1e-6);
        for (var i = 0; i < window.__customRenderers.length; i++) {{
          window.__customRenderers[i](clamped, fr);
        }}
        updateSubs(clamped);
      }};
      window.addEventListener('load', function() {{ window.__seek(0); }});
    }})();
  </script>
</body>
</html>
"""
    index_path = hf_root / "index.html"
    index_path.write_text(index_html, encoding="utf-8")

    logger.info(
        "HyperFrames project built: %s | %d scenes | %d real-media scenes | theme=%s | %.2fs",
        index_path,
        len(sections_html),
        used_real_count,
        theme.name,
        total_duration_s,
    )
    return HyperFramesProject(
        project_dir=hf_root,
        index_html=index_path,
        assets_dir=hf_assets,
        duration_s=total_dur_r,
        width=w,
        height=h,
        fps=fps,
        used_authentic_media_count=used_real_count,
        scene_count=len(sections_html),
        theme_name=theme.name,
    )
