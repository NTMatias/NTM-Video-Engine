from __future__ import annotations

import logging
import math
import re
import shutil
import subprocess
import wave
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from core.cache import sha256_json
from core.config import EngineConfig
from core.models import SceneSpec, Storyboard, VideoFormat, VisualAsset, VoiceClip
from core.truth_base import AppTruth
from engines.visuals.backgrounds import BackgroundRenderer
from engines.visuals.themes import VisualTheme, get_theme, hex_to_rgb as _theme_hex_to_rgb

logger = logging.getLogger("ntm_engine.visuals")

RENDERER_VERSION = "2.0.0"
CACHE_SCHEMA_VERSION = "v2"

FONT_CANDIDATES: dict[str, list[str]] = {
    "bold": [
        r"C:\Windows\Fonts\segoeuib.ttf",
        r"C:\Windows\Fonts\arialbd.ttf",
    ],
    "regular": [
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\segoeuib.ttf",
        r"C:\Windows\Fonts\arialbd.ttf",
    ],
    "mono": [
        r"C:\Windows\Fonts\consolab.ttf",
        r"C:\Windows\Fonts\segoeuib.ttf",
        r"C:\Windows\Fonts\arialbd.ttf",
    ],
}

# Fallback semantic hues (adjusted per theme in _build_palette)
_WARN_DARK = (245, 158, 11)
_WARN_LIGHT = (180, 83, 9)
_OK_DARK = (34, 197, 94)
_OK_LIGHT = (21, 128, 61)
_WHITE = (255, 255, 255)
_BLACK = (10, 12, 18)


# ---------------------------------------------------------------------------
# Color & animation helpers
# ---------------------------------------------------------------------------

def clamp01(x: float) -> float:
    return 0.0 if x <= 0.0 else (1.0 if x >= 1.0 else x)


def ease_out_cubic(x: float) -> float:
    t = clamp01(x)
    inv = 1.0 - t
    return 1.0 - inv * inv * inv


def ease_out_back(x: float, overshoot: float = 1.45) -> float:
    """Smooth elastic overshoot curve for kinetic entrances."""
    t = clamp01(x)
    c1 = overshoot
    c3 = c1 + 1.0
    u = t - 1.0
    return 1.0 + c3 * (u * u * u) + c1 * (u * u)


def ease_in_out_sine(x: float) -> float:
    t = clamp01(x)
    return 0.5 - 0.5 * math.cos(math.pi * t)


def float_bob(t_s: float, amplitude: float = 5.0, freq: float = 2.1, phase: float = 0.0) -> float:
    """Continuous gentle vertical floating motion."""
    return math.sin(t_s * freq + phase) * amplitude


def subtle_zoom(t_s: float, dur_s: float, amount: float = 0.055) -> float:
    """Gentle continuous Ken Burns zoom multiplier."""
    return 1.0 + amount * ease_in_out_sine(t_s / max(0.5, dur_s))


def hex_to_rgb(hex_color: str, fallback: tuple[int, int, int] = (16, 185, 129)) -> tuple[int, int, int]:
    if not hex_color:
        return fallback
    try:
        rgb = _theme_hex_to_rgb(hex_color)
        if isinstance(rgb, (tuple, list)) and len(rgb) == 3:
            return (int(rgb[0]), int(rgb[1]), int(rgb[2]))
    except Exception:
        pass
    cleaned = str(hex_color).strip().lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(c * 2 for c in cleaned)
    if len(cleaned) != 6:
        return fallback
    try:
        return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))
    except ValueError:
        return fallback


def _as_rgb(value: Any, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    if isinstance(value, (tuple, list)) and len(value) >= 3:
        return (
            max(0, min(255, int(value[0]))),
            max(0, min(255, int(value[1]))),
            max(0, min(255, int(value[2]))),
        )
    if isinstance(value, str):
        return hex_to_rgb(value, fallback)
    return fallback


def mix_rgb(c1: tuple[int, int, int], c2: tuple[int, int, int], alpha: float) -> tuple[int, int, int]:
    a = clamp01(alpha)
    return (
        int(c1[0] * (1.0 - a) + c2[0] * a),
        int(c1[1] * (1.0 - a) + c2[1] * a),
        int(c1[2] * (1.0 - a) + c2[2] * a),
    )


def _luminance(rgb: tuple[int, int, int]) -> float:
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


def ensure_readable_accent(accent: tuple[int, int, int], is_light: bool = False) -> tuple[int, int, int]:
    """Keep accents clearly readable on both dark studio and light arctic themes."""
    lum = _luminance(accent)
    if is_light:
        if lum > 155:
            return mix_rgb(accent, (15, 23, 42), 0.46)
        return accent
    if lum < 75:
        return mix_rgb(accent, (250, 250, 250), 0.55)
    return accent


def text_on_color(bg: tuple[int, int, int]) -> tuple[int, int, int]:
    return _BLACK if _luminance(bg) > 155 else _WHITE


@dataclass(frozen=True)
class _Palette:
    is_light: bool
    bg_top: tuple[int, int, int]
    bg_bottom: tuple[int, int, int]
    bg_mid: tuple[int, int, int]
    surface: tuple[int, int, int]
    surface_alt: tuple[int, int, int]
    border: tuple[int, int, int]
    text_primary: tuple[int, int, int]
    text_secondary: tuple[int, int, int]
    text_muted: tuple[int, int, int]
    accent: tuple[int, int, int]
    secondary: tuple[int, int, int]
    danger: tuple[int, int, int]
    warn: tuple[int, int, int]
    ok: tuple[int, int, int]
    track_bg: tuple[int, int, int]
    hairline: tuple[int, int, int]
    terminal_bg: tuple[int, int, int]
    terminal_bar: tuple[int, int, int]
    terminal_border: tuple[int, int, int]
    terminal_text: tuple[int, int, int]
    terminal_muted: tuple[int, int, int]
    terminal_prompt: tuple[int, int, int]
    terminal_ok: tuple[int, int, int]
    terminal_warn: tuple[int, int, int]


def _build_palette(theme: VisualTheme) -> _Palette:
    is_light = bool(getattr(theme, "is_light", False))
    bg_top = _as_rgb(getattr(theme, "bg_top", "#09090B"), (248, 250, 252) if is_light else (9, 9, 11))
    bg_bottom = _as_rgb(getattr(theme, "bg_bottom", "#0F172A"), (226, 232, 240) if is_light else (15, 23, 42))
    bg_mid = mix_rgb(bg_top, bg_bottom, 0.5)
    surface = _as_rgb(getattr(theme, "surface", "#111115"), (255, 255, 255) if is_light else (17, 17, 21))
    surface_alt = _as_rgb(getattr(theme, "surface_alt", "#18181D"), (241, 245, 249) if is_light else (24, 24, 29))
    border = _as_rgb(getattr(theme, "border", "#2E2E36"), (203, 213, 225) if is_light else (46, 46, 54))
    text_primary = _as_rgb(getattr(theme, "text_primary", "#FAFAFA"), (15, 23, 42) if is_light else (250, 250, 250))
    text_secondary = _as_rgb(getattr(theme, "text_secondary", "#A1A1AA"), (51, 65, 85) if is_light else (161, 161, 170))
    text_muted = _as_rgb(getattr(theme, "text_muted", "#71717A"), (100, 116, 139) if is_light else (113, 113, 122))
    raw_accent = _as_rgb(getattr(theme, "accent", "#10B981"), (16, 185, 129))
    raw_secondary = _as_rgb(getattr(theme, "secondary", "#22C55E"), (34, 197, 94))
    raw_danger = _as_rgb(getattr(theme, "danger", "#EF4444"), (220, 38, 38) if is_light else (239, 68, 68))

    accent = ensure_readable_accent(raw_accent, is_light=is_light)
    secondary = ensure_readable_accent(raw_secondary, is_light=is_light)
    danger = ensure_readable_accent(raw_danger, is_light=is_light)
    warn = _WARN_LIGHT if is_light else _WARN_DARK
    ok = _OK_LIGHT if is_light else _OK_DARK
    track_bg = mix_rgb(surface_alt, border, 0.45) if is_light else mix_rgb(surface_alt, border, 0.25)
    hairline = mix_rgb(bg_top, border, 0.72) if is_light else mix_rgb(bg_top, border, 0.55)

    # Terminal always keeps a crisp high-contrast dark slate editor surface
    if is_light:
        t_bg = (15, 23, 42)
        t_bar = (30, 41, 59)
        t_border = (71, 85, 105)
        t_prompt = ensure_readable_accent(raw_accent, is_light=False)
    else:
        t_bg = mix_rgb(bg_top, (8, 10, 15), 0.55)
        t_bar = mix_rgb(surface_alt, (24, 28, 38), 0.55)
        t_border = border
        t_prompt = accent

    return _Palette(
        is_light=is_light,
        bg_top=bg_top,
        bg_bottom=bg_bottom,
        bg_mid=bg_mid,
        surface=surface,
        surface_alt=surface_alt,
        border=border,
        text_primary=text_primary,
        text_secondary=text_secondary,
        text_muted=text_muted,
        accent=accent,
        secondary=secondary,
        danger=danger,
        warn=warn,
        ok=ok,
        track_bg=track_bg,
        hairline=hairline,
        terminal_bg=t_bg,
        terminal_bar=t_bar,
        terminal_border=t_border,
        terminal_text=(241, 245, 249),
        terminal_muted=(172, 186, 204),
        terminal_prompt=t_prompt,
        terminal_ok=(52, 211, 153),
        terminal_warn=(251, 191, 36),
    )


def _draw_sheen_sweep(
    img: Image.Image,
    box: tuple[int, int, int, int],
    progress: float,
    pal: _Palette,
    width_ratio: float = 0.24,
    intensity: float = 0.14,
) -> None:
    """Fast diagonal specular highlight sweep across a rectangular card region."""
    p = progress
    if p <= 0.0 or p >= 1.0:
        return
    x0, y0, x1, y1 = int(box[0]), int(box[1]), int(box[2]), int(box[3])
    bw = x1 - x0
    bh = y1 - y0
    if bw < 24 or bh < 24:
        return
    band = max(24, int(bw * width_ratio))
    skew = int(bh * 0.36)
    cx = int(-band - skew + p * (bw + band * 2 + skew * 2))
    alpha = int(255 * intensity * math.sin(math.pi * clamp01(p)))
    if alpha < 4:
        return

    overlay = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    sheen_col = (255, 255, 255, alpha) if not pal.is_light else (255, 255, 255, min(140, int(alpha * 2.2)))
    pts = [
        (cx, 0),
        (cx + band, 0),
        (cx + band - skew, bh),
        (cx - skew, bh),
    ]
    od.polygon(pts, fill=sheen_col)
    img.paste(overlay, (x0, y0), overlay)


# ---------------------------------------------------------------------------
# Audio envelope extraction (real voice reactivity at 30 FPS)
# ---------------------------------------------------------------------------

def extract_audio_envelope(
    wav_path: str | Path | None,
    fps: int,
    n_frames: int,
) -> list[float]:
    """Compute normalized per-frame RMS amplitude envelope (0.0..1.0) from a WAV file."""
    n = max(1, int(n_frames))
    if wav_path is None:
        return _synthetic_envelope(fps, n)
    p = Path(wav_path)
    if not p.is_file():
        return _synthetic_envelope(fps, n)

    try:
        with wave.open(str(p), "rb") as wf:
            channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            n_samples = wf.getnframes()
            raw = wf.readframes(n_samples)
    except Exception as exc:
        logger.debug("extract_audio_envelope fallback on %s: %s", p.name, exc)
        return _synthetic_envelope(fps, n)

    if not raw or framerate <= 0 or channels <= 0:
        return _synthetic_envelope(fps, n)

    if sampwidth == 2:
        data = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    elif sampwidth == 1:
        data = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif sampwidth == 4:
        data = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
    else:
        return _synthetic_envelope(fps, n)

    if channels > 1:
        trim = (data.size // channels) * channels
        data = data[:trim].reshape(-1, channels).mean(axis=1)

    if data.size == 0:
        return _synthetic_envelope(fps, n)

    win = max(1, int(round(framerate / float(max(1, fps)))))
    rms_vals = np.zeros(n, dtype=np.float32)
    for i in range(n):
        s0 = i * win
        if s0 >= data.size:
            break
        s1 = min(data.size, s0 + win)
        seg = data[s0:s1]
        if seg.size > 0:
            rms_vals[i] = float(np.sqrt(np.mean(seg * seg)))

    peak = float(np.percentile(rms_vals, 96)) if rms_vals.size else 0.0
    if peak < 1e-4:
        peak = float(np.max(rms_vals)) if rms_vals.size else 1.0
    if peak < 1e-5:
        return _synthetic_envelope(fps, n)

    norm = np.clip(rms_vals / peak, 0.0, 1.0)
    # Slight perceptual gamma lift so quieter syllables still drive subtle motion
    norm = np.power(norm, 0.78)

    # Fast attack, smooth release
    out: list[float] = []
    cur = 0.0
    for v in norm.tolist():
        if v > cur:
            cur = cur * 0.42 + v * 0.58
        else:
            cur = cur * 0.76 + v * 0.24
        out.append(round(clamp01(cur), 4))
    return out


def _synthetic_envelope(fps: int, n_frames: int) -> list[float]:
    out: list[float] = []
    for i in range(n_frames):
        t = i / float(max(1, fps))
        v = 0.25 + 0.35 * (0.5 + 0.5 * math.sin(t * 7.2)) * (0.5 + 0.5 * math.cos(t * 2.9))
        out.append(round(clamp01(v), 4))
    return out


# ---------------------------------------------------------------------------
# Typography & wrapping
# ---------------------------------------------------------------------------

@lru_cache(maxsize=128)
def get_font(role: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    size = max(10, int(size))
    for path_str in FONT_CANDIDATES.get(role, FONT_CANDIDATES["bold"]):
        p = Path(path_str)
        if p.is_file():
            try:
                return ImageFont.truetype(str(p), size)
            except OSError:
                continue
    return ImageFont.load_default()


def _text_width(font: ImageFont.FreeTypeFont | ImageFont.ImageFont, text: str) -> float:
    try:
        return float(font.getlength(text))
    except Exception:
        bbox = font.getbbox(text)
        return float(bbox[2] - bbox[0])


def wrap_text(
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: float,
    max_lines: int | None = None,
) -> list[str]:
    clean = " ".join((text or "").replace("\r", " ").split())
    if not clean:
        return []
    words = clean.split(" ")
    lines: list[str] = []
    current = ""

    for word in words:
        candidate = word if not current else f"{current} {word}"
        if _text_width(font, candidate) <= max_width:
            current = candidate
            continue

        if current:
            lines.append(current)
            current = ""

        if _text_width(font, word) <= max_width:
            current = word
        else:
            chunk = ""
            for ch in word:
                test = chunk + ch
                if _text_width(font, test) <= max_width or not chunk:
                    chunk = test
                else:
                    lines.append(chunk)
                    chunk = ch
            current = chunk

    if current:
        lines.append(current)

    if max_lines is not None and len(lines) > max_lines:
        trimmed = lines[:max_lines]
        last = trimmed[-1].rstrip(" .…")
        while last and _text_width(font, last + "…") > max_width:
            last = last[:-1].rstrip()
        trimmed[-1] = (last + "…") if last else "…"
        return trimmed
    return lines


def _wrap_preserve_lines(
    lines_in: list[str],
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: float,
    max_total_lines: int,
) -> list[str]:
    out: list[str] = []
    for raw in lines_in:
        if len(out) >= max_total_lines:
            break
        wrapped = wrap_text(raw, font, max_width, max_lines=max_total_lines - len(out))
        if not wrapped and raw == "":
            continue
        out.extend(wrapped)
    return out[:max_total_lines]


# ---------------------------------------------------------------------------
# Responsive safe-area layout
# ---------------------------------------------------------------------------

class _Layout:
    """Responsive safe-area layout across 9:16, 16:9, and 1:1."""

    def __init__(self, fmt: VideoFormat) -> None:
        self.fmt = fmt
        self.w = fmt.width
        self.h = fmt.height
        self.is_vertical = fmt == VideoFormat.VERTICAL
        self.is_horizontal = fmt == VideoFormat.HORIZONTAL
        self.is_square = fmt == VideoFormat.SQUARE

        if self.is_vertical:
            self.pad_x = 68
            self.top_bar_y = 66
            self.top_bar_h = 62
            self.content_top = 182
            # Subtitle margin_v (280) + 120px extra completely free
            self.bottom_safe = fmt.margin_v + 120
            self.scale = 1.0
        elif self.is_horizontal:
            self.pad_x = 112
            self.top_bar_y = 40
            self.top_bar_h = 54
            self.content_top = 132
            self.bottom_safe = fmt.margin_v + 48
            self.scale = 0.94
        else:
            self.pad_x = 76
            self.top_bar_y = 48
            self.top_bar_h = 56
            self.content_top = 140
            self.bottom_safe = fmt.margin_v + 56
            self.scale = 0.90

        self.x0 = self.pad_x
        self.x1 = self.w - self.pad_x
        self.cw = self.x1 - self.x0
        self.y0 = self.content_top
        self.y1 = self.h - self.bottom_safe
        self.ch = self.y1 - self.y0
        self.cx = self.w // 2
        self.cy = (self.y0 + self.y1) // 2

    def s(self, px: float) -> int:
        return max(10, int(round(px * self.scale)))


# ---------------------------------------------------------------------------
# Shared chrome & header components
# ---------------------------------------------------------------------------

def _draw_chrome(
    draw: ImageDraw.ImageDraw,
    layout: _Layout,
    pal: _Palette,
    app_name: str,
    scene_num: int,
    total_scenes: int,
    global_progress: float,
    audio_level: float,
) -> None:
    """Global top progress bar, app name pill, and scene counter pill."""
    bar_h = 8 if layout.is_vertical else 6
    draw.rectangle([0, 0, layout.w, bar_h], fill=pal.track_bg)
    pw = int(round(layout.w * clamp01(global_progress)))
    if pw > 0:
        draw.rectangle([0, 0, pw, bar_h], fill=pal.accent)
        # Subtle glowing leading edge tip
        tip_w = min(pw, 28)
        draw.rectangle([pw - tip_w, 0, pw, bar_h], fill=mix_rgb(pal.accent, pal.secondary, 0.55))

    ty = layout.top_bar_y
    th = layout.top_bar_h
    font_brand = get_font("bold", layout.s(25))
    font_pill = get_font("mono", layout.s(21))

    brand_text = app_name.upper()
    bw = _text_width(font_brand, brand_text)
    pill_pad = layout.s(24)
    dot_r = layout.s(6)
    left_w = int(bw + dot_r * 2 + pill_pad * 2 + 12)
    draw.rounded_rectangle(
        [layout.x0, ty, layout.x0 + left_w, ty + th],
        radius=th // 2,
        fill=pal.surface,
        outline=mix_rgb(pal.border, pal.accent, 0.22 + 0.35 * audio_level),
        width=2,
    )
    dot_cx = layout.x0 + pill_pad + dot_r
    dot_cy = ty + th // 2
    dot_live_r = dot_r + int(round(audio_level * 2.5))
    draw.ellipse([dot_cx - dot_live_r, dot_cy - dot_live_r, dot_cx + dot_live_r, dot_cy + dot_live_r], fill=pal.accent)
    draw.text(
        (dot_cx + dot_r + 12, dot_cy),
        brand_text,
        font=font_brand,
        fill=pal.text_primary,
        anchor="lm",
    )

    counter_text = f"{scene_num:02d} / {max(1, total_scenes):02d}"
    cw = _text_width(font_pill, counter_text)
    right_w = int(cw + pill_pad * 2)
    rx0 = layout.x1 - right_w
    draw.rounded_rectangle(
        [rx0, ty, layout.x1, ty + th],
        radius=th // 2,
        fill=pal.surface,
        outline=pal.border,
        width=2,
    )
    draw.text(
        ((rx0 + layout.x1) // 2, ty + th // 2),
        counter_text,
        font=font_pill,
        fill=pal.text_secondary,
        anchor="mm",
    )

    sep_y = ty + th + (22 if layout.is_vertical else 14)
    draw.line([layout.x0, sep_y, layout.x1, sep_y], fill=pal.hairline, width=2)


def _draw_kicker(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    label: str,
    pal: _Palette,
    layout: _Layout,
    pulse: float = 0.0,
) -> int:
    font = get_font("mono", layout.s(19))
    txt = label.upper()
    tw = _text_width(font, txt)
    h = layout.s(42)
    dr = layout.s(5)
    pad_l = layout.s(22)
    gap = layout.s(14)
    pad_r = layout.s(24)
    w = int(pad_l + dr * 2 + gap + tw + pad_r)
    outline = mix_rgb(pal.border, pal.accent, 0.38 + 0.45 * pulse)
    fill = mix_rgb(pal.surface, pal.accent, 0.11 + 0.07 * pulse)
    draw.rounded_rectangle([x, y, x + w, y + h], radius=h // 2, fill=fill, outline=outline, width=2)
    dcx = x + pad_l + dr
    dcy = y + h // 2
    draw.ellipse([dcx - dr, dcy - dr, dcx + dr, dcy + dr], fill=mix_rgb(pal.accent, _WHITE, 0.2 * pulse))
    draw.text((dcx + dr + gap, dcy), txt, font=font, fill=pal.accent, anchor="lm")
    return y + h


def _draw_header_block(
    draw: ImageDraw.ImageDraw,
    scene: SceneSpec,
    layout: _Layout,
    pal: _Palette,
    t_s: float,
    kicker: str,
    audio_level: float = 0.0,
    title_max_lines: int = 2,
    title_size: int = 54,
) -> int:
    enter = ease_out_cubic(t_s / 0.42)
    dy = int((1.0 - enter) * 26)
    y = layout.y0 + dy
    tag = scene.callout_tag.strip() or kicker
    pulse = clamp01(0.35 + 0.35 * (0.5 + 0.5 * math.sin(t_s * 3.8)) + 0.35 * audio_level)
    y = _draw_kicker(draw, layout.x0, y, tag, pal, layout, pulse=pulse)
    y += layout.s(22)

    font_title = get_font("bold", layout.s(title_size))
    lines = wrap_text(scene.on_screen_title, font_title, layout.cw, max_lines=title_max_lines)
    lh = int(layout.s(title_size) * 1.16)
    col = mix_rgb(pal.bg_top, pal.text_primary, 0.18 + 0.82 * enter)
    for line in lines:
        draw.text((layout.x0, y), line, font=font_title, fill=col)
        y += lh
    return y + layout.s(14)


def _draw_window_controls(
    draw: ImageDraw.ImageDraw,
    x0: int,
    cy: int,
    layout: _Layout,
) -> None:
    r = layout.s(7)
    for idx, bcol in enumerate(((239, 68, 68), (245, 158, 11), (34, 197, 94))):
        dcx = x0 + layout.s(28 + idx * 24)
        draw.ellipse([dcx - r, cy - r, dcx + r, cy + r], fill=bcol)


def _draw_vector_check(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    size: float,
    color: tuple[int, int, int],
    width: int = 4,
) -> None:
    """Crisp vector checkmark (avoids missing Unicode glyph boxes on Windows fonts)."""
    p1 = (cx - size * 0.42, cy + size * 0.04)
    p2 = (cx - size * 0.08, cy + size * 0.36)
    p3 = (cx + size * 0.46, cy - size * 0.30)
    draw.line([p1, p2], fill=color, width=width)
    draw.line([p2, p3], fill=color, width=width)


def _draw_vector_cross(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    size: float,
    color: tuple[int, int, int],
    width: int = 4,
) -> None:
    """Crisp vector X icon matching _draw_vector_check proportions."""
    d = size * 0.34
    draw.line([(cx - d, cy - d), (cx + d, cy + d)], fill=color, width=width)
    draw.line([(cx - d, cy + d), (cx + d, cy - d)], fill=color, width=width)


# ---------------------------------------------------------------------------
# 1. HOOK KINETIC
# ---------------------------------------------------------------------------

def _render_hook_kinetic(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    scene: SceneSpec,
    layout: _Layout,
    pal: _Palette,
    t_s: float,
    dur_s: float,
    audio_level: float,
    app_truth: AppTruth | None,
) -> None:
    pulse = clamp01(0.3 + 0.4 * (0.5 + 0.5 * math.sin(t_s * 4.8)) + 0.5 * audio_level)
    bob = float_bob(t_s, amplitude=4.0, freq=2.0)

    if scene.callout_tag.strip():
        badge_label = scene.callout_tag.strip().upper()
    elif app_truth and app_truth.version and app_truth.version != "0.0.0":
        badge_label = f"v{app_truth.version}  ·  {app_truth.name.upper()}"
    else:
        badge_label = f"NTM  ·  {scene.app_key.upper()}"

    # Kinetic background accent lines sweeping subtly across the canvas
    line_enter = ease_out_cubic(t_s / 0.55)
    for k in range(5):
        ly = layout.y0 + int(layout.ch * (0.14 + k * 0.18))
        speed = 110 + k * 42
        span = layout.s(150 + k * 36)
        raw_x = int(((t_s * speed + k * 290) % (layout.w + span * 2)) - span)
        lcol = mix_rgb(pal.bg_mid, pal.accent if k % 2 == 0 else pal.secondary, 0.22 * line_enter)
        draw.line([raw_x, ly, raw_x + span, ly], fill=lcol, width=2)

    title_px = layout.s(84 if layout.is_vertical else 76)
    font_title = get_font("bold", title_px)
    title_lines = wrap_text(scene.on_screen_title, font_title, layout.cw - 20, max_lines=4)
    lh = int(title_px * 1.15)
    total_title_h = len(title_lines) * lh

    sub_text = scene.on_screen_bullets[0] if scene.on_screen_bullets else (
        app_truth.tagline if app_truth else ""
    )
    font_sub = get_font("regular", layout.s(33))
    sub_lines = wrap_text(sub_text, font_sub, layout.cw - 44, max_lines=2)
    sub_h = len(sub_lines) * layout.s(45)

    wave_h = layout.s(116 if layout.is_vertical else 92)
    block_h = layout.s(54) + layout.s(44) + total_title_h + layout.s(36) + sub_h + layout.s(62) + wave_h
    start_y = max(layout.y0 + 12, int(layout.cy - block_h // 2 + bob))

    # Vibrant audio-reactive pill badge
    font_badge = get_font("mono", layout.s(22))
    bw = _text_width(font_badge, badge_label)
    bh = layout.s(50)
    dr = layout.s(6)
    b_pad_l = layout.s(26)
    b_gap = layout.s(14)
    b_pad_r = layout.s(28)
    badge_w = int(b_pad_l + dr * 2 + b_gap + bw + b_pad_r)
    bx0 = layout.cx - badge_w // 2
    by0 = start_y + int((1.0 - ease_out_back(t_s / 0.42)) * 22)

    ring_expand = int(5 + pulse * 11)
    draw.rounded_rectangle(
        [bx0 - ring_expand, by0 - ring_expand, bx0 + badge_w + ring_expand, by0 + bh + ring_expand],
        radius=(bh + ring_expand * 2) // 2,
        outline=mix_rgb(pal.bg_top, pal.accent, 0.28 + 0.35 * audio_level),
        width=2,
    )
    pill_fill = pal.accent if not pal.is_light else pal.surface
    pill_outline = mix_rgb(pal.accent, pal.secondary, 0.45)
    pill_txt = text_on_color(pal.accent) if not pal.is_light else pal.accent
    if pal.is_light:
        pill_fill = mix_rgb(pal.surface, pal.accent, 0.12 + 0.08 * audio_level)
    draw.rounded_rectangle(
        [bx0, by0, bx0 + badge_w, by0 + bh],
        radius=bh // 2,
        fill=pill_fill,
        outline=pill_outline,
        width=2,
    )
    dcx = bx0 + b_pad_l + dr
    dcy = by0 + bh // 2
    draw.ellipse([dcx - dr, dcy - dr, dcx + dr, dcy + dr], fill=pill_txt)
    draw.text((dcx + dr + b_gap, dcy), badge_label, font=font_badge, fill=pill_txt, anchor="lm")

    # Word-by-word elastic headline
    y = by0 + bh + layout.s(46)
    word_idx = 0
    for line_idx, line in enumerate(title_lines):
        words = line.split(" ")
        line_w = _text_width(font_title, line)
        cursor_x = layout.cx - line_w / 2.0
        for wi, word in enumerate(words):
            delay = word_idx * 0.085 + 0.08
            raw_t = (t_s - delay) / 0.42
            wp_back = ease_out_back(raw_t, overshoot=1.55)
            wp = clamp01(raw_t)
            dy = int((1.0 - wp_back) * 42)
            is_accent = (
                line_idx == len(title_lines) - 1
                and wi >= max(0, len(words) - 1)
                and len(title_lines) >= 2
            )
            target_col = pal.accent if is_accent else pal.text_primary
            col = mix_rgb(pal.bg_mid, target_col, ease_out_cubic(wp * 1.25))
            if wp > 0.02:
                draw.text((cursor_x, y + dy), word, font=font_title, fill=col)
            cursor_x += _text_width(font_title, word + " ")
            word_idx += 1
        y += lh

    # Kinetic expanding accent bar
    div_p = ease_out_back((t_s - 0.30) / 0.52, overshoot=1.25)
    div_w = max(0, int(layout.s(260) * div_p + audio_level * layout.s(48)))
    div_y = y + layout.s(28)
    if div_w > 6:
        draw.rounded_rectangle(
            [layout.cx - div_w // 2, div_y, layout.cx + div_w // 2, div_y + 7],
            radius=4,
            fill=pal.accent,
        )

    # Subtitle
    sy = div_y + layout.s(38)
    sub_p = ease_out_cubic((t_s - 0.46) / 0.44)
    sub_col = mix_rgb(pal.bg_mid, pal.text_secondary, sub_p)
    for line in sub_lines:
        draw.text((layout.cx, sy + int((1.0 - sub_p) * 18)), line, font=font_sub, fill=sub_col, anchor="ma")
        sy += layout.s(45)

    # Audio-reactive visualizer bars
    wy_center = min(layout.y1 - wave_h // 2 - 14, sy + layout.s(56) + wave_h // 2)
    bar_count = 29 if layout.is_vertical else 37
    bar_gap = layout.s(10)
    bar_w = max(6, min(14, (layout.cw - bar_gap * (bar_count - 1) - 100) // bar_count))
    total_w = bar_count * bar_w + (bar_count - 1) * bar_gap
    wx0 = layout.cx - total_w // 2
    env_in = ease_out_cubic((t_s - 0.16) / 0.45)
    for i in range(bar_count):
        dist = abs(i - (bar_count - 1) / 2.0) / max(1.0, bar_count / 2.0)
        shape = (1.0 - dist * 0.68) ** 1.25
        osc = 0.5 + 0.5 * math.sin(t_s * 7.6 + i * 0.65)
        osc2 = 0.5 + 0.5 * math.cos(t_s * 4.8 - i * 0.41)
        harmonic = 0.62 * osc + 0.38 * osc2
        drive = 0.22 + 0.78 * (0.32 * harmonic + 0.68 * audio_level * (0.55 + 0.45 * harmonic))
        amp = clamp01(drive * shape * env_in)
        bh_i = max(8, int(wave_h * amp))
        bx = wx0 + i * (bar_w + bar_gap)
        bcol = mix_rgb(pal.accent, pal.secondary, dist * 0.7)
        draw.rounded_rectangle(
            [bx, wy_center - bh_i // 2, bx + bar_w, wy_center + bh_i // 2],
            radius=bar_w // 2,
            fill=mix_rgb(pal.track_bg, bcol, 0.38 + 0.62 * amp),
        )


# ---------------------------------------------------------------------------
# 2. COMPARISON SPLIT (VS battle)
# ---------------------------------------------------------------------------

def _split_comparison_items(scene: SceneSpec) -> tuple[list[str], list[str]]:
    raw = [b.strip() for b in scene.on_screen_bullets if b.strip()]
    left: list[str] = []
    right: list[str] = []
    for item in raw:
        for sep in ("→", "->", "|", " vs "):
            if sep in item:
                parts = item.split(sep, 1)
                left.append(parts[0].strip())
                right.append(parts[1].strip())
                break
        else:
            if len(left) <= len(right):
                left.append(item)
            else:
                right.append(item)
    if not left:
        left = ["Flujo lento o manual", "Opciones dispersas"]
    if not right:
        right = ["Directo y reversible", "Control local en un clic"]
    return left[:3], right[:3]


def _render_comparison_split(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    scene: SceneSpec,
    layout: _Layout,
    pal: _Palette,
    t_s: float,
    dur_s: float,
    audio_level: float,
    app_truth: AppTruth | None,
) -> None:
    y = _draw_header_block(
        draw, scene, layout, pal, t_s, kicker="ANTES  /  DESPUÉS",
        audio_level=audio_level, title_max_lines=2, title_size=50 if layout.is_vertical else 44,
    )

    left_items, right_items = _split_comparison_items(scene)
    y += layout.s(18)
    avail_h = layout.y1 - y - layout.s(16)
    gap = layout.s(38 if layout.is_vertical else 36)

    if layout.is_vertical:
        boxes = [
            (layout.x0, y, layout.x1, y + (avail_h - gap) // 2),
            (layout.x0, y + (avail_h + gap) // 2, layout.x1, y + avail_h),
        ]
        vs_cx = layout.cx
        vs_cy = y + (avail_h - gap) // 2 + gap // 2
    else:
        bw = (layout.cw - gap) // 2
        boxes = [
            (layout.x0, y, layout.x0 + bw, y + avail_h),
            (layout.x0 + bw + gap, y, layout.x1, y + avail_h),
        ]
        vs_cx = layout.x0 + bw + gap // 2
        vs_cy = y + avail_h // 2

    specs = [
        ("ANTES · FRICCIÓN", left_items, pal.danger, 0.34, 0.08, "×", -1),
        ("DESPUÉS · CONTROL", right_items, pal.accent, 0.94, 0.24, "✓", 1),
    ]

    font_lbl = get_font("mono", layout.s(20))
    font_body = get_font("bold", layout.s(29 if layout.is_vertical else 26))
    font_icon = get_font("bold", layout.s(28))

    for (bx0, by0, bx1, by1), (label, items, col, bar_target, delay, icon, side) in zip(boxes, specs):
        p = ease_out_back((t_s - delay) / 0.50, overshoot=1.18)
        fade_p = ease_out_cubic((t_s - delay) / 0.38)
        dx = int((1.0 - p) * (side * 120))
        cx0, cx1 = bx0 + dx, bx1 + dx
        cy0, cy1 = by0, by1

        if fade_p <= 0.02:
            continue

        fill_col = mix_rgb(pal.surface, col, 0.07 if not pal.is_light else 0.06)
        bd_col = mix_rgb(pal.border, col, 0.50 * fade_p + 0.15 * (audio_level if side == 1 else 0.0))
        draw.rounded_rectangle([cx0, cy0, cx1, cy1], radius=24, fill=fill_col, outline=bd_col, width=3 if side == 1 else 2)

        pad = layout.s(32)
        draw.text((cx0 + pad, cy0 + pad), label, font=font_lbl, fill=col)

        # Animated horizontal bar
        bar_y = cy0 + pad + layout.s(40)
        bar_w = (cx1 - cx0) - pad * 2
        bar_h = layout.s(18)
        draw.rounded_rectangle([cx0 + pad, bar_y, cx0 + pad + bar_w, bar_y + bar_h], radius=bar_h // 2, fill=pal.track_bg)
        fill_w = int(bar_w * bar_target * ease_out_cubic((t_s - delay - 0.14) / 0.72))
        if fill_w > bar_h:
            draw.rounded_rectangle([cx0 + pad, bar_y, cx0 + pad + fill_w, bar_y + bar_h], radius=bar_h // 2, fill=col)

        cur_y = bar_y + bar_h + layout.s(32)
        row_step = max(layout.s(54), (cy1 - cur_y - pad) // max(1, len(items)))
        for idx, item in enumerate(items):
            ip = ease_out_cubic((t_s - delay - 0.22 - idx * 0.12) / 0.36)
            ic = mix_rgb(fill_col, pal.text_primary, ip)
            icon_cx = cx0 + pad + layout.s(13)
            icon_cy = cur_y + layout.s(18)
            icon_col = mix_rgb(fill_col, col, max(0.35, ip))
            if side == 1:
                _draw_vector_check(draw, icon_cx, icon_cy, layout.s(22), icon_col, width=4)
            else:
                _draw_vector_cross(draw, icon_cx, icon_cy, layout.s(22), icon_col, width=4)
            tx = cx0 + pad + layout.s(42)
            lines = wrap_text(item, font_body, (cx1 - pad) - tx, max_lines=2)
            for li, ln in enumerate(lines):
                draw.text((tx, cur_y + li * layout.s(36)), ln, font=font_body, fill=ic)
            cur_y += max(row_step, len(lines) * layout.s(36) + layout.s(14))
            if cur_y > cy1 - pad:
                break

        # Diagonal specular sheen across the winning card
        if side == 1 and t_s > 0.75:
            sheen_p = ((t_s - 0.75) % 2.6) / 0.85
            if sheen_p < 1.0:
                _draw_sheen_sweep(img, (cx0, cy0, cx1, cy1), sheen_p, pal, intensity=0.14)

    # Gently rotating circular VS badge at the seam
    vs_p = ease_out_back((t_s - 0.28) / 0.45, overshoot=1.6)
    vs_r = int(layout.s(42) * vs_p + audio_level * layout.s(6))
    if vs_r > 10:
        outer_r = vs_r + 8
        angle = t_s * 55.0
        draw.arc([vs_cx - outer_r, vs_cy - outer_r, vs_cx + outer_r, vs_cy + outer_r], start=angle, end=angle + 110, fill=pal.accent, width=4)
        draw.arc([vs_cx - outer_r, vs_cy - outer_r, vs_cx + outer_r, vs_cy + outer_r], start=angle + 180, end=angle + 290, fill=pal.danger, width=4)
        draw.ellipse(
            [vs_cx - vs_r, vs_cy - vs_r, vs_cx + vs_r, vs_cy + vs_r],
            fill=pal.surface,
            outline=pal.border,
            width=3,
        )
        font_vs = get_font("bold", layout.s(28))
        draw.text((vs_cx, vs_cy), "VS", font=font_vs, fill=pal.text_primary, anchor="mm")


# ---------------------------------------------------------------------------
# 3. TERMINAL DEMO
# ---------------------------------------------------------------------------

def _draw_syntax_line(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    shown: str,
    full_row: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    pal: _Palette,
) -> None:
    stripped = full_row.lstrip()
    if stripped.startswith(("//", "#")):
        draw.text((x, y), shown, font=font, fill=pal.terminal_muted)
        return
    if stripped.startswith(("OK", "✓", "[OK]")):
        draw.text((x, y), shown, font=font, fill=pal.terminal_ok)
        return
    if stripped.startswith(("ERR", "WARN", "!")):
        draw.text((x, y), shown, font=font, fill=pal.terminal_warn)
        return

    # Token-level lightweight syntax coloring
    cx = float(x)
    tokens = re.findall(r'("[^"]*"|--?[A-Za-z0-9_-]+|\$|>|\b\d+(?:\.\d+)?%?\b|\s+|[^\s]+)', shown)
    for tok in tokens:
        if tok in ("$", ">") and cx < x + 40:
            col = pal.terminal_prompt
        elif tok.startswith('"'):
            col = (253, 224, 71)  # soft amber string
        elif tok.startswith("-"):
            col = (125, 211, 252)  # sky flag
        elif re.fullmatch(r"\d+(?:\.\d+)?%?", tok):
            col = (196, 181, 253)  # violet number
        elif tok.strip() in ("rust", "ffmpeg", "winget", "cargo", "safetune", "streamlite", "clipcut"):
            col = pal.terminal_prompt
        else:
            col = pal.terminal_text
        draw.text((cx, y), tok, font=font, fill=col)
        cx += _text_width(font, tok)


def _render_terminal_demo(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    scene: SceneSpec,
    layout: _Layout,
    pal: _Palette,
    t_s: float,
    dur_s: float,
    audio_level: float,
    app_truth: AppTruth | None,
) -> None:
    y = _draw_header_block(
        draw, scene, layout, pal, t_s, kicker="TERMINAL EN VIVO",
        audio_level=audio_level, title_max_lines=2, title_size=50 if layout.is_vertical else 44,
    )

    lines = [ln for ln in scene.terminal_lines if ln.strip()]
    if not lines and app_truth and app_truth.code_snippets:
        lines = list(app_truth.code_snippets[:6])
    if not lines:
        lines = [f"$ {scene.app_key} --help", "Listo para ejecutar localmente."]

    enter = ease_out_back(t_s / 0.45, overshoot=1.08)
    win_y0 = y + layout.s(18) + int((1.0 - enter) * 28)
    win_y1 = min(layout.y1 - layout.s(18), win_y0 + layout.s(760 if layout.is_vertical else 520))
    if win_y1 - win_y0 < 230:
        win_y1 = layout.y1 - 12

    bd_col = mix_rgb(pal.terminal_border, pal.accent, 0.18 + 0.35 * audio_level)
    draw.rounded_rectangle(
        [layout.x0, win_y0, layout.x1, win_y1],
        radius=20,
        fill=pal.terminal_bg,
        outline=bd_col,
        width=2,
    )
    tb_h = layout.s(56)
    draw.rounded_rectangle([layout.x0, win_y0, layout.x1, win_y0 + tb_h], radius=20, fill=pal.terminal_bar)
    draw.rectangle([layout.x0 + 2, win_y0 + tb_h - 20, layout.x1 - 2, win_y0 + tb_h], fill=pal.terminal_bar)
    draw.line([layout.x0, win_y0 + tb_h, layout.x1, win_y0 + tb_h], fill=pal.terminal_border, width=2)

    _draw_window_controls(draw, layout.x0, win_y0 + tb_h // 2, layout)
    font_tb = get_font("mono", layout.s(19))
    draw.text(
        (layout.cx, win_y0 + tb_h // 2),
        f"{scene.app_key} — terminal",
        font=font_tb,
        fill=pal.terminal_muted,
        anchor="mm",
    )

    # Progress bar reservation at bottom of terminal window
    prog_block_h = layout.s(92)
    font_mono = get_font("mono", layout.s(26 if layout.is_vertical else 23))
    pad_in = layout.s(30)
    text_x = layout.x0 + pad_in
    text_w = (layout.x1 - pad_in) - text_x - 16
    lh = int(layout.s(26 if layout.is_vertical else 23) * 1.54)
    body_h = (win_y1 - prog_block_h) - (win_y0 + tb_h) - pad_in
    max_rows = max(2, body_h // lh)
    wrapped_rows = _wrap_preserve_lines(lines, font_mono, text_w, max_rows)

    total_chars = sum(max(1, len(r)) for r in wrapped_rows)
    typing_window = max(0.8, dur_s * 0.68)
    type_progress = clamp01((t_s - 0.22) / typing_window)
    typed_budget = int(type_progress * (total_chars + 1))

    cur_y = win_y0 + tb_h + pad_in
    remaining = typed_budget
    cursor_pos: tuple[float, float] | None = None

    for r_idx, row in enumerate(wrapped_rows):
        if remaining <= 0 and r_idx > 0:
            break
        shown = row[: max(0, remaining)]
        remaining -= max(1, len(row))
        _draw_syntax_line(draw, text_x, cur_y, shown, row, font_mono, pal)
        if remaining <= 0 or r_idx == len(wrapped_rows) - 1:
            cursor_pos = (text_x + _text_width(font_mono, shown) + 4, cur_y)
        cur_y += lh

    # Blinking cursor
    if cursor_pos is not None and int(t_s * 2.8) % 2 == 0:
        cx, cy = cursor_pos
        ch_w = layout.s(13)
        ch_h = int(layout.s(26 if layout.is_vertical else 23) * 1.12)
        if cx + ch_w <= layout.x1 - 14:
            draw.rectangle([cx, cy + 2, cx + ch_w, cy + ch_h], fill=pal.terminal_prompt)

    # Animated progress bar [██████░░] XX% at bottom
    sep_y = win_y1 - prog_block_h
    draw.line([layout.x0 + 18, sep_y, layout.x1 - 18, sep_y], fill=pal.terminal_border, width=1)

    p_bar = ease_out_cubic(clamp01((t_s - 0.30) / max(0.8, dur_s * 0.72)))
    pct = int(round(p_bar * 100))
    total_blocks = 12 if layout.is_vertical else 18
    filled_blocks = int(round(p_bar * total_blocks))
    ascii_bar = "[" + ("█" * filled_blocks) + ("░" * (total_blocks - filled_blocks)) + f"] {pct:3d}%"
    status_lbl = "COMPLETADO [OK]" if pct >= 99 else "EJECUTANDO..."
    status_col = pal.terminal_ok if pct >= 99 else pal.terminal_prompt

    font_prog = get_font("mono", layout.s(21))
    py = sep_y + layout.s(22)
    draw.text((text_x, py), ascii_bar, font=font_prog, fill=status_col)
    draw.text((layout.x1 - pad_in, py), status_lbl, font=font_prog, fill=status_col, anchor="ra")

    # Visual slim track below ASCII bar
    bar_x0 = text_x
    bar_x1 = layout.x1 - pad_in
    bar_y0 = py + layout.s(36)
    draw.rounded_rectangle([bar_x0, bar_y0, bar_x1, bar_y0 + 10], radius=5, fill=(38, 46, 62))
    fw = int((bar_x1 - bar_x0) * p_bar)
    if fw > 6:
        draw.rounded_rectangle([bar_x0, bar_y0, bar_x0 + fw, bar_y0 + 10], radius=5, fill=pal.terminal_prompt)


# ---------------------------------------------------------------------------
# 4. METRIC HIGHLIGHT (with dual counter-rotating orbital rings)
# ---------------------------------------------------------------------------

def _format_metric_countup(metric_value: str, progress: float) -> tuple[str, float]:
    raw = (metric_value or "").strip()
    if not raw:
        return "100%", ease_out_cubic(progress)
    if re.fullmatch(r"\d+\s*:\s*\d+", raw):
        return raw, 0.88
    m = re.search(r"(\d+(?:\.\d+)?)", raw)
    if not m:
        return raw, 0.82
    num_str = m.group(1)
    target = float(num_str)
    cur = target * ease_out_cubic(progress)
    if "." in num_str:
        decimals = len(num_str.split(".", 1)[1])
        formatted_num = f"{cur:.{decimals}f}"
    else:
        formatted_num = str(int(round(cur)))
    animated = raw[: m.start(1)] + formatted_num + raw[m.end(1) :]
    ring_target = clamp01(target / 100.0) if "%" in raw else 0.86
    return animated, ring_target


def _draw_metric_orbital_rings(
    img: Image.Image,
    cx: int,
    cy: int,
    radius: int,
    thickness: int,
    fraction: float,
    t_s: float,
    audio_level: float,
    pal: _Palette,
) -> None:
    """Anti-aliased main progress ring + two counter-rotating orbital rings."""
    scale = 2
    outer_r = int(radius + thickness + 48 + audio_level * 12)
    side = (outer_r + 16) * 2
    layer = Image.new("RGBA", (side * scale, side * scale), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    c = (side * scale) // 2

    # Soft audio-reactive pulse halo ring
    pulse_r = int((radius + 14 + audio_level * 22) * scale)
    halo_alpha = int(38 + audio_level * 58)
    d.ellipse([c - pulse_r, c - pulse_r, c + pulse_r, c + pulse_r], outline=(*pal.accent, halo_alpha), width=int(4 * scale))

    # Outer orbital ring (rotating clockwise)
    or1 = int((radius + thickness + 22) * scale)
    ang1 = t_s * 38.0
    for seg in range(4):
        s_deg = ang1 + seg * 90.0
        d.arc([c - or1, c - or1, c + or1, c + or1], start=s_deg, end=s_deg + 42.0, fill=(*pal.accent, 145), width=int(4 * scale))
    # Orbiting dot on outer ring
    rad1 = math.radians(ang1 + 42.0)
    dx1 = c + math.cos(rad1) * (or1 - 2 * scale)
    dy1 = c + math.sin(rad1) * (or1 - 2 * scale)
    dot1 = int(9 * scale)
    d.ellipse([dx1 - dot1, dy1 - dot1, dx1 + dot1, dy1 + dot1], fill=(*pal.accent, 255))

    # Inner orbital ring (rotating counter-clockwise)
    or2 = int((radius - thickness - 22) * scale)
    ang2 = -t_s * 54.0
    for seg in range(3):
        s_deg = ang2 + seg * 120.0
        d.arc([c - or2, c - or2, c + or2, c + or2], start=s_deg, end=s_deg + 58.0, fill=(*pal.secondary, 155), width=int(3 * scale))
    rad2 = math.radians(ang2)
    dx2 = c + math.cos(rad2) * (or2 - 1.5 * scale)
    dy2 = c + math.sin(rad2) * (or2 - 1.5 * scale)
    dot2 = int(7 * scale)
    d.ellipse([dx2 - dot2, dy2 - dot2, dx2 + dot2, dy2 + dot2], fill=(*pal.secondary, 255))

    # Main progress track & arc
    r = radius * scale
    th = thickness * scale
    bbox = [c - r, c - r, c + r, c + r]
    d.arc(bbox, start=0, end=360, fill=(*pal.track_bg, 255), width=th)

    frac = clamp01(fraction)
    if frac > 0.005:
        sweep = 360.0 * frac
        start_deg = -90.0
        end_deg = start_deg + sweep
        d.arc(bbox, start=start_deg, end=end_deg, fill=(*pal.accent, 255), width=th)
        rad_end = math.radians(end_deg)
        ex = c + math.cos(rad_end) * (r - th * 0.5)
        ey = c + math.sin(rad_end) * (r - th * 0.5)
        cap_r = th * 0.56
        cap_col = mix_rgb(pal.accent, _WHITE, 0.32)
        d.ellipse([ex - cap_r, ey - cap_r, ex + cap_r, ey + cap_r], fill=(*cap_col, 255))

    layer_sm = layer.resize((side, side), resample=Image.Resampling.BILINEAR)
    img.paste(layer_sm, (cx - side // 2, cy - side // 2), layer_sm)


def _render_metric_highlight(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    scene: SceneSpec,
    layout: _Layout,
    pal: _Palette,
    t_s: float,
    dur_s: float,
    audio_level: float,
    app_truth: AppTruth | None,
) -> None:
    y = _draw_header_block(
        draw, scene, layout, pal, t_s, kicker="DATO VERIFICADO",
        audio_level=audio_level, title_max_lines=2, title_size=48 if layout.is_vertical else 42,
    )

    metric_raw = scene.metric_value.strip() or (
        str(next(iter(app_truth.metrics.values()))) if (app_truth and app_truth.metrics) else "100%"
    )
    metric_label = scene.metric_label.strip() or (scene.on_screen_bullets[0] if scene.on_screen_bullets else "")

    count_p = clamp01((t_s - 0.12) / max(0.8, min(1.8, dur_s * 0.55)))
    display_text, ring_target = _format_metric_countup(metric_raw, count_p)
    ring_frac = ring_target * ease_out_cubic(count_p)

    avail_h = layout.y1 - y - layout.s(30)
    radius = min(layout.s(235 if layout.is_vertical else 185), max(layout.s(120), avail_h // 2 - layout.s(82)))
    thickness = layout.s(24 if layout.is_vertical else 20)
    ring_cy = y + avail_h // 2 - (layout.s(36) if metric_label else 0) + int(float_bob(t_s, amplitude=3.5, freq=1.8))
    ring_cx = layout.cx

    _draw_metric_orbital_rings(img, ring_cx, ring_cy, radius, thickness, ring_frac, t_s, audio_level, pal)

    # Fit giant number with subtle audio-reactive scale bounce
    inner_diam = (radius - thickness) * 1.50
    base_size = layout.s(154 if layout.is_vertical else 122)
    val_size = int(base_size * (1.0 + audio_level * 0.05))
    font_val = get_font("bold", val_size)
    while val_size > layout.s(44) and _text_width(font_val, display_text) > inner_diam:
        val_size -= 6
        font_val = get_font("bold", val_size)

    draw.text((ring_cx, ring_cy - layout.s(4)), display_text, font=font_val, fill=pal.text_primary, anchor="mm")

    if metric_label:
        font_sub = get_font("mono", layout.s(24))
        sub_lines = wrap_text(metric_label.upper(), font_sub, layout.cw - 80, max_lines=2)
        sy = ring_cy + radius + layout.s(62)
        p_lbl = ease_out_cubic((t_s - 0.30) / 0.45)
        for ln in sub_lines:
            draw.text((ring_cx, sy), ln, font=font_sub, fill=mix_rgb(pal.bg_bottom, pal.accent, p_lbl), anchor="ma")
            sy += layout.s(34)

    if scene.on_screen_bullets and layout.is_vertical:
        note = scene.on_screen_bullets[0]
        font_note = get_font("regular", layout.s(27))
        note_lines = wrap_text(note, font_note, layout.cw - 64, max_lines=2)
        card_h = len(note_lines) * layout.s(36) + layout.s(36)
        cy1 = layout.y1 - layout.s(12)
        cy0 = cy1 - card_h
        if cy0 > ring_cy + radius + layout.s(124):
            draw.rounded_rectangle(
                [layout.x0, cy0, layout.x1, cy1],
                radius=18,
                fill=pal.surface,
                outline=pal.border,
                width=2,
            )
            ny = cy0 + layout.s(18)
            for ln in note_lines:
                draw.text((layout.cx, ny), ln, font=font_note, fill=pal.text_secondary, anchor="ma")
                ny += layout.s(36)


# ---------------------------------------------------------------------------
# 5. STEP CASCADE (Vertical timeline 01 -> 02 -> 03)
# ---------------------------------------------------------------------------

def _render_step_cascade(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    scene: SceneSpec,
    layout: _Layout,
    pal: _Palette,
    t_s: float,
    dur_s: float,
    audio_level: float,
    app_truth: AppTruth | None,
) -> None:
    y = _draw_header_block(
        draw, scene, layout, pal, t_s, kicker="PASO A PASO",
        audio_level=audio_level, title_max_lines=2, title_size=50 if layout.is_vertical else 44,
    )

    steps = [b.strip() for b in scene.on_screen_bullets if b.strip()]
    if not steps and app_truth:
        steps = app_truth.verified_facts[:3]
    if not steps:
        steps = ["Selecciona tu ajuste", "Previsualiza el cambio", "Aplica de forma reversible"]
    steps = steps[:4]

    y += layout.s(26)
    avail_h = layout.y1 - y - layout.s(24)
    n = len(steps)
    gap = layout.s(26 if layout.is_vertical else 20)
    card_h = min(layout.s(215 if layout.is_vertical else 148), max(layout.s(108), (avail_h - gap * (n - 1)) // n))

    rail_x = layout.x0 + layout.s(46)
    node_r = layout.s(30)
    card_x0 = rail_x + node_r + layout.s(32)
    card_x1 = layout.x1

    # Centers of all step nodes
    node_ys = [y + i * (card_h + gap) + card_h // 2 for i in range(n)]

    # Animated vertical connector line drawing downward
    if n > 1:
        line_p = ease_out_cubic((t_s - 0.12) / max(0.7, dur_s * 0.58))
        y_top = node_ys[0]
        y_bot = node_ys[-1]
        draw.line([rail_x, y_top, rail_x, y_bot], fill=pal.track_bg, width=6)
        cur_bot = int(y_top + (y_bot - y_top) * line_p)
        if cur_bot > y_top:
            draw.line([rail_x, y_top, rail_x, cur_bot], fill=pal.accent, width=6)

    font_num = get_font("mono", layout.s(24))
    font_step = get_font("bold", layout.s(30 if layout.is_vertical else 26))

    for i, text in enumerate(steps):
        delay = 0.12 + i * 0.24
        p_back = ease_out_back((t_s - delay) / 0.46, overshoot=1.3)
        p = ease_out_cubic((t_s - delay) / 0.36)
        if p <= 0.01:
            continue

        cy_mid = node_ys[i]
        nr = max(6, int(node_r * clamp01(p_back) + (audio_level * 3 if i == n - 1 else 0)))
        draw.ellipse(
            [rail_x - nr, cy_mid - nr, rail_x + nr, cy_mid + nr],
            fill=pal.accent if p > 0.35 else pal.surface,
            outline=mix_rgb(pal.border, pal.accent, p),
            width=3,
        )
        draw.text(
            (rail_x, cy_mid),
            f"{i + 1:02d}",
            font=font_num,
            fill=text_on_color(pal.accent) if p > 0.35 else pal.text_primary,
            anchor="mm",
        )

        # Sliding card
        dx = int((1.0 - p_back) * 68)
        cx0, cx1 = card_x0 + dx, card_x1 + dx
        cy0 = cy_mid - card_h // 2
        cy1 = cy0 + card_h

        draw.rounded_rectangle(
            [cx0, cy0, cx1, cy1],
            radius=20,
            fill=pal.surface,
            outline=mix_rgb(pal.border, pal.accent, 0.32 * p),
            width=2,
        )
        # Small horizontal tick connecting node to card
        draw.line([rail_x + nr, cy_mid, cx0, cy_mid], fill=mix_rgb(pal.border, pal.accent, p), width=3)

        tx = cx0 + layout.s(30)
        tw = (cx1 - layout.s(28)) - tx
        lines = wrap_text(text, font_step, tw, max_lines=3 if layout.is_vertical else 2)
        lh = int(layout.s(30 if layout.is_vertical else 26) * 1.24)
        ty = cy_mid - (len(lines) * lh) // 2
        tcol = mix_rgb(pal.surface, pal.text_primary, p)
        for ln in lines:
            draw.text((tx, ty), ln, font=font_step, fill=tcol)
            ty += lh

        sheen_t = (t_s - delay - 0.32) / 0.62
        if 0.0 < sheen_t < 1.0:
            _draw_sheen_sweep(img, (cx0, cy0, cx1, cy1), sheen_t, pal, intensity=0.14)


# ---------------------------------------------------------------------------
# 6. FEATURE GRID (Modern Bento 2x2)
# ---------------------------------------------------------------------------

def _render_feature_grid(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    scene: SceneSpec,
    layout: _Layout,
    pal: _Palette,
    t_s: float,
    dur_s: float,
    audio_level: float,
    app_truth: AppTruth | None,
) -> None:
    y = _draw_header_block(
        draw, scene, layout, pal, t_s, kicker="CARACTERÍSTICAS CLAVE",
        audio_level=audio_level, title_max_lines=2, title_size=50 if layout.is_vertical else 44,
    )

    items = [b.strip() for b in scene.on_screen_bullets if b.strip()]
    if not items and app_truth:
        items = app_truth.verified_facts[:4]
    if not items:
        items = [scene.on_screen_title]
    items = items[:4]

    y += layout.s(18)
    avail_h = layout.y1 - y - layout.s(16)
    gap = layout.s(22)

    if len(items) == 1:
        cols, rows = 1, 1
        card_w = layout.cw
        card_h = min(layout.s(300), avail_h)
    else:
        # True modern 2x2 Bento layout across all orientations
        cols = 2
        rows = math.ceil(len(items) / 2)
        card_w = (layout.cw - gap) // 2
        card_h = min(
            layout.s(380 if layout.is_vertical else 255),
            max(layout.s(170), (avail_h - gap * (rows - 1)) // rows),
        )

    font_item = get_font("bold", layout.s(28 if layout.is_vertical else 26))
    font_num = get_font("mono", layout.s(19))
    font_tag = get_font("mono", layout.s(17))

    for i, item in enumerate(items):
        r = i // cols
        c = i % cols
        # If odd count on last row, span full width for clean Bento balance
        is_spanning_last = (cols == 2 and len(items) % 2 == 1 and i == len(items) - 1)
        this_w = layout.cw if is_spanning_last else card_w

        delay = 0.10 + i * 0.14
        p_back = ease_out_back((t_s - delay) / 0.45, overshoot=1.35)
        p = ease_out_cubic((t_s - delay) / 0.36)
        if p <= 0.01:
            continue

        cx0 = layout.x0 + (0 if is_spanning_last else c * (card_w + gap))
        cy0 = y + r * (card_h + gap) + int((1.0 - p_back) * 32)
        cx1 = cx0 + this_w
        cy1 = cy0 + card_h

        col_i = pal.accent if i % 2 == 0 else pal.secondary
        draw.rounded_rectangle(
            [cx0, cy0, cx1, cy1],
            radius=24,
            fill=pal.surface,
            outline=mix_rgb(pal.border, col_i, 0.30 * p + (0.20 * audio_level if i == 0 else 0.0)),
            width=2,
        )

        # Top subtle accent bar
        bar_w = int((this_w - 56) * p)
        if bar_w > 6:
            draw.rounded_rectangle([cx0 + 28, cy0 + 20, cx0 + 28 + bar_w, cy0 + 26], radius=3, fill=col_i)

        # Animated status dot circle
        chk_p = ease_out_cubic((t_s - delay - 0.16) / 0.32)
        cr = layout.s(22)
        ccx = cx0 + layout.s(46)
        ccy = cy0 + layout.s(68)
        draw.ellipse(
            [ccx - cr, ccy - cr, ccx + cr, ccy + cr],
            fill=mix_rgb(pal.surface_alt, col_i, 0.20 * chk_p),
            outline=mix_rgb(pal.border, col_i, chk_p),
            width=2,
        )
        if chk_p > 0.15:
            p1 = (ccx - cr * 0.40, ccy + cr * 0.04)
            p2 = (ccx - cr * 0.08, ccy + cr * 0.34)
            p3 = (ccx + cr * 0.44, ccy - cr * 0.28)
            if chk_p < 0.5:
                k = chk_p / 0.5
                draw.line([p1, (p1[0] + (p2[0] - p1[0]) * k, p1[1] + (p2[1] - p1[1]) * k)], fill=col_i, width=4)
            else:
                k = (chk_p - 0.5) / 0.5
                draw.line([p1, p2], fill=col_i, width=4)
                draw.line([p2, (p2[0] + (p3[0] - p2[0]) * k, p2[1] + (p3[1] - p2[1]) * k)], fill=col_i, width=4)

        draw.text((cx1 - layout.s(26), ccy), f"0{i + 1}", font=font_num, fill=pal.text_muted, anchor="rm")

        # Body text
        tx = cx0 + layout.s(26)
        tw = this_w - layout.s(52)
        ty_start = ccy + cr + layout.s(26)
        max_lines = 4 if (layout.is_vertical and not is_spanning_last) else 3
        wrapped = wrap_text(item, font_item, tw, max_lines=max_lines)
        lh = int(layout.s(28 if layout.is_vertical else 26) * 1.24)
        ty = ty_start
        tcol = mix_rgb(pal.surface, pal.text_primary, p)
        for ln in wrapped:
            draw.text((tx, ty), ln, font=font_item, fill=tcol)
            ty += lh

        # Bottom animated indicator pill inside tile
        ind_y = cy1 - layout.s(36)
        if ind_y > ty + 6:
            draw.rounded_rectangle([tx, ind_y, cx1 - layout.s(26), ind_y + 8], radius=4, fill=pal.track_bg)
            fw = int((tw) * (0.45 + 0.50 * clamp01(p)))
            if fw > 6:
                draw.rounded_rectangle([tx, ind_y, tx + fw, ind_y + 8], radius=4, fill=col_i)
            if ind_y - layout.s(24) > ty + 6:
                draw.text((tx, ind_y - layout.s(22)), "ACTIVO", font=font_tag, fill=col_i)

        sheen_t = (t_s - delay - 0.35) / 0.65
        if 0.0 < sheen_t < 1.0:
            _draw_sheen_sweep(img, (cx0, cy0, cx1, cy1), sheen_t, pal, intensity=0.12)


# ---------------------------------------------------------------------------
# 7. WAVEFORM CALLOUT (28 live stereo spectrum bars driven by voice RMS)
# ---------------------------------------------------------------------------

def _draw_stereo_spectrum(
    draw: ImageDraw.ImageDraw,
    cx: int,
    cy: int,
    width: int,
    max_bar_h: int,
    bar_count: int,
    t_s: float,
    audio_level: float,
    pal: _Palette,
    enter: float,
    phase_offset: float = 0.0,
) -> None:
    gap = max(6, width // (bar_count * 3))
    bar_w = max(6, (width - gap * (bar_count - 1)) // bar_count)
    total_w = bar_count * bar_w + (bar_count - 1) * gap
    x0 = cx - total_w // 2

    for i in range(bar_count):
        dist = abs(i - (bar_count - 1) / 2.0) / max(1.0, bar_count / 2.0)
        envelope = (1.0 - dist * 0.62) ** 1.15
        w1 = 0.5 + 0.5 * math.sin(t_s * 8.4 + i * 0.72 + phase_offset)
        w2 = 0.5 + 0.5 * math.cos(t_s * 5.1 - i * 0.43 + phase_offset * 0.6)
        spectral = 0.58 * w1 + 0.42 * w2
        amp = clamp01((0.18 + 0.82 * (0.25 * spectral + 0.75 * audio_level * (0.48 + 0.52 * spectral))) * envelope * enter)
        bh = max(8, int(max_bar_h * amp))
        bx = x0 + i * (bar_w + gap)
        bcol = mix_rgb(pal.accent, pal.secondary, dist * 0.85)
        draw.rounded_rectangle(
            [bx, cy - bh // 2, bx + bar_w, cy + bh // 2],
            radius=bar_w // 2,
            fill=mix_rgb(pal.track_bg, bcol, 0.35 + 0.65 * amp),
        )


def _render_waveform_callout(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    scene: SceneSpec,
    layout: _Layout,
    pal: _Palette,
    t_s: float,
    dur_s: float,
    audio_level: float,
    app_truth: AppTruth | None,
) -> None:
    enter = ease_out_back(t_s / 0.45, overshoot=1.2)
    bob = float_bob(t_s, amplitude=4.5, freq=2.0)
    bar_count = 28

    # Kicker centered above upper spectrum
    k_label = scene.callout_tag.strip() or "EN DIRECTO"
    font_k = get_font("mono", layout.s(20))
    kw = int(_text_width(font_k, k_label.upper()) + layout.s(56))
    kh = layout.s(46)
    ky = max(layout.y0 + 18, layout.cy - layout.s(360 if layout.is_vertical else 285))
    draw.rounded_rectangle(
        [layout.cx - kw // 2, ky, layout.cx + kw // 2, ky + kh],
        radius=kh // 2,
        fill=mix_rgb(pal.surface, pal.accent, 0.14),
        outline=mix_rgb(pal.border, pal.accent, 0.55 + 0.35 * audio_level),
        width=2,
    )
    draw.text((layout.cx, ky + kh // 2), k_label.upper(), font=font_k, fill=pal.accent, anchor="mm")

    spec_w = min(layout.cw - 24, layout.s(860))
    max_bh = layout.s(135 if layout.is_vertical else 95)

    # Top spectrum (14 bars? Specification says 28 stereo spectrum bars — render 28 wide symmetric stereo bars top & bottom mirrored!)
    top_spec_y = ky + kh + layout.s(92 if layout.is_vertical else 72)
    _draw_stereo_spectrum(draw, layout.cx, top_spec_y, spec_w, max_bh, bar_count, t_s, audio_level, pal, clamp01(enter), phase_offset=0.0)

    # Central punchy callout card
    card_pad_x = layout.s(44)
    font_q = get_font("bold", layout.s(60 if layout.is_vertical else 50))
    q_lines = wrap_text(scene.on_screen_title, font_q, layout.cw - card_pad_x * 2 - 20, max_lines=3)
    lh = int(layout.s(60 if layout.is_vertical else 50) * 1.18)
    sub_text = scene.on_screen_bullets[0] if scene.on_screen_bullets else ""
    font_sub = get_font("regular", layout.s(28))
    sub_lines = wrap_text(sub_text, font_sub, layout.cw - card_pad_x * 2 - 20, max_lines=2) if sub_text else []

    card_h = len(q_lines) * lh + (len(sub_lines) * layout.s(38) + layout.s(24) if sub_lines else 0) + layout.s(76)
    card_cy = int(layout.cy + bob)
    cy0 = max(top_spec_y + max_bh // 2 + layout.s(26), card_cy - card_h // 2)
    cy1 = cy0 + card_h

    glow_bd = mix_rgb(pal.border, pal.accent, 0.45 + 0.50 * audio_level)
    draw.rounded_rectangle(
        [layout.x0, cy0, layout.x1, cy1],
        radius=28,
        fill=pal.surface,
        outline=glow_bd,
        width=3,
    )
    ty = cy0 + layout.s(38)
    for ln in q_lines:
        draw.text((layout.cx, ty), ln, font=font_q, fill=pal.text_primary, anchor="ma")
        ty += lh
    if sub_lines:
        ty += layout.s(18)
        for ln in sub_lines:
            draw.text((layout.cx, ty), ln, font=font_sub, fill=pal.text_secondary, anchor="ma")
            ty += layout.s(38)

    sheen_p = ((t_s * 0.45) % 2.4) / 0.85
    if sheen_p < 1.0:
        _draw_sheen_sweep(img, (layout.x0, cy0, layout.x1, cy1), sheen_p, pal, intensity=0.11)

    # Bottom mirrored stereo spectrum
    bot_spec_y = min(layout.y1 - max_bh // 2 - 12, cy1 + layout.s(92 if layout.is_vertical else 70))
    _draw_stereo_spectrum(draw, layout.cx, bot_spec_y, spec_w, max_bh, bar_count, t_s, audio_level, pal, clamp01(enter), phase_offset=1.7)


# ---------------------------------------------------------------------------
# 8. FRAME CROP DEMO (real animated 16:9 -> 9:16 morph!)
# ---------------------------------------------------------------------------

def _render_frame_crop_demo(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    scene: SceneSpec,
    layout: _Layout,
    pal: _Palette,
    t_s: float,
    dur_s: float,
    audio_level: float,
    app_truth: AppTruth | None,
) -> None:
    y = _draw_header_block(
        draw, scene, layout, pal, t_s, kicker="REENCUADRE 16:9 → 9:16",
        audio_level=audio_level, title_max_lines=2, title_size=50 if layout.is_vertical else 44,
    )

    # Morph animation: hold 16:9 -> smoothly crop into 9:16 -> hold -> gentle breathe
    hold_in = 0.55
    morph_dur = max(1.1, min(2.0, dur_s * 0.44))
    morph_p = ease_in_out_sine(clamp01((t_s - hold_in) / morph_dur))

    avail_y0 = y + layout.s(26)
    avail_y1 = layout.y1 - layout.s(24)
    avail_h = avail_y1 - avail_y0

    # Stage 16:9 canvas fits comfortably in width
    stage_w = min(layout.cw, layout.s(920 if layout.is_vertical else 980))
    stage_h = int(stage_w * 9 / 16)
    max_stage_h = int(avail_h * (0.62 if layout.is_vertical else 0.72))
    if stage_h > max_stage_h:
        stage_h = max_stage_h
        stage_w = int(stage_h * 16 / 9)

    sx0 = layout.cx - stage_w // 2
    sy0 = avail_y0 + (avail_h - layout.s(130) - stage_h) // 2
    sx1 = sx0 + stage_w
    sy1 = sy0 + stage_h

    # Inner crop box morphs from full 16:9 width down to true 9:16 vertical slice
    target_crop_w = max(80, int(stage_h * 9 / 16))
    cur_crop_w = int(stage_w + (target_crop_w - stage_w) * morph_p)
    cx0 = layout.cx - cur_crop_w // 2
    cx1 = layout.cx + cur_crop_w // 2

    # Base stylized video preview frame (always drawn behind masks)
    vid_bg = (18, 22, 34) if not pal.is_light else (30, 41, 59)
    draw.rounded_rectangle([sx0, sy0, sx1, sy1], radius=18, fill=vid_bg, outline=pal.border, width=2)

    # Stylized horizon, sun/glow, mountain silhouettes & center subject inside video
    grad_mid = mix_rgb(vid_bg, pal.accent, 0.28)
    draw.rectangle([sx0 + 4, sy0 + int(stage_h * 0.56), sx1 - 4, sy1 - 4], fill=mix_rgb(vid_bg, (10, 14, 24), 0.5))
    draw.ellipse(
        [layout.cx - stage_h // 6, sy0 + stage_h // 5, layout.cx + stage_h // 6, sy0 + stage_h // 5 + stage_h // 3],
        fill=grad_mid,
    )
    # Stylized landscape ridges
    draw.polygon(
        [(sx0 + 8, sy1 - 8), (sx0 + int(stage_w * 0.22), sy0 + int(stage_h * 0.42)), (sx0 + int(stage_w * 0.45), sy1 - 8)],
        fill=mix_rgb(vid_bg, pal.secondary, 0.16),
    )
    draw.polygon(
        [(sx0 + int(stage_w * 0.52), sy1 - 8), (sx0 + int(stage_w * 0.78), sy0 + int(stage_h * 0.36)), (sx1 - 8, sy1 - 8)],
        fill=mix_rgb(vid_bg, pal.accent, 0.14),
    )
    # Central subject silhouette (represents focused creator / gameplay hero)
    sub_r = max(18, stage_h // 11)
    head_cy = sy0 + int(stage_h * 0.42)
    draw.ellipse([layout.cx - sub_r, head_cy - sub_r, layout.cx + sub_r, head_cy + sub_r], fill=(241, 245, 249))
    draw.rounded_rectangle(
        [layout.cx - sub_r * 1.9, head_cy + sub_r + 8, layout.cx + sub_r * 1.9, sy1 - 12],
        radius=sub_r,
        fill=(226, 232, 240),
    )

    # Dimmed side letterbox overlays showing cropped-out 16:9 regions
    if morph_p > 0.02:
        dim_alpha = int(175 * morph_p)
        mask_layer = Image.new("RGBA", (stage_w, stage_h), (0, 0, 0, 0))
        md = ImageDraw.Draw(mask_layer)
        lw = max(0, cx0 - sx0)
        if lw > 2:
            md.rectangle([0, 0, lw, stage_h], fill=(8, 10, 16, dim_alpha))
            md.rectangle([cx1 - sx0, 0, stage_w, stage_h], fill=(8, 10, 16, dim_alpha))
        img.paste(mask_layer, (sx0, sy0), mask_layer)

    # Rule-of-thirds guides inside active crop box
    guide_col = mix_rgb((148, 163, 184), pal.accent, 0.5 * morph_p)
    for frac in (1 / 3, 2 / 3):
        gx = int(cx0 + (cx1 - cx0) * frac)
        gy = int(sy0 + stage_h * frac)
        draw.line([gx, sy0 + 6, gx, sy1 - 6], fill=guide_col, width=1)
        draw.line([cx0 + 6, gy, cx1 - 6, gy], fill=guide_col, width=1)

    # Illuminated vertical 9:16 crop border + viewfinder corner brackets
    bd_col = mix_rgb((226, 232, 240), pal.accent, 0.35 + 0.65 * morph_p)
    draw.rounded_rectangle([cx0, sy0, cx1, sy1], radius=12, outline=bd_col, width=4)

    bracket = layout.s(26)
    bw = 6
    for (bx, by, sx_dir, sy_dir) in (
        (cx0, sy0, 1, 1),
        (cx1, sy0, -1, 1),
        (cx0, sy1, 1, -1),
        (cx1, sy1, -1, -1),
    ):
        draw.line([bx, by, bx + sx_dir * bracket, by], fill=pal.accent, width=bw)
        draw.line([bx, by, bx, by + sy_dir * bracket], fill=pal.accent, width=bw)

    # Animated ratio pills & timeline indicator below canvas
    info_y = sy1 + layout.s(36)
    pill_h = layout.s(54)
    font_pill = get_font("mono", layout.s(24))
    w_src = "16:9  (1920×1080)" if layout.is_vertical else "16:9"
    w_dst = "9:16  (1080×1920)" if layout.is_vertical else "9:16"
    active_txt = f"{w_src}  →  {w_dst}" if morph_p > 0.35 else w_src
    pw = int(_text_width(font_pill, active_txt) + layout.s(64))
    draw.rounded_rectangle(
        [layout.cx - pw // 2, info_y, layout.cx + pw // 2, info_y + pill_h],
        radius=pill_h // 2,
        fill=mix_rgb(pal.surface, pal.accent, 0.14 * morph_p),
        outline=mix_rgb(pal.border, pal.accent, 0.55 + 0.3 * audio_level),
        width=2,
    )
    draw.text((layout.cx, info_y + pill_h // 2), active_txt, font=font_pill, fill=pal.accent if morph_p > 0.5 else pal.text_primary, anchor="mm")

    # Platform chips
    tag_y = info_y + pill_h + layout.s(24)
    if tag_y + layout.s(42) <= layout.y1:
        font_chip = get_font("mono", layout.s(19))
        chips = ["SHORTS", "TIKTOK", "REELS"]
        chip_gap = layout.s(16)
        chip_ws = [int(_text_width(font_chip, c) + layout.s(36)) for c in chips]
        total_cw = sum(chip_ws) + chip_gap * (len(chips) - 1)
        x_cur = layout.cx - total_cw // 2
        for c_txt, cw_i in zip(chips, chip_ws):
            cp = ease_out_cubic(clamp01((morph_p - 0.35) / 0.5))
            draw.rounded_rectangle(
                [x_cur, tag_y, x_cur + cw_i, tag_y + layout.s(38)],
                radius=layout.s(19),
                fill=mix_rgb(pal.surface, pal.accent, 0.12 * cp),
                outline=mix_rgb(pal.border, pal.accent, 0.65 * cp),
                width=2,
            )
            draw.text((x_cur + cw_i // 2, tag_y + layout.s(19)), c_txt, font=font_chip, fill=mix_rgb(pal.text_muted, pal.accent, cp), anchor="mm")
            x_cur += cw_i + chip_gap


# ---------------------------------------------------------------------------
# 9. APP SHOWCASE (real PNG screenshot inside mockup or code_snippets fallback)
# ---------------------------------------------------------------------------

def _find_authentic_screenshot(app_key: str, app_truth: AppTruth | None, screenshots_dir: Path | None) -> Path | None:
    if app_truth and app_truth.screenshots:
        for s in app_truth.screenshots:
            p = Path(s)
            if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg"}:
                return p
    if screenshots_dir is not None:
        folder = screenshots_dir / app_key
        if folder.is_dir():
            files = sorted(
                p for p in folder.iterdir()
                if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg"}
            )
            if files:
                return files[0]
    return None


def _render_app_showcase(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    scene: SceneSpec,
    layout: _Layout,
    pal: _Palette,
    t_s: float,
    dur_s: float,
    audio_level: float,
    app_truth: AppTruth | None,
    screenshot_img: Image.Image | None,
) -> None:
    kicker = "CAPTURA REAL" if screenshot_img is not None else "ARQUITECTURA REAL"
    y = _draw_header_block(
        draw, scene, layout, pal, t_s, kicker=kicker,
        audio_level=audio_level, title_max_lines=2, title_size=48 if layout.is_vertical else 42,
    )

    enter = ease_out_back(t_s / 0.45, overshoot=1.08)
    bob = int(float_bob(t_s, amplitude=4.0, freq=1.6))
    frame_y0 = y + layout.s(18) + int((1.0 - enter) * 26) + bob
    frame_y1 = min(layout.y1 - layout.s(14), frame_y0 + (layout.y1 - y - layout.s(36)))
    frame_w = layout.cw
    frame_h = frame_y1 - frame_y0

    if screenshot_img is not None:
        tb_h = layout.s(50)
        bd_col = mix_rgb(pal.border, pal.accent, 0.35 + 0.35 * audio_level)
        draw.rounded_rectangle([layout.x0, frame_y0, layout.x1, frame_y1], radius=22, fill=pal.surface, outline=bd_col, width=3)
        draw.rounded_rectangle([layout.x0, frame_y0, layout.x1, frame_y0 + tb_h], radius=22, fill=pal.surface_alt)
        draw.rectangle([layout.x0 + 2, frame_y0 + tb_h - 18, layout.x1 - 2, frame_y0 + tb_h], fill=pal.surface_alt)
        draw.line([layout.x0, frame_y0 + tb_h, layout.x1, frame_y0 + tb_h], fill=pal.border, width=2)
        _draw_window_controls(draw, layout.x0, frame_y0 + tb_h // 2, layout)

        font_tb = get_font("mono", layout.s(18))
        title_lbl = f"{app_truth.name} v{app_truth.version}" if app_truth else scene.app_key
        draw.text((layout.cx, frame_y0 + tb_h // 2), title_lbl, font=font_tb, fill=pal.text_secondary, anchor="mm")

        pad = layout.s(14)
        ix0, iy0 = layout.x0 + pad, frame_y0 + tb_h + pad
        iw = max(100, frame_w - pad * 2)
        ih = max(100, frame_h - tb_h - pad * 2 - layout.s(42))

        zoom = subtle_zoom(t_s, dur_s, amount=0.075)
        sw, sh = screenshot_img.size
        target_ratio = iw / max(1.0, ih)
        src_ratio = sw / max(1.0, sh)
        if src_ratio > target_ratio:
            base_h = sh
            base_w = int(sh * target_ratio)
        else:
            base_w = sw
            base_h = int(sw / max(0.01, target_ratio))
        crop_w = max(16, int(base_w / zoom))
        crop_h = max(16, int(base_h / zoom))
        cx, cy = sw // 2, sh // 2
        cropped = screenshot_img.crop((cx - crop_w // 2, cy - crop_h // 2, cx + crop_w // 2, cy + crop_h // 2))
        resized = cropped.resize((iw, ih), resample=Image.Resampling.BILINEAR)
        img.paste(resized, (ix0, iy0))
        draw.rectangle([ix0, iy0, ix0 + iw, iy0 + ih], outline=pal.border, width=2)

        # Floating badge over bottom-right corner of screenshot
        b_txt = "UI REAL"
        font_b = get_font("mono", layout.s(17))
        bw = int(_text_width(font_b, b_txt) + layout.s(30))
        bh = layout.s(34)
        bx0 = ix0 + iw - bw - layout.s(14)
        by0 = iy0 + ih - bh - layout.s(14)
        draw.rounded_rectangle([bx0, by0, bx0 + bw, by0 + bh], radius=bh // 2, fill=pal.accent)
        draw.text((bx0 + bw // 2, by0 + bh // 2), b_txt, font=font_b, fill=text_on_color(pal.accent), anchor="mm")

        font_cap = get_font("mono", layout.s(19))
        cap = f"{app_truth.name if app_truth else scene.app_key} · Captura auténtica"
        draw.text((layout.cx, iy0 + ih + layout.s(20)), cap, font=font_cap, fill=pal.text_muted, anchor="mm")
        return

    # Fallback: real code_snippets from AppTruth inside sleek dark-slate editor frame
    draw.rounded_rectangle(
        [layout.x0, frame_y0, layout.x1, frame_y1],
        radius=22,
        fill=pal.terminal_bg,
        outline=mix_rgb(pal.terminal_border, pal.accent, 0.25 + 0.25 * audio_level),
        width=2,
    )
    tb_h = layout.s(54)
    draw.rounded_rectangle([layout.x0, frame_y0, layout.x1, frame_y0 + tb_h], radius=22, fill=pal.terminal_bar)
    draw.rectangle([layout.x0 + 2, frame_y0 + tb_h - 20, layout.x1 - 2, frame_y0 + tb_h], fill=pal.terminal_bar)
    draw.line([layout.x0, frame_y0 + tb_h, layout.x1, frame_y0 + tb_h], fill=pal.terminal_border, width=2)
    _draw_window_controls(draw, layout.x0, frame_y0 + tb_h // 2, layout)

    font_tb = get_font("mono", layout.s(19))
    header_lbl = (
        f"{app_truth.name} v{app_truth.version}  ·  source"
        if app_truth
        else f"{scene.app_key}  ·  architecture"
    )
    draw.text((layout.x0 + layout.s(110), frame_y0 + tb_h // 2), header_lbl, font=font_tb, fill=pal.terminal_muted, anchor="lm")
    draw.text((layout.x1 - layout.s(26), frame_y0 + tb_h // 2), "VERIFIED", font=font_tb, fill=pal.terminal_prompt, anchor="rm")

    snippets = list(app_truth.code_snippets) if (app_truth and app_truth.code_snippets) else list(scene.terminal_lines)
    if not snippets:
        snippets = [
            f"// {scene.app_key} — Rust + iced 0.13",
            "// Ejecución local sin subir datos",
        ]

    font_code = get_font("mono", layout.s(25 if layout.is_vertical else 22))
    pad = layout.s(30)
    gutter_w = layout.s(54)
    code_x = layout.x0 + pad + gutter_w
    code_w = (layout.x1 - pad) - code_x
    lh = int(layout.s(25 if layout.is_vertical else 22) * 1.62)
    max_rows = max(3, (frame_y1 - (frame_y0 + tb_h) - pad * 2) // lh)
    rows = _wrap_preserve_lines(snippets, font_code, code_w, max_rows)

    cur_y = frame_y0 + tb_h + pad
    for i, row in enumerate(rows):
        rp = ease_out_cubic((t_s - 0.10 - i * 0.15) / 0.36)
        if rp <= 0.02:
            continue
        dy = int((1.0 - rp) * 14)
        stripped = row.lstrip()
        if stripped.startswith("//"):
            col = mix_rgb(pal.terminal_bg, pal.terminal_muted, rp)
        elif "=" in row or "HKCU" in row:
            col = mix_rgb(pal.terminal_bg, pal.terminal_prompt, rp)
        else:
            col = mix_rgb(pal.terminal_bg, pal.terminal_text, rp)

        if 0.05 < rp < 0.98:
            draw.rectangle(
                [layout.x0 + 8, cur_y + dy - 4, layout.x1 - 8, cur_y + dy + lh - 8],
                fill=mix_rgb(pal.terminal_bg, pal.terminal_prompt, 0.12),
            )
        draw.text((layout.x0 + pad, cur_y + dy), f"{i + 1:02d}", font=font_code, fill=mix_rgb(pal.terminal_bg, pal.terminal_muted, rp * 0.7))
        draw.text((code_x, cur_y + dy), row, font=font_code, fill=col)
        cur_y += lh


# ---------------------------------------------------------------------------
# 10. APP DEMO VIDEO (real MP4 embedded inside floating mockup via FFmpeg pipe)
# ---------------------------------------------------------------------------

def _find_demo_video(app_key: str, demos_dir: Path | None) -> Path | None:
    if demos_dir is None:
        return None
    folder = demos_dir / app_key
    if not folder.is_dir():
        return None
    files = sorted(
        p for p in folder.iterdir()
        if p.is_file() and p.suffix.lower() in {".mp4", ".mkv", ".mov", ".webm"} and p.stat().st_size > 1024
    )
    return files[0] if files else None


def _probe_video_dimensions(path: Path) -> tuple[int, int] | None:
    cmd = [
        "ffprobe", "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height",
        "-of", "csv=p=0:s=x",
        str(path),
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
        if res.returncode != 0:
            return None
        parts = res.stdout.strip().splitlines()[0].split("x")
        if len(parts) == 2:
            w, h = int(parts[0]), int(parts[1])
            if w > 0 and h > 0:
                return w, h
    except Exception:
        return None
    return None


def _compute_demo_inner_size(layout: _Layout, src_dims: tuple[int, int] | None) -> tuple[int, int]:
    """Compute even-pixel inner frame dimensions that preserve the real demo aspect ratio cleanly."""
    # Reserve space for header block + mockup chrome + bottom caption
    tb_h = layout.s(54)
    max_w = layout.cw - layout.s(28)
    max_h = max(200, layout.ch - layout.s(250) - tb_h)
    src_ratio = (src_dims[0] / max(1.0, src_dims[1])) if src_dims else (16.0 / 9.0)

    if max_w / max(1.0, max_h) > src_ratio:
        ih = max_h
        iw = int(ih * src_ratio)
    else:
        iw = max_w
        ih = int(iw / max(0.05, src_ratio))

    # Even dimensions for clean video scaling
    iw = max(120, iw - (iw % 2))
    ih = max(120, ih - (ih % 2))
    return iw, ih


def _open_demo_pipe(demo_path: Path, iw: int, ih: int, fps: int, n_frames: int) -> subprocess.Popen[bytes] | None:
    vf = (
        f"fps={fps},"
        f"scale={iw}:{ih}:force_original_aspect_ratio=decrease,"
        f"pad={iw}:{ih}:(ow-iw)/2:(oh-ih)/2:color=0x0f172a"
    )
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-stream_loop", "-1",
        "-i", str(demo_path),
        "-an",
        "-vf", vf,
        "-frames:v", str(n_frames),
        "-f", "rawvideo",
        "-pix_fmt", "rgb24",
        "-",
    ]
    try:
        return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except Exception as exc:
        logger.warning("Could not open demo video pipe for %s: %s", demo_path, exc)
        return None


def _render_app_demo_video(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    scene: SceneSpec,
    layout: _Layout,
    pal: _Palette,
    t_s: float,
    dur_s: float,
    audio_level: float,
    app_truth: AppTruth | None,
    demo_frame: Image.Image | None,
    inner_size: tuple[int, int],
) -> None:
    y = _draw_header_block(
        draw, scene, layout, pal, t_s, kicker="DEMO REAL",
        audio_level=audio_level, title_max_lines=2, title_size=48 if layout.is_vertical else 42,
    )

    iw, ih = inner_size
    pad = layout.s(14)
    tb_h = layout.s(54)
    cap_h = layout.s(42)
    win_w = iw + pad * 2
    win_h = tb_h + ih + pad * 2 + cap_h

    enter = ease_out_back(t_s / 0.45, overshoot=1.10)
    bob = int(float_bob(t_s, amplitude=4.0, freq=1.65))
    avail_h = layout.y1 - y - layout.s(16)
    wx0 = layout.cx - win_w // 2
    wx1 = wx0 + win_w
    wy0 = y + max(layout.s(12), (avail_h - win_h) // 2) + int((1.0 - enter) * 28) + bob
    wy1 = wy0 + win_h

    # Audio-reactive pulsing glow border around the floating demo frame
    glow_spread = 4 + int(round(audio_level * 6))
    draw.rounded_rectangle(
        [wx0 - glow_spread, wy0 - glow_spread, wx1 + glow_spread, wy1 + glow_spread],
        radius=26 + glow_spread,
        outline=mix_rgb(pal.bg_mid, pal.accent, 0.35 + 0.55 * audio_level),
        width=3,
    )
    draw.rounded_rectangle(
        [wx0, wy0, wx1, wy1],
        radius=24,
        fill=pal.surface,
        outline=mix_rgb(pal.border, pal.accent, 0.60 + 0.35 * audio_level),
        width=3,
    )

    # Mockup title bar
    draw.rounded_rectangle([wx0, wy0, wx1, wy0 + tb_h], radius=24, fill=pal.surface_alt)
    draw.rectangle([wx0 + 2, wy0 + tb_h - 18, wx1 - 2, wy0 + tb_h], fill=pal.surface_alt)
    draw.line([wx0, wy0 + tb_h, wx1, wy0 + tb_h], fill=pal.border, width=2)
    _draw_window_controls(draw, wx0, wy0 + tb_h // 2, layout)

    font_tb = get_font("mono", layout.s(19))
    title_lbl = f"{app_truth.name} v{app_truth.version}" if app_truth else scene.app_key
    draw.text((layout.cx, wy0 + tb_h // 2), title_lbl, font=font_tb, fill=pal.text_primary, anchor="mm")

    # Pulsing "DEMO REAL" pill badge on right of title bar
    pulse = 0.5 + 0.5 * math.sin(t_s * 5.6)
    badge_txt = "DEMO REAL"
    font_b = get_font("mono", layout.s(16))
    bw = int(_text_width(font_b, badge_txt) + layout.s(42))
    bh = layout.s(30)
    bx1 = wx1 - layout.s(18)
    bx0 = bx1 - bw
    by0 = wy0 + (tb_h - bh) // 2
    draw.rounded_rectangle(
        [bx0, by0, bx1, by0 + bh],
        radius=bh // 2,
        fill=mix_rgb(pal.surface, pal.danger, 0.16 + 0.14 * pulse),
        outline=mix_rgb(pal.border, pal.danger, 0.72 + 0.25 * pulse),
        width=2,
    )
    dr = layout.s(4)
    dcx = bx0 + layout.s(14) + dr
    dcy = by0 + bh // 2
    draw.ellipse([dcx - dr, dcy - dr, dcx + dr, dcy + dr], fill=mix_rgb(pal.danger, _WHITE, 0.35 * pulse))
    draw.text((dcx + dr + 8, dcy), badge_txt, font=font_b, fill=pal.danger, anchor="lm")

    # Paste live decoded MP4 frame
    ix0 = wx0 + pad
    iy0 = wy0 + tb_h + pad
    if demo_frame is not None:
        img.paste(demo_frame, (ix0, iy0))
    else:
        draw.rectangle([ix0, iy0, ix0 + iw, iy0 + ih], fill=(15, 23, 42))
    draw.rectangle([ix0, iy0, ix0 + iw, iy0 + ih], outline=pal.border, width=2)

    # Bottom caption strip
    font_cap = get_font("mono", layout.s(18))
    cap = f"Grabación real · {app_truth.name if app_truth else scene.app_key} · Local"
    draw.text((layout.cx, iy0 + ih + cap_h // 2 + 4), cap, font=font_cap, fill=pal.text_muted, anchor="mm")

    # Subtle diagonal specular sheen on frame intro
    sheen_p = (t_s - 0.30) / 0.85
    if 0.0 < sheen_p < 1.0:
        _draw_sheen_sweep(img, (ix0, iy0, ix0 + iw, iy0 + ih), sheen_p, pal, intensity=0.11)


# ---------------------------------------------------------------------------
# 11. CTA CARD (refined, professional, soft radial ripples)
# ---------------------------------------------------------------------------

def _render_cta_card(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    scene: SceneSpec,
    layout: _Layout,
    pal: _Palette,
    t_s: float,
    dur_s: float,
    audio_level: float,
    app_truth: AppTruth | None,
) -> None:
    # Soft concentric radial ripples behind card
    for k in range(3):
        phase = ((t_s * 0.42) + k / 3.0) % 1.0
        rr = int(layout.s(260) + phase * layout.s(360))
        alpha_f = (1.0 - phase) * (0.28 + 0.14 * audio_level)
        rcol = mix_rgb(pal.bg_mid, pal.accent, alpha_f)
        draw.ellipse([layout.cx - rr, layout.cy - rr, layout.cx + rr, layout.cy + rr], outline=rcol, width=2)

    enter = ease_out_back(t_s / 0.48, overshoot=1.08)
    bob = int(float_bob(t_s, amplitude=3.5, freq=1.6))
    card_h = layout.s(710 if layout.is_vertical else 520)
    cy0 = max(layout.y0 + 16, layout.cy - card_h // 2) + int((1.0 - enter) * 30) + bob
    cy1 = min(layout.y1 - 16, cy0 + card_h)

    draw.rounded_rectangle(
        [layout.x0, cy0, layout.x1, cy1],
        radius=32,
        fill=pal.surface,
        outline=mix_rgb(pal.border, pal.accent, 0.55 + 0.25 * audio_level),
        width=3,
    )

    line_p = ease_out_cubic((t_s - 0.14) / 0.60)
    lw = int((layout.cw - 68) * line_p)
    if lw > 8:
        draw.rounded_rectangle(
            [layout.cx - lw // 2, cy0 + 4, layout.cx + lw // 2, cy0 + 12],
            radius=4,
            fill=pal.accent,
        )

    lic = app_truth.license if app_truth else "MIT"
    badge_txt = f"{lic}  ·  RUST  ·  OPEN SOURCE"
    font_badge = get_font("mono", layout.s(21))
    bw = int(_text_width(font_badge, badge_txt) + layout.s(54))
    bh = layout.s(50)
    by0 = cy0 + layout.s(62)
    draw.rounded_rectangle(
        [layout.cx - bw // 2, by0, layout.cx + bw // 2, by0 + bh],
        radius=bh // 2,
        fill=mix_rgb(pal.surface, pal.accent, 0.13),
        outline=mix_rgb(pal.border, pal.accent, 0.72),
        width=2,
    )
    draw.text((layout.cx, by0 + bh // 2), badge_txt, font=font_badge, fill=pal.accent, anchor="mm")

    font_h = get_font("bold", layout.s(62 if layout.is_vertical else 52))
    h_lines = wrap_text(scene.on_screen_title, font_h, layout.cw - 92, max_lines=3)
    hy = by0 + bh + layout.s(54)
    lh = int(layout.s(62 if layout.is_vertical else 52) * 1.18)
    for ln in h_lines:
        draw.text((layout.cx, hy), ln, font=font_h, fill=mix_rgb(pal.surface, pal.text_primary, clamp01(enter)), anchor="ma")
        hy += lh

    if app_truth and app_truth.github_url:
        repo_short = re.sub(r"^https?://", "", app_truth.github_url.strip().rstrip("/"))
    else:
        repo_short = f"github.com/NTMatias/{scene.app_key}"

    font_url = get_font("mono", layout.s(28 if layout.is_vertical else 25))
    while font_url.size > layout.s(18) and _text_width(font_url, repo_short) > layout.cw - 140:
        font_url = get_font("mono", font_url.size - 2)
    url_p = ease_out_cubic((t_s - 0.30) / 0.48)
    uw = int(_text_width(font_url, repo_short) + layout.s(76))
    uh = layout.s(78)
    uy0 = min(cy1 - uh - layout.s(58), hy + layout.s(46))
    draw.rounded_rectangle(
        [layout.cx - uw // 2, uy0, layout.cx + uw // 2, uy0 + uh],
        radius=uh // 2,
        fill=mix_rgb(pal.surface_alt, pal.accent, 0.94 * url_p),
        outline=mix_rgb(pal.border, pal.accent, url_p),
        width=2,
    )
    draw.text(
        (layout.cx, uy0 + uh // 2),
        repo_short,
        font=font_url,
        fill=text_on_color(pal.accent) if url_p > 0.5 else pal.text_primary,
        anchor="mm",
    )

    foot = scene.on_screen_bullets[0] if scene.on_screen_bullets else (app_truth.tagline if app_truth else "")
    if foot:
        font_foot = get_font("regular", layout.s(26))
        fl = wrap_text(foot, font_foot, layout.cw - 100, max_lines=1)
        if fl and uy0 + uh + layout.s(24) < cy1 - layout.s(14):
            draw.text((layout.cx, cy1 - layout.s(36)), fl[0], font=font_foot, fill=pal.text_secondary, anchor="mm")

    sheen_p = ((t_s - 0.65) % 2.8) / 0.90
    if t_s > 0.65 and sheen_p < 1.0:
        _draw_sheen_sweep(img, (layout.x0, cy0, layout.x1, cy1), sheen_p, pal, intensity=0.11)


# ---------------------------------------------------------------------------
# Caching & main render orchestration
# ---------------------------------------------------------------------------

def _file_sig(path: Path | None) -> dict[str, Any] | None:
    if path is None or not path.is_file():
        return None
    st = path.stat()
    return {"name": path.name, "path": str(path), "size": st.st_size, "mtime": round(st.st_mtime, 2)}


def _compute_cache_key(
    scene: SceneSpec,
    fmt: VideoFormat,
    duration_s: float,
    fps: int,
    total_scenes: int,
    global_progress_start: float,
    global_progress_end: float,
    visual_theme: str,
    seed: int,
    app_truth: AppTruth | None,
    screenshot_path: Path | None,
    demo_path: Path | None,
    voice_wav_path: Path | None,
) -> str:
    payload: dict[str, Any] = {
        "version": CACHE_SCHEMA_VERSION,
        "renderer_version": RENDERER_VERSION,
        "visual_theme": visual_theme,
        "visual_type": scene.visual_type,
        "seed": seed,
        "format": fmt.value,
        "w": fmt.width,
        "h": fmt.height,
        "fps": fps,
        "duration_s": round(duration_s, 3),
        "total_scenes": total_scenes,
        "gp0": round(global_progress_start, 3),
        "gp1": round(global_progress_end, 3),
        "scene": scene.model_dump(),
        "app": {
            "name": app_truth.name,
            "version": app_truth.version,
            "license": app_truth.license,
            "github_url": app_truth.github_url,
            "tagline": app_truth.tagline,
            "code_snippets": app_truth.code_snippets,
        } if app_truth else None,
        "screenshot": _file_sig(screenshot_path),
        "demo": _file_sig(demo_path),
        "voice_wav": _file_sig(voice_wav_path),
    }
    return sha256_json(payload)


def render_scene_clip(
    scene: SceneSpec,
    fmt: VideoFormat,
    duration_s: float,
    fps: int = 30,
    cache_dir: Path | None = None,
    app_truth: AppTruth | None = None,
    screenshots_dir: Path | None = None,
    total_scenes: int = 1,
    global_progress_start: float = 0.0,
    global_progress_end: float = 1.0,
    output_path: Path | None = None,
    force_rerender: bool = False,
    visual_theme: str = "cyber_emerald",
    voice_wav_path: str | Path | None = None,
    demos_dir: Path | None = None,
    seed: int = 0,
) -> VisualAsset:
    """Render a single animated 30 FPS MP4 clip via Pillow+numpy piped to FFmpeg."""
    dur_s = max(0.5, float(duration_s))
    n_frames = max(1, int(round(dur_s * fps)))
    actual_dur = n_frames / float(fps)

    # Resolve real media assets (demo video takes priority for app_demo_video, else screenshot fallback)
    demo_path: Path | None = None
    screenshot_path: Path | None = None
    effective_vt = scene.visual_type

    if scene.visual_type == "app_demo_video":
        demo_path = _find_demo_video(scene.app_key, demos_dir)
        if demo_path is None:
            effective_vt = "app_showcase"
            screenshot_path = _find_authentic_screenshot(scene.app_key, app_truth, screenshots_dir)
    elif scene.visual_type == "app_showcase":
        screenshot_path = _find_authentic_screenshot(scene.app_key, app_truth, screenshots_dir)

    used_authentic = (demo_path is not None) or (screenshot_path is not None)
    voice_path_obj = Path(voice_wav_path) if voice_wav_path else None

    cache_file: Path | None = None
    if cache_dir is not None:
        vcache = cache_dir / "visuals"
        vcache.mkdir(parents=True, exist_ok=True)
        key = _compute_cache_key(
            scene=scene,
            fmt=fmt,
            duration_s=actual_dur,
            fps=fps,
            total_scenes=total_scenes,
            global_progress_start=global_progress_start,
            global_progress_end=global_progress_end,
            visual_theme=visual_theme,
            seed=seed,
            app_truth=app_truth,
            screenshot_path=screenshot_path,
            demo_path=demo_path,
            voice_wav_path=voice_path_obj,
        )
        cache_file = vcache / f"{key}.mp4"
        if not force_rerender and cache_file.is_file() and cache_file.stat().st_size > 10_000:
            dest = cache_file
            if output_path is not None and output_path.resolve() != cache_file.resolve():
                output_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(cache_file, output_path)
                dest = output_path
            logger.info("Visual cache HIT (v2): %s [%s/%s] (%s)", scene.scene_id, visual_theme, scene.visual_type, dest.name)
            return VisualAsset(
                scene_index=scene.index,
                scene_id=scene.scene_id,
                video_path=str(dest),
                width=fmt.width,
                height=fmt.height,
                fps=fps,
                duration_s=round(actual_dur, 3),
                visual_type=scene.visual_type,
                used_authentic_screenshot=used_authentic,
                cached=True,
            )

    target_file = cache_file if cache_file is not None else (
        output_path if output_path is not None else Path(f"{scene.scene_id}.mp4")
    )
    target_file.parent.mkdir(parents=True, exist_ok=True)
    tmp_file = target_file.with_suffix(".tmp.mp4")

    theme = get_theme(visual_theme)
    pal = _build_palette(theme)
    bg_renderer = BackgroundRenderer(fmt.width, fmt.height, theme, seed=seed)
    layout = _Layout(fmt)
    app_name = app_truth.name if app_truth else scene.app_key.capitalize()

    # Real voice RMS envelope for live audio-reactive motion
    audio_env = extract_audio_envelope(voice_path_obj, fps=fps, n_frames=n_frames)

    screenshot_img: Image.Image | None = None
    if effective_vt == "app_showcase" and screenshot_path is not None:
        try:
            screenshot_img = Image.open(screenshot_path).convert("RGB")
        except Exception as exc:
            logger.warning("Failed to open screenshot %s: %s", screenshot_path, exc)
            screenshot_img = None
            used_authentic = False

    # Prepare streaming demo video reader if applicable
    demo_proc: subprocess.Popen[bytes] | None = None
    demo_inner_size = (0, 0)
    demo_frame_bytes = 0
    last_demo_frame: Image.Image | None = None
    if effective_vt == "app_demo_video" and demo_path is not None:
        src_dims = _probe_video_dimensions(demo_path)
        demo_inner_size = _compute_demo_inner_size(layout, src_dims)
        demo_frame_bytes = demo_inner_size[0] * demo_inner_size[1] * 3
        demo_proc = _open_demo_pipe(demo_path, demo_inner_size[0], demo_inner_size[1], fps, n_frames)
        if demo_proc is None:
            effective_vt = "app_showcase"
            screenshot_path = _find_authentic_screenshot(scene.app_key, app_truth, screenshots_dir)
            if screenshot_path is not None:
                try:
                    screenshot_img = Image.open(screenshot_path).convert("RGB")
                except Exception:
                    screenshot_img = None
            used_authentic = screenshot_img is not None

    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo",
        "-pix_fmt", "rgb24",
        "-s", f"{fmt.width}x{fmt.height}",
        "-r", str(fps),
        "-i", "-",
        "-an",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "18",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(tmp_file),
    ]

    logger.info(
        "Rendering scene %s [%s/%s] theme=%s %dx%d @ %dfps (%.2fs, %d frames)",
        scene.scene_id, scene.visual_type, effective_vt, visual_theme,
        fmt.width, fmt.height, fps, actual_dur, n_frames,
    )

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        for i in range(n_frames):
            t_s = i / float(fps)
            frac = i / max(1.0, n_frames - 1.0)
            gp = global_progress_start + (global_progress_end - global_progress_start) * frac
            audio_level = audio_env[i] if i < len(audio_env) else 0.0

            img = bg_renderer.render_frame(t_s, audio_level=audio_level)
            if img.mode != "RGB":
                img = img.convert("RGB")
            draw = ImageDraw.Draw(img)

            _draw_chrome(draw, layout, pal, app_name, scene.index + 1, total_scenes, gp, audio_level)

            if effective_vt == "hook_kinetic":
                _render_hook_kinetic(img, draw, scene, layout, pal, t_s, actual_dur, audio_level, app_truth)
            elif effective_vt == "comparison_split":
                _render_comparison_split(img, draw, scene, layout, pal, t_s, actual_dur, audio_level, app_truth)
            elif effective_vt == "terminal_demo":
                _render_terminal_demo(img, draw, scene, layout, pal, t_s, actual_dur, audio_level, app_truth)
            elif effective_vt == "metric_highlight":
                _render_metric_highlight(img, draw, scene, layout, pal, t_s, actual_dur, audio_level, app_truth)
            elif effective_vt == "step_cascade":
                _render_step_cascade(img, draw, scene, layout, pal, t_s, actual_dur, audio_level, app_truth)
            elif effective_vt == "feature_grid":
                _render_feature_grid(img, draw, scene, layout, pal, t_s, actual_dur, audio_level, app_truth)
            elif effective_vt == "waveform_callout":
                _render_waveform_callout(img, draw, scene, layout, pal, t_s, actual_dur, audio_level, app_truth)
            elif effective_vt == "frame_crop_demo":
                _render_frame_crop_demo(img, draw, scene, layout, pal, t_s, actual_dur, audio_level, app_truth)
            elif effective_vt == "app_showcase":
                _render_app_showcase(img, draw, scene, layout, pal, t_s, actual_dur, audio_level, app_truth, screenshot_img)
            elif effective_vt == "app_demo_video":
                cur_demo_frame = last_demo_frame
                if demo_proc is not None and demo_proc.stdout is not None:
                    raw = demo_proc.stdout.read(demo_frame_bytes)
                    if len(raw) == demo_frame_bytes:
                        cur_demo_frame = Image.frombytes("RGB", demo_inner_size, raw)
                        last_demo_frame = cur_demo_frame
                _render_app_demo_video(
                    img, draw, scene, layout, pal, t_s, actual_dur, audio_level,
                    app_truth, cur_demo_frame, demo_inner_size,
                )
            elif effective_vt == "cta_card":
                _render_cta_card(img, draw, scene, layout, pal, t_s, actual_dur, audio_level, app_truth)
            else:
                _render_feature_grid(img, draw, scene, layout, pal, t_s, actual_dur, audio_level, app_truth)

            proc.stdin.write(img.tobytes())

        proc.stdin.close()
        stderr_out = proc.stderr.read().decode("utf-8", errors="ignore") if proc.stderr else ""
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f"FFmpeg failed encoding scene {scene.scene_id} (code {rc}): {stderr_out.strip()}")
    except Exception:
        try:
            if proc.stdin and not proc.stdin.closed:
                proc.stdin.close()
        except Exception:
            pass
        proc.kill()
        proc.wait()
        if tmp_file.exists():
            tmp_file.unlink(missing_ok=True)
        raise
    finally:
        if demo_proc is not None:
            try:
                if demo_proc.stdout:
                    demo_proc.stdout.close()
                if demo_proc.stderr:
                    demo_proc.stderr.close()
            except Exception:
                pass
            if demo_proc.poll() is None:
                demo_proc.kill()
            demo_proc.wait()

    tmp_file.replace(target_file)

    dest = target_file
    if output_path is not None and output_path.resolve() != target_file.resolve():
        output_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target_file, output_path)
        dest = output_path

    return VisualAsset(
        scene_index=scene.index,
        scene_id=scene.scene_id,
        video_path=str(dest),
        width=fmt.width,
        height=fmt.height,
        fps=fps,
        duration_s=round(actual_dur, 3),
        visual_type=scene.visual_type,
        used_authentic_screenshot=used_authentic,
        cached=False,
    )


def render_storyboard_visuals(
    storyboard: Storyboard,
    voice_clips: list[VoiceClip],
    cfg: EngineConfig,
    truth_base: dict[str, AppTruth] | None = None,
    transition_duration_s: float | None = None,
    total_audio_duration_s: float | None = None,
    force_rerender: bool = False,
) -> list[VisualAsset]:
    """Render all scenes of a storyboard aligned with voice timings, theme, audio reactivity and xfade padding."""
    scenes = storyboard.scenes
    n = len(scenes)
    fps = cfg.fps
    t_dur = cfg.transition_duration_s if transition_duration_s is None else float(transition_duration_s)
    visual_theme = getattr(storyboard, "visual_theme", "cyber_emerald") or "cyber_emerald"

    clip_by_idx = {vc.scene_index: vc for vc in voice_clips}
    has_timeline = len(voice_clips) == n and all(vc.end_s > vc.start_s for vc in voice_clips)

    slot_durs: list[float] = []
    for i, sc in enumerate(scenes):
        vc = clip_by_idx.get(sc.index)
        if has_timeline and vc is not None:
            if i < n - 1:
                next_vc = clip_by_idx.get(scenes[i + 1].index)
                dur = (next_vc.start_s - vc.start_s) if (next_vc and next_vc.start_s > vc.start_s) else vc.duration_s
            else:
                if total_audio_duration_s is not None and total_audio_duration_s > vc.start_s:
                    dur = total_audio_duration_s - vc.start_s
                else:
                    dur = vc.duration_s
        elif vc is not None:
            dur = vc.duration_s
        else:
            dur = sc.estimated_duration_s
        slot_durs.append(max(1.0, float(dur)))

    total_slot = sum(slot_durs) or 1.0
    cum = 0.0
    assets: list[VisualAsset] = []

    for i, sc in enumerate(scenes):
        # Add trailing overlap duration on all clips except the last so xfade preserves audio duration
        render_dur = slot_durs[i] + (t_dur if i < n - 1 else 0.0)
        gp0 = cum / total_slot
        cum += slot_durs[i]
        gp1 = cum / total_slot

        vc = clip_by_idx.get(sc.index)
        voice_wav = vc.wav_path if vc is not None else None
        truth = truth_base.get(sc.app_key) if truth_base else None

        asset = render_scene_clip(
            scene=sc,
            fmt=storyboard.format,
            duration_s=render_dur,
            fps=fps,
            cache_dir=cfg.cache_dir,
            app_truth=truth,
            screenshots_dir=cfg.screenshots_dir,
            demos_dir=cfg.demos_dir,
            total_scenes=n,
            global_progress_start=gp0,
            global_progress_end=gp1,
            force_rerender=force_rerender,
            visual_theme=visual_theme,
            voice_wav_path=voice_wav,
            seed=i * 37 + len(storyboard.idea_id),
        )
        assets.append(asset)

    return assets
