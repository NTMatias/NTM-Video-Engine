from __future__ import annotations

import logging
import math
import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from core.cache import sha256_json
from core.config import EngineConfig
from core.models import SceneSpec, Storyboard, VideoFormat, VisualAsset, VoiceClip
from core.truth_base import AppTruth

logger = logging.getLogger("ntm_engine.visuals")

RENDERER_VERSION = "1.0.0"

# Dark studio palette
BG_RGB = (9, 9, 11)             # #09090B
SURFACE_RGB = (17, 17, 21)      # #111115
SURFACE_ALT_RGB = (24, 24, 29)  # #18181D
BORDER_RGB = (46, 46, 54)       # #2E2E36
TEXT_PRIMARY = (250, 250, 250)  # #FAFAFA
TEXT_SECONDARY = (161, 161, 170) # #A1A1AA
TEXT_MUTED = (113, 113, 122)    # #71717A
DANGER_RGB = (239, 68, 68)      # #EF4444
WARN_RGB = (245, 158, 11)       # #F59E0B
OK_RGB = (34, 197, 94)          # #22C55E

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


def clamp01(x: float) -> float:
    return 0.0 if x <= 0.0 else (1.0 if x >= 1.0 else x)


def ease_out_cubic(x: float) -> float:
    t = clamp01(x)
    inv = 1.0 - t
    return 1.0 - inv * inv * inv


def ease_in_out_sine(x: float) -> float:
    t = clamp01(x)
    return 0.5 - 0.5 * math.cos(math.pi * t)


def hex_to_rgb(hex_color: str, fallback: tuple[int, int, int] = (16, 185, 129)) -> tuple[int, int, int]:
    cleaned = (hex_color or "").strip().lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(c * 2 for c in cleaned)
    if len(cleaned) != 6:
        return fallback
    try:
        return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))
    except ValueError:
        return fallback


def mix_rgb(c1: tuple[int, int, int], c2: tuple[int, int, int], alpha: float) -> tuple[int, int, int]:
    a = clamp01(alpha)
    return (
        int(c1[0] * (1.0 - a) + c2[0] * a),
        int(c1[1] * (1.0 - a) + c2[1] * a),
        int(c1[2] * (1.0 - a) + c2[2] * a),
    )


def ensure_readable_accent(accent: tuple[int, int, int]) -> tuple[int, int, int]:
    """Keep dark-theme accent visible against #09090B."""
    lum = 0.2126 * accent[0] + 0.7152 * accent[1] + 0.0722 * accent[2]
    if lum < 75:
        return mix_rgb(accent, TEXT_PRIMARY, 0.55)
    return accent


def text_on_color(bg: tuple[int, int, int]) -> tuple[int, int, int]:
    lum = 0.2126 * bg[0] + 0.7152 * bg[1] + 0.0722 * bg[2]
    return BG_RGB if lum > 155 else TEXT_PRIMARY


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

        # Handle very long single token (e.g. URL, path, command flag)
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
            self.pad_x = 72
            self.top_bar_y = 66
            self.top_bar_h = 64
            self.content_top = 186
            # Leave subtitle margin_v (280) + 120px extra completely free
            self.bottom_safe = fmt.margin_v + 120
            self.grid_step = 72
            self.scale = 1.0
        elif self.is_horizontal:
            self.pad_x = 112
            self.top_bar_y = 40
            self.top_bar_h = 54
            self.content_top = 132
            self.bottom_safe = fmt.margin_v + 48
            self.grid_step = 80
            self.scale = 0.94
        else:
            self.pad_x = 76
            self.top_bar_y = 48
            self.top_bar_h = 56
            self.content_top = 140
            self.bottom_safe = fmt.margin_v + 56
            self.grid_step = 72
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


def _build_base_background(
    width: int,
    height: int,
    accent: tuple[int, int, int],
    secondary: tuple[int, int, int],
) -> np.ndarray:
    """Precompute matte-black canvas with soft ambient radial glows (quarter-res upscaled for speed)."""
    qw = max(64, width // 4)
    qh = max(64, height // 4)
    yy, xx = np.mgrid[0:qh, 0:qw].astype(np.float32)
    xn = xx / max(1.0, qw - 1)
    yn = yy / max(1.0, qh - 1)

    # Top-right / upper-center accent glow
    d1 = ((xn - 0.78) * 1.15) ** 2 + ((yn - 0.20) * 0.95) ** 2
    g1 = np.exp(-d1 * 5.2) * 0.22

    # Bottom-left subtle secondary glow (kept gentle behind safe zone)
    d2 = ((xn - 0.18) * 1.10) ** 2 + ((yn - 0.66) * 0.95) ** 2
    g2 = np.exp(-d2 * 6.0) * 0.12

    # Subtle vignette toward edges
    dv = (xn - 0.5) ** 2 + (yn - 0.45) ** 2
    vig = np.clip(1.0 - dv * 0.55, 0.72, 1.0)

    canvas = np.zeros((qh, qw, 3), dtype=np.float32)
    for c in range(3):
        val = BG_RGB[c] * vig + accent[c] * g1 + secondary[c] * g2
        canvas[:, :, c] = np.clip(val, 0.0, 255.0)

    small_img = Image.fromarray(canvas.astype(np.uint8), mode="RGB")
    big_img = small_img.resize((width, height), resample=Image.Resampling.BILINEAR)
    arr = np.asarray(big_img, dtype=np.uint8).copy()
    return arr


def _apply_grid_safe(base_bg: np.ndarray, step: int, dx: int, dy: int, boost: int = 11) -> np.ndarray:
    """Copy precomputed background and apply a crisp, subtly scrolling studio grid."""
    frame = base_bg.copy()
    cap = 255 - boost
    row_view = frame[dy::step, :, :]
    row_view[:] = np.where(row_view < cap, row_view + boost, 255)
    col_view = frame[:, dx::step, :]
    col_view[:] = np.where(col_view < cap, col_view + (boost - 2), 255)
    return frame


def _draw_chrome(
    draw: ImageDraw.ImageDraw,
    layout: _Layout,
    app_name: str,
    scene_num: int,
    total_scenes: int,
    accent: tuple[int, int, int],
    global_progress: float,
) -> None:
    """Global top progress bar, app name pill, and scene counter pill (e.g. 01 / 07)."""
    # Global progress track at very top
    bar_h = 8 if layout.is_vertical else 6
    draw.rectangle([0, 0, layout.w, bar_h], fill=(26, 26, 32))
    pw = int(round(layout.w * clamp01(global_progress)))
    if pw > 0:
        draw.rectangle([0, 0, pw, bar_h], fill=accent)

    # Top bar: left app pill
    ty = layout.top_bar_y
    th = layout.top_bar_h
    font_brand = get_font("bold", layout.s(26))
    font_pill = get_font("mono", layout.s(22))

    brand_text = app_name.upper()
    bw = _text_width(font_brand, brand_text)
    pill_pad = layout.s(24)
    dot_r = layout.s(6)
    left_w = int(bw + dot_r * 2 + pill_pad * 2 + 12)
    draw.rounded_rectangle(
        [layout.x0, ty, layout.x0 + left_w, ty + th],
        radius=th // 2,
        fill=SURFACE_RGB,
        outline=BORDER_RGB,
        width=2,
    )
    dot_cx = layout.x0 + pill_pad + dot_r
    dot_cy = ty + th // 2
    draw.ellipse([dot_cx - dot_r, dot_cy - dot_r, dot_cx + dot_r, dot_cy + dot_r], fill=accent)
    draw.text(
        (dot_cx + dot_r + 12, dot_cy),
        brand_text,
        font=font_brand,
        fill=TEXT_PRIMARY,
        anchor="lm",
    )

    # Top bar: right scene counter pill
    counter_text = f"{scene_num:02d} / {max(1, total_scenes):02d}"
    cw = _text_width(font_pill, counter_text)
    right_w = int(cw + pill_pad * 2)
    rx0 = layout.x1 - right_w
    draw.rounded_rectangle(
        [rx0, ty, layout.x1, ty + th],
        radius=th // 2,
        fill=SURFACE_RGB,
        outline=BORDER_RGB,
        width=2,
    )
    draw.text(
        ((rx0 + layout.x1) // 2, ty + th // 2),
        counter_text,
        font=font_pill,
        fill=TEXT_SECONDARY,
        anchor="mm",
    )

    # Subtle separator hairline below top bar
    sep_y = ty + th + (22 if layout.is_vertical else 14)
    draw.line([layout.x0, sep_y, layout.x1, sep_y], fill=(32, 32, 38), width=2)


def _draw_kicker(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    label: str,
    accent: tuple[int, int, int],
    layout: _Layout,
    pulse: float = 0.0,
) -> int:
    font = get_font("mono", layout.s(20))
    txt = label.upper()
    tw = _text_width(font, txt)
    h = layout.s(44)
    dr = layout.s(5)
    pad_l = layout.s(24)
    gap = layout.s(14)
    pad_r = layout.s(26)
    w = int(pad_l + dr * 2 + gap + tw + pad_r)
    outline = mix_rgb(BORDER_RGB, accent, 0.35 + 0.45 * pulse)
    fill = mix_rgb(SURFACE_RGB, accent, 0.12 + 0.06 * pulse)
    draw.rounded_rectangle([x, y, x + w, y + h], radius=h // 2, fill=fill, outline=outline, width=2)
    dcx = x + pad_l + dr
    dcy = y + h // 2
    draw.ellipse([dcx - dr, dcy - dr, dcx + dr, dcy + dr], fill=mix_rgb(accent, TEXT_PRIMARY, 0.25 * pulse))
    draw.text((dcx + dr + gap, dcy), txt, font=font, fill=accent, anchor="lm")
    return y + h


def _draw_header_block(
    draw: ImageDraw.ImageDraw,
    scene: SceneSpec,
    layout: _Layout,
    accent: tuple[int, int, int],
    t_s: float,
    kicker: str,
    title_max_lines: int = 2,
    title_size: int = 56,
) -> int:
    enter = ease_out_cubic(t_s / 0.45)
    dy = int((1.0 - enter) * 28)
    y = layout.y0 + dy
    y = _draw_kicker(draw, layout.x0, y, kicker, accent, layout, pulse=0.5 + 0.5 * math.sin(t_s * 3.5))
    y += layout.s(26)

    font_title = get_font("bold", layout.s(title_size))
    lines = wrap_text(scene.on_screen_title, font_title, layout.cw, max_lines=title_max_lines)
    lh = int(layout.s(title_size) * 1.18)
    col = mix_rgb(BG_RGB, TEXT_PRIMARY, 0.2 + 0.8 * enter)
    for line in lines:
        draw.text((layout.x0, y), line, font=font_title, fill=col)
        y += lh
    return y + layout.s(18)


def _render_hook_kinetic(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    scene: SceneSpec,
    layout: _Layout,
    accent: tuple[int, int, int],
    secondary: tuple[int, int, int],
    t_s: float,
    dur_s: float,
    app_truth: AppTruth | None,
) -> None:
    pulse = 0.5 + 0.5 * math.sin(t_s * 5.2)
    badge_text = app_truth.tagline.split(" ")[0] if (app_truth and app_truth.tagline) else scene.app_key
    if app_truth and app_truth.version and app_truth.version != "0.0.0":
        badge_label = f"v{app_truth.version}  ·  {scene.app_key.upper()}"
    else:
        badge_label = f"NTM  ·  {badge_text.upper()}"

    # Vertically centered composition inside safe zone
    title_px = layout.s(86 if layout.is_vertical else 78)
    font_title = get_font("bold", title_px)
    title_lines = wrap_text(scene.on_screen_title, font_title, layout.cw - 16, max_lines=4)
    lh = int(title_px * 1.15)
    total_title_h = len(title_lines) * lh

    sub_text = scene.on_screen_bullets[0] if scene.on_screen_bullets else (
        app_truth.tagline if app_truth else ""
    )
    font_sub = get_font("regular", layout.s(34))
    sub_lines = wrap_text(sub_text, font_sub, layout.cw - 40, max_lines=2)
    sub_h = len(sub_lines) * layout.s(46)

    wave_h = layout.s(110 if layout.is_vertical else 88)
    block_h = layout.s(48) + layout.s(44) + total_title_h + layout.s(36) + sub_h + layout.s(64) + wave_h
    start_y = max(layout.y0 + 10, layout.cy - block_h // 2)

    # Pulsing centered badge
    font_badge = get_font("mono", layout.s(22))
    bw = _text_width(font_badge, badge_label)
    bh = layout.s(50)
    dr = layout.s(6)
    b_pad_l = layout.s(26)
    b_gap = layout.s(14)
    b_pad_r = layout.s(28)
    badge_w = int(b_pad_l + dr * 2 + b_gap + bw + b_pad_r)
    bx0 = layout.cx - badge_w // 2
    by0 = start_y + int((1.0 - ease_out_cubic(t_s / 0.35)) * 20)
    ring_expand = int(pulse * 8)
    draw.rounded_rectangle(
        [bx0 - ring_expand, by0 - ring_expand, bx0 + badge_w + ring_expand, by0 + bh + ring_expand],
        radius=(bh + ring_expand * 2) // 2,
        outline=mix_rgb(BG_RGB, accent, 0.25 * (1.0 - pulse)),
        width=2,
    )
    draw.rounded_rectangle(
        [bx0, by0, bx0 + badge_w, by0 + bh],
        radius=bh // 2,
        fill=mix_rgb(SURFACE_RGB, accent, 0.16),
        outline=mix_rgb(BORDER_RGB, accent, 0.65 + 0.3 * pulse),
        width=2,
    )
    dcx = bx0 + b_pad_l + dr
    dcy = by0 + bh // 2
    draw.ellipse([dcx - dr, dcy - dr, dcx + dr, dcy + dr], fill=accent)
    draw.text((dcx + dr + b_gap, dcy), badge_label, font=font_badge, fill=accent, anchor="lm")

    # Word-by-word kinetic headline
    y = by0 + bh + layout.s(48)
    word_idx = 0
    for line_idx, line in enumerate(title_lines):
        words = line.split(" ")
        line_w = _text_width(font_title, line)
        cursor_x = layout.cx - line_w / 2.0
        for wi, word in enumerate(words):
            delay = word_idx * 0.095 + 0.08
            wp = ease_out_cubic((t_s - delay) / 0.38)
            dy = int((1.0 - wp) * 34)
            is_last_line = line_idx == len(title_lines) - 1
            target_col = accent if (is_last_line and wi >= max(0, len(words) - 1) and len(title_lines) >= 2) else TEXT_PRIMARY
            col = mix_rgb(BG_RGB, target_col, wp)
            if wp > 0.02:
                draw.text((cursor_x, y + dy), word, font=font_title, fill=col)
            cursor_x += _text_width(font_title, word + " ")
            word_idx += 1
        y += lh

    # Accent divider line expanding from center
    div_p = ease_out_cubic((t_s - 0.35) / 0.5)
    div_w = int(layout.s(260) * div_p)
    div_y = y + layout.s(30)
    if div_w > 4:
        draw.rounded_rectangle(
            [layout.cx - div_w // 2, div_y, layout.cx + div_w // 2, div_y + 6],
            radius=3,
            fill=accent,
        )

    # Subtitle
    sy = div_y + layout.s(40)
    sub_p = ease_out_cubic((t_s - 0.5) / 0.45)
    sub_col = mix_rgb(BG_RGB, TEXT_SECONDARY, sub_p)
    for line in sub_lines:
        draw.text((layout.cx, sy + int((1.0 - sub_p) * 18)), line, font=font_sub, fill=sub_col, anchor="ma")
        sy += layout.s(46)

    # Animated audio waveform bars
    wy_center = min(layout.y1 - wave_h // 2 - 12, sy + layout.s(64) + wave_h // 2)
    bar_count = 29 if layout.is_vertical else 37
    bar_gap = layout.s(10)
    bar_w = max(6, min(14, (layout.cw - bar_gap * (bar_count - 1) - 120) // bar_count))
    total_w = bar_count * bar_w + (bar_count - 1) * bar_gap
    wx0 = layout.cx - total_w // 2
    env_in = ease_out_cubic((t_s - 0.2) / 0.5)
    for i in range(bar_count):
        dist = abs(i - (bar_count - 1) / 2.0) / max(1.0, bar_count / 2.0)
        envelope = (1.0 - dist * 0.72) ** 1.3
        osc = 0.5 + 0.5 * math.sin(t_s * 6.8 + i * 0.62)
        osc2 = 0.5 + 0.5 * math.cos(t_s * 4.3 - i * 0.37)
        amp = (0.18 + 0.82 * (0.65 * osc + 0.35 * osc2)) * envelope * env_in
        bh_i = max(8, int(wave_h * amp))
        bx = wx0 + i * (bar_w + bar_gap)
        bcol = mix_rgb(accent, secondary, dist * 0.65)
        draw.rounded_rectangle(
            [bx, wy_center - bh_i // 2, bx + bar_w, wy_center + bh_i // 2],
            radius=bar_w // 2,
            fill=mix_rgb(SURFACE_ALT_RGB, bcol, 0.35 + 0.65 * amp),
        )


def _render_terminal_demo(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    scene: SceneSpec,
    layout: _Layout,
    accent: tuple[int, int, int],
    secondary: tuple[int, int, int],
    t_s: float,
    dur_s: float,
    app_truth: AppTruth | None,
) -> None:
    y = _draw_header_block(
        draw, scene, layout, accent, t_s, kicker="TERMINAL EN VIVO",
        title_max_lines=2, title_size=52 if layout.is_vertical else 46,
    )

    lines = [ln for ln in scene.terminal_lines if ln.strip()]
    if not lines and app_truth and app_truth.code_snippets:
        lines = list(app_truth.code_snippets[:6])
    if not lines:
        lines = [f"$ {scene.app_key} --help", "Listo para ejecutar localmente."]

    enter = ease_out_cubic(t_s / 0.45)
    win_y0 = y + layout.s(20) + int((1.0 - enter) * 26)
    win_y1 = min(layout.y1 - layout.s(20), win_y0 + layout.s(760 if layout.is_vertical else 520))
    if win_y1 - win_y0 < 220:
        win_y1 = layout.y1 - 12

    # Window container
    draw.rounded_rectangle(
        [layout.x0, win_y0, layout.x1, win_y1],
        radius=20,
        fill=(13, 13, 17),
        outline=BORDER_RGB,
        width=2,
    )
    # Title bar
    tb_h = layout.s(56)
    draw.rounded_rectangle(
        [layout.x0, win_y0, layout.x1, win_y0 + tb_h],
        radius=20,
        fill=(22, 22, 28),
    )
    draw.rectangle([layout.x0 + 2, win_y0 + tb_h - 20, layout.x1 - 2, win_y0 + tb_h], fill=(22, 22, 28))
    draw.line([layout.x0, win_y0 + tb_h, layout.x1, win_y0 + tb_h], fill=BORDER_RGB, width=2)

    # Window buttons
    for idx, bcol in enumerate(((239, 68, 68), (245, 158, 11), (34, 197, 94))):
        dcx = layout.x0 + layout.s(28 + idx * 24)
        dcy = win_y0 + tb_h // 2
        r = layout.s(7)
        draw.ellipse([dcx - r, dcy - r, dcx + r, dcy + r], fill=bcol)

    font_tb = get_font("mono", layout.s(19))
    draw.text(
        (layout.cx, win_y0 + tb_h // 2),
        f"{scene.app_key} — terminal",
        font=font_tb,
        fill=TEXT_MUTED,
        anchor="mm",
    )

    # Wrap lines to fit inside terminal body
    font_mono = get_font("mono", layout.s(27 if layout.is_vertical else 24))
    pad_in = layout.s(32)
    text_x = layout.x0 + pad_in
    text_w = (layout.x1 - pad_in) - text_x - 16
    lh = int(layout.s(27 if layout.is_vertical else 24) * 1.55)
    max_rows = max(2, (win_y1 - (win_y0 + tb_h) - pad_in * 2) // lh)
    wrapped_rows = _wrap_preserve_lines(lines, font_mono, text_w, max_rows)

    total_chars = sum(max(1, len(r)) for r in wrapped_rows)
    typing_window = max(0.8, dur_s * 0.72)
    typed_budget = int(clamp01((t_s - 0.25) / typing_window) * (total_chars + 1))

    cur_y = win_y0 + tb_h + pad_in
    remaining = typed_budget
    cursor_pos: tuple[float, float] | None = None

    for r_idx, row in enumerate(wrapped_rows):
        if remaining <= 0 and r_idx > 0:
            break
        shown = row[: max(0, remaining)]
        remaining -= max(1, len(row))

        stripped = row.lstrip()
        if stripped.startswith(("$", ">", "PS ")):
            col = accent
        elif stripped.startswith(("//", "#")):
            col = TEXT_MUTED
        elif stripped.startswith(("OK", "✓", "[OK]")):
            col = OK_RGB
        elif stripped.startswith(("ERR", "WARN", "!")):
            col = WARN_RGB
        else:
            col = TEXT_PRIMARY

        draw.text((text_x, cur_y), shown, font=font_mono, fill=col)
        if remaining <= 0 or r_idx == len(wrapped_rows) - 1:
            cursor_pos = (text_x + _text_width(font_mono, shown) + 4, cur_y)
        cur_y += lh

    # Blinking cursor
    blink_on = int(t_s * 2.6) % 2 == 0
    if cursor_pos is not None and blink_on:
        cx, cy = cursor_pos
        ch_w = layout.s(14)
        ch_h = int(layout.s(27 if layout.is_vertical else 24) * 1.15)
        if cx + ch_w <= layout.x1 - 12:
            draw.rectangle([cx, cy + 2, cx + ch_w, cy + ch_h], fill=accent)

    # Bottom status chip inside terminal
    if app_truth:
        chip_y = win_y1 - layout.s(42)
        if chip_y > cur_y + 10:
            draw.text(
                (text_x, chip_y),
                f"{app_truth.name} v{app_truth.version} · {app_truth.license} · Local",
                font=font_tb,
                fill=TEXT_MUTED,
            )


def _render_feature_grid(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    scene: SceneSpec,
    layout: _Layout,
    accent: tuple[int, int, int],
    secondary: tuple[int, int, int],
    t_s: float,
    dur_s: float,
    app_truth: AppTruth | None,
) -> None:
    y = _draw_header_block(
        draw, scene, layout, accent, t_s, kicker="CARACTERÍSTICAS CLAVE",
        title_max_lines=2, title_size=52 if layout.is_vertical else 46,
    )

    items = [b.strip() for b in scene.on_screen_bullets if b.strip()]
    if not items and app_truth:
        items = app_truth.verified_facts[:4]
    if not items:
        items = [scene.on_screen_title]
    items = items[:4]

    y += layout.s(16)
    avail_h = layout.y1 - y - layout.s(16)
    gap = layout.s(24 if layout.is_vertical else 22)

    if layout.is_horizontal and len(items) >= 2:
        cols = 2
        rows = math.ceil(len(items) / 2)
        card_w = (layout.cw - gap) // 2
        card_h = min(layout.s(240), max(layout.s(145), (avail_h - gap * (rows - 1)) // rows))
    else:
        cols = 1
        rows = len(items)
        card_w = layout.cw
        card_h = min(layout.s(210 if layout.is_vertical else 165), max(layout.s(110), (avail_h - gap * (rows - 1)) // rows))

    font_item = get_font("bold", layout.s(30 if layout.is_vertical else 26))
    font_num = get_font("mono", layout.s(20))

    for i, item in enumerate(items):
        r = i // cols
        c = i % cols
        delay = 0.14 + i * 0.18
        p = ease_out_cubic((t_s - delay) / 0.45)
        offset_x = int((1.0 - p) * (46 if c == 0 else -46)) if cols == 2 else int((1.0 - p) * 54)
        cx0 = layout.x0 + c * (card_w + gap) + offset_x
        cy0 = y + r * (card_h + gap)
        cx1 = cx0 + card_w
        cy1 = cy0 + card_h

        if p <= 0.01:
            continue

        bg_col = mix_rgb(BG_RGB, SURFACE_RGB, p)
        bd_col = mix_rgb(BG_RGB, mix_rgb(BORDER_RGB, accent, 0.25 if p > 0.8 else 0.05), p)
        draw.rounded_rectangle([cx0, cy0, cx1, cy1], radius=20, fill=bg_col, outline=bd_col, width=2)

        # Left accent bar
        bar_h = int((card_h - 44) * p)
        if bar_h > 4:
            draw.rounded_rectangle([cx0 + 2, cy0 + 22, cx0 + 9, cy0 + 22 + bar_h], radius=4, fill=accent)

        # Animated check circle
        chk_p = ease_out_cubic((t_s - delay - 0.18) / 0.35)
        cr = layout.s(26)
        ccx = cx0 + layout.s(54)
        ccy = (cy0 + cy1) // 2
        draw.ellipse(
            [ccx - cr, ccy - cr, ccx + cr, ccy + cr],
            fill=mix_rgb(SURFACE_ALT_RGB, accent, 0.22 * chk_p),
            outline=mix_rgb(BORDER_RGB, accent, chk_p),
            width=3,
        )
        if chk_p > 0.1:
            p1 = (ccx - cr * 0.42, ccy + cr * 0.02)
            p2 = (ccx - cr * 0.08, ccy + cr * 0.36)
            p3 = (ccx + cr * 0.46, ccy - cr * 0.30)
            if chk_p < 0.5:
                k = chk_p / 0.5
                mid = (p1[0] + (p2[0] - p1[0]) * k, p1[1] + (p2[1] - p1[1]) * k)
                draw.line([p1, mid], fill=accent, width=5)
            else:
                k = (chk_p - 0.5) / 0.5
                end = (p2[0] + (p3[0] - p2[0]) * k, p2[1] + (p3[1] - p2[1]) * k)
                draw.line([p1, p2], fill=accent, width=5)
                draw.line([p2, end], fill=accent, width=5)

        # Item text
        tx = ccx + cr + layout.s(28)
        tw = (cx1 - layout.s(28)) - tx
        wrapped = wrap_text(item, font_item, tw, max_lines=3 if layout.is_vertical else 2)
        lh = int(layout.s(30 if layout.is_vertical else 26) * 1.25)
        th = len(wrapped) * lh
        ty = (cy0 + cy1) // 2 - th // 2
        tcol = mix_rgb(BG_RGB, TEXT_PRIMARY, p)
        for line in wrapped:
            draw.text((tx, ty), line, font=font_item, fill=tcol)
            ty += lh

        # Subtle index tag
        draw.text((cx1 - layout.s(24), cy0 + layout.s(20)), f"0{i + 1}", font=font_num, fill=TEXT_MUTED, anchor="ra")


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
    accent: tuple[int, int, int],
    secondary: tuple[int, int, int],
    t_s: float,
    dur_s: float,
    app_truth: AppTruth | None,
) -> None:
    y = _draw_header_block(
        draw, scene, layout, accent, t_s, kicker="ANTES  /  DESPUÉS",
        title_max_lines=2, title_size=52 if layout.is_vertical else 46,
    )

    left_items, right_items = _split_comparison_items(scene)
    y += layout.s(18)
    avail_h = layout.y1 - y - layout.s(16)
    gap = layout.s(28)

    if layout.is_vertical:
        boxes = [
            (layout.x0, y, layout.x1, y + (avail_h - gap) // 2),
            (layout.x0, y + (avail_h + gap) // 2, layout.x1, y + avail_h),
        ]
    else:
        bw = (layout.cw - gap) // 2
        boxes = [
            (layout.x0, y, layout.x0 + bw, y + avail_h),
            (layout.x0 + bw + gap, y, layout.x1, y + avail_h),
        ]

    specs = [
        ("ANTES · PROBLEMA", left_items, DANGER_RGB, 0.36, 0.08, "×"),
        ("DESPUÉS · SOLUCIÓN", right_items, accent, 0.92, 0.28, "✓"),
    ]

    font_lbl = get_font("mono", layout.s(21))
    font_body = get_font("bold", layout.s(30 if layout.is_vertical else 27))
    font_icon = get_font("bold", layout.s(28))

    for (bx0, by0, bx1, by1), (label, items, col, bar_target, delay, icon) in zip(boxes, specs):
        p = ease_out_cubic((t_s - delay) / 0.45)
        dy = int((1.0 - p) * 28)
        by0_a, by1_a = by0 + dy, by1 + dy
        draw.rounded_rectangle(
            [bx0, by0_a, bx1, by1_a],
            radius=24,
            fill=mix_rgb(SURFACE_RGB, col, 0.06),
            outline=mix_rgb(BORDER_RGB, col, 0.45 * p),
            width=2,
        )

        # Header chip
        pad = layout.s(34)
        draw.text((bx0 + pad, by0_a + pad), label, font=font_lbl, fill=col)

        # Animated horizontal comparison bar
        bar_y = by0_a + pad + layout.s(42)
        bar_w = (bx1 - bx0) - pad * 2
        bar_h = layout.s(18)
        draw.rounded_rectangle([bx0 + pad, bar_y, bx0 + pad + bar_w, bar_y + bar_h], radius=bar_h // 2, fill=(32, 32, 40))
        fill_w = int(bar_w * bar_target * ease_out_cubic((t_s - delay - 0.15) / 0.75))
        if fill_w > bar_h:
            draw.rounded_rectangle([bx0 + pad, bar_y, bx0 + pad + fill_w, bar_y + bar_h], radius=bar_h // 2, fill=col)

        # Bullet rows
        cur_y = bar_y + bar_h + layout.s(34)
        row_step = max(layout.s(58), (by1_a - cur_y - pad) // max(1, len(items)))
        for idx, item in enumerate(items):
            ip = ease_out_cubic((t_s - delay - 0.22 - idx * 0.12) / 0.4)
            ic = mix_rgb(SURFACE_RGB, TEXT_PRIMARY, ip)
            draw.text((bx0 + pad, cur_y), icon, font=font_icon, fill=col)
            tx = bx0 + pad + layout.s(38)
            lines = wrap_text(item, font_body, (bx1 - pad) - tx, max_lines=2)
            for li, ln in enumerate(lines):
                draw.text((tx, cur_y + li * layout.s(38)), ln, font=font_body, fill=ic)
            cur_y += max(row_step, len(lines) * layout.s(38) + layout.s(16))
            if cur_y > by1_a - pad:
                break


def _format_metric_countup(metric_value: str, progress: float) -> tuple[str, float]:
    """Return (animated_display_text, ring_fill_fraction)."""
    raw = (metric_value or "").strip()
    if not raw:
        return "100%", ease_out_cubic(progress)

    # Ratios like 9:16 or 16:9 -> keep exact text, animate ring to 0.85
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

    # Reasonable ring target based on value
    if "%" in raw:
        ring_target = clamp01(target / 100.0)
    else:
        ring_target = 0.86
    return animated, ring_target


def _draw_progress_ring(
    img: Image.Image,
    cx: int,
    cy: int,
    radius: int,
    thickness: int,
    fraction: float,
    accent: tuple[int, int, int],
    secondary: tuple[int, int, int],
) -> None:
    """Anti-aliased 2x supersampled SVG-like circular progress ring."""
    scale = 2
    pad = thickness + 16
    side = (radius + pad) * 2
    layer = Image.new("RGBA", (side * scale, side * scale), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    c = (side * scale) // 2
    r = radius * scale
    th = thickness * scale
    bbox = [c - r, c - r, c + r, c + r]

    # Track ring
    d.arc(bbox, start=0, end=360, fill=(38, 38, 46, 255), width=th)

    # Progress arc
    frac = clamp01(fraction)
    if frac > 0.005:
        sweep = 360.0 * frac
        start_deg = -90.0
        end_deg = start_deg + sweep
        d.arc(bbox, start=start_deg, end=end_deg, fill=(*accent, 255), width=th)
        # Soft inner cap glow dot at the leading edge
        rad_end = math.radians(end_deg)
        ex = c + math.cos(rad_end) * (r - th * 0.5)
        ey = c + math.sin(rad_end) * (r - th * 0.5)
        cap_r = th * 0.55
        d.ellipse([ex - cap_r, ey - cap_r, ex + cap_r, ey + cap_r], fill=(*mix_rgb(accent, TEXT_PRIMARY, 0.35), 255))

    layer_sm = layer.resize((side, side), resample=Image.Resampling.LANCZOS)
    img.paste(layer_sm, (cx - side // 2, cy - side // 2), layer_sm)


def _render_metric_highlight(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    scene: SceneSpec,
    layout: _Layout,
    accent: tuple[int, int, int],
    secondary: tuple[int, int, int],
    t_s: float,
    dur_s: float,
    app_truth: AppTruth | None,
) -> None:
    y = _draw_header_block(
        draw, scene, layout, accent, t_s, kicker="DATO VERIFICADO",
        title_max_lines=2, title_size=48 if layout.is_vertical else 42,
    )

    metric_raw = scene.metric_value.strip() or (
        str(next(iter(app_truth.metrics.values()))) if (app_truth and app_truth.metrics) else "100%"
    )
    metric_label = scene.metric_label.strip() or (scene.on_screen_bullets[0] if scene.on_screen_bullets else "")

    count_p = clamp01((t_s - 0.12) / max(0.8, min(1.8, dur_s * 0.55)))
    display_text, ring_target = _format_metric_countup(metric_raw, count_p)
    ring_frac = ring_target * ease_out_cubic(count_p)

    # Ring position & size
    avail_h = layout.y1 - y - layout.s(30)
    radius = min(layout.s(255 if layout.is_vertical else 210), max(layout.s(130), avail_h // 2 - layout.s(65)))
    thickness = layout.s(24 if layout.is_vertical else 20)
    ring_cy = y + avail_h // 2 - (layout.s(42) if metric_label else 0)
    ring_cx = layout.cx

    _draw_progress_ring(img, ring_cx, ring_cy, radius, thickness, ring_frac, accent, secondary)

    # Fit giant number comfortably inside ring inner diameter
    inner_diam = (radius - thickness) * 1.65
    val_size = layout.s(164 if layout.is_vertical else 132)
    font_val = get_font("bold", val_size)
    while val_size > layout.s(46) and _text_width(font_val, display_text) > inner_diam:
        val_size -= 6
        font_val = get_font("bold", val_size)

    draw.text((ring_cx, ring_cy - layout.s(6)), display_text, font=font_val, fill=TEXT_PRIMARY, anchor="mm")

    if metric_label:
        font_sub = get_font("mono", layout.s(24))
        sub_lines = wrap_text(metric_label.upper(), font_sub, inner_diam + 120, max_lines=2)
        sy = ring_cy + radius + layout.s(36)
        p_lbl = ease_out_cubic((t_s - 0.3) / 0.45)
        for ln in sub_lines:
            draw.text((ring_cx, sy), ln, font=font_sub, fill=mix_rgb(BG_RGB, accent, p_lbl), anchor="ma")
            sy += layout.s(34)

    # Optional supporting bullet card at bottom of safe zone (if space allows)
    if scene.on_screen_bullets and layout.is_vertical:
        note = scene.on_screen_bullets[0]
        font_note = get_font("regular", layout.s(28))
        note_lines = wrap_text(note, font_note, layout.cw - 64, max_lines=2)
        card_h = len(note_lines) * layout.s(38) + layout.s(40)
        cy1 = layout.y1 - layout.s(16)
        cy0 = cy1 - card_h
        if cy0 > ring_cy + radius + layout.s(100):
            draw.rounded_rectangle(
                [layout.x0, cy0, layout.x1, cy1],
                radius=18,
                fill=SURFACE_RGB,
                outline=BORDER_RGB,
                width=2,
            )
            ny = cy0 + layout.s(20)
            for ln in note_lines:
                draw.text((layout.cx, ny), ln, font=font_note, fill=TEXT_SECONDARY, anchor="ma")
                ny += layout.s(38)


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
    accent: tuple[int, int, int],
    secondary: tuple[int, int, int],
    t_s: float,
    dur_s: float,
    app_truth: AppTruth | None,
    screenshot_img: Image.Image | None,
) -> None:
    kicker = "CAPTURA REAL" if screenshot_img is not None else "ARQUITECTURA REAL"
    y = _draw_header_block(
        draw, scene, layout, accent, t_s, kicker=kicker,
        title_max_lines=2, title_size=50 if layout.is_vertical else 44,
    )

    enter = ease_out_cubic(t_s / 0.45)
    frame_y0 = y + layout.s(18) + int((1.0 - enter) * 24)
    frame_y1 = layout.y1 - layout.s(20)
    frame_w = layout.cw
    frame_h = frame_y1 - frame_y0

    draw.rounded_rectangle(
        [layout.x0, frame_y0, layout.x1, frame_y1],
        radius=22,
        fill=(13, 13, 17),
        outline=BORDER_RGB,
        width=2,
    )

    if screenshot_img is not None:
        # Smooth Ken Burns subtle zoom inside masked inner frame
        pad = layout.s(16)
        ix0, iy0 = layout.x0 + pad, frame_y0 + pad
        iw, ih = max(100, frame_w - pad * 2), max(100, frame_h - pad * 2 - layout.s(46))

        zoom = 1.0 + 0.08 * ease_in_out_sine(t_s / max(0.5, dur_s))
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
        cx = sw // 2
        cy = sh // 2
        cropped = screenshot_img.crop((cx - crop_w // 2, cy - crop_h // 2, cx + crop_w // 2, cy + crop_h // 2))
        resized = cropped.resize((iw, ih), resample=Image.Resampling.BILINEAR)
        img.paste(resized, (ix0, iy0))
        draw.rectangle([ix0, iy0, ix0 + iw, iy0 + ih], outline=BORDER_RGB, width=2)

        font_cap = get_font("mono", layout.s(20))
        cap = f"{app_truth.name if app_truth else scene.app_key} · Captura auténtica"
        draw.text((layout.cx, iy0 + ih + layout.s(22)), cap, font=font_cap, fill=TEXT_MUTED, anchor="mm")
        return

    # Authentic code/architecture panel from AppTruth.code_snippets
    tb_h = layout.s(54)
    draw.rounded_rectangle([layout.x0, frame_y0, layout.x1, frame_y0 + tb_h], radius=22, fill=(22, 22, 28))
    draw.rectangle([layout.x0 + 2, frame_y0 + tb_h - 20, layout.x1 - 2, frame_y0 + tb_h], fill=(22, 22, 28))
    draw.line([layout.x0, frame_y0 + tb_h, layout.x1, frame_y0 + tb_h], fill=BORDER_RGB, width=2)

    font_tb = get_font("mono", layout.s(20))
    header_lbl = (
        f"{app_truth.name} v{app_truth.version}  ·  source"
        if app_truth
        else f"{scene.app_key}  ·  architecture"
    )
    draw.text((layout.x0 + layout.s(26), frame_y0 + tb_h // 2), header_lbl, font=font_tb, fill=TEXT_SECONDARY, anchor="lm")
    draw.text((layout.x1 - layout.s(26), frame_y0 + tb_h // 2), "VERIFIED", font=font_tb, fill=accent, anchor="rm")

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
        rp = ease_out_cubic((t_s - 0.12 - i * 0.16) / 0.38)
        if rp <= 0.02:
            continue
        dy = int((1.0 - rp) * 14)
        stripped = row.lstrip()
        if stripped.startswith("//"):
            col = mix_rgb(SURFACE_RGB, TEXT_MUTED, rp)
        elif "=" in row or "HKCU" in row:
            col = mix_rgb(SURFACE_RGB, accent, rp)
        else:
            col = mix_rgb(SURFACE_RGB, TEXT_PRIMARY, rp)

        # Subtle row highlight bar for active revealing line
        if 0.05 < rp < 0.98:
            draw.rectangle(
                [layout.x0 + 8, cur_y + dy - 4, layout.x1 - 8, cur_y + dy + lh - 8],
                fill=mix_rgb((13, 13, 17), accent, 0.10),
            )
        draw.text((layout.x0 + pad, cur_y + dy), f"{i + 1:02d}", font=font_code, fill=mix_rgb((13, 13, 17), TEXT_MUTED, rp * 0.7))
        draw.text((code_x, cur_y + dy), row, font=font_code, fill=col)
        cur_y += lh


def _render_cta_card(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    scene: SceneSpec,
    layout: _Layout,
    accent: tuple[int, int, int],
    secondary: tuple[int, int, int],
    t_s: float,
    dur_s: float,
    app_truth: AppTruth | None,
) -> None:
    enter = ease_out_cubic(t_s / 0.45)
    card_h = layout.s(720 if layout.is_vertical else 520)
    cy0 = max(layout.y0 + 16, layout.cy - card_h // 2) + int((1.0 - enter) * 32)
    cy1 = min(layout.y1 - 16, cy0 + card_h)

    draw.rounded_rectangle(
        [layout.x0, cy0, layout.x1, cy1],
        radius=32,
        fill=SURFACE_RGB,
        outline=mix_rgb(BORDER_RGB, accent, 0.55),
        width=3,
    )

    # Animated accent line along top of card
    line_p = ease_out_cubic((t_s - 0.15) / 0.65)
    lw = int((layout.cw - 64) * line_p)
    if lw > 8:
        draw.rounded_rectangle(
            [layout.cx - lw // 2, cy0 + 3, layout.cx + lw // 2, cy0 + 11],
            radius=4,
            fill=accent,
        )

    # License/stack badge
    lic = app_truth.license if app_truth else "MIT"
    badge_txt = f"{lic}  ·  OPEN SOURCE  ·  RUST"
    font_badge = get_font("mono", layout.s(22))
    bw = int(_text_width(font_badge, badge_txt) + layout.s(54))
    bh = layout.s(50)
    by0 = cy0 + layout.s(64)
    draw.rounded_rectangle(
        [layout.cx - bw // 2, by0, layout.cx + bw // 2, by0 + bh],
        radius=bh // 2,
        fill=mix_rgb(SURFACE_RGB, accent, 0.14),
        outline=mix_rgb(BORDER_RGB, accent, 0.7),
        width=2,
    )
    draw.text((layout.cx, by0 + bh // 2), badge_txt, font=font_badge, fill=accent, anchor="mm")

    # Headline
    font_h = get_font("bold", layout.s(64 if layout.is_vertical else 54))
    h_lines = wrap_text(scene.on_screen_title, font_h, layout.cw - 88, max_lines=3)
    hy = by0 + bh + layout.s(56)
    lh = int(layout.s(64 if layout.is_vertical else 54) * 1.18)
    for ln in h_lines:
        draw.text((layout.cx, hy), ln, font=font_h, fill=mix_rgb(SURFACE_RGB, TEXT_PRIMARY, enter), anchor="ma")
        hy += lh

    # Repository URL pill
    if app_truth and app_truth.github_url:
        repo_short = re.sub(r"^https?://", "", app_truth.github_url.strip().rstrip("/"))
    else:
        repo_short = f"github.com/NTMatias/{scene.app_key}"

    font_url = get_font("mono", layout.s(29 if layout.is_vertical else 26))
    while font_url.size > layout.s(18) and _text_width(font_url, repo_short) > layout.cw - 140:
        font_url = get_font("mono", font_url.size - 2)
    url_p = ease_out_cubic((t_s - 0.35) / 0.5)
    uw = int(_text_width(font_url, repo_short) + layout.s(72))
    uh = layout.s(78)
    uy0 = min(cy1 - uh - layout.s(54), hy + layout.s(46))
    draw.rounded_rectangle(
        [layout.cx - uw // 2, uy0, layout.cx + uw // 2, uy0 + uh],
        radius=uh // 2,
        fill=mix_rgb(SURFACE_ALT_RGB, accent, 0.92 * url_p),
    )
    draw.text(
        (layout.cx, uy0 + uh // 2),
        repo_short,
        font=font_url,
        fill=text_on_color(accent) if url_p > 0.5 else TEXT_PRIMARY,
        anchor="mm",
    )

    # Bottom secondary line (tagline / CTA bullet)
    foot = scene.on_screen_bullets[0] if scene.on_screen_bullets else (app_truth.tagline if app_truth else "")
    if foot:
        font_foot = get_font("regular", layout.s(26))
        fl = wrap_text(foot, font_foot, layout.cw - 100, max_lines=1)
        if fl and uy0 + uh + layout.s(28) < cy1 - layout.s(16):
            draw.text((layout.cx, cy1 - layout.s(36)), fl[0], font=font_foot, fill=TEXT_SECONDARY, anchor="mm")


def _compute_cache_key(
    scene: SceneSpec,
    fmt: VideoFormat,
    duration_s: float,
    fps: int,
    total_scenes: int,
    global_progress_start: float,
    global_progress_end: float,
    app_truth: AppTruth | None,
    screenshot_path: Path | None,
) -> str:
    shot_meta = None
    if screenshot_path is not None and screenshot_path.is_file():
        st = screenshot_path.stat()
        shot_meta = {"path": str(screenshot_path), "size": st.st_size, "mtime": round(st.st_mtime, 2)}
    payload: dict[str, Any] = {
        "v": RENDERER_VERSION,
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
        "screenshot": shot_meta,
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
) -> VisualAsset:
    """Render a single animated 30 FPS MP4 clip via Pillow+numpy piped to FFmpeg."""
    dur_s = max(0.5, float(duration_s))
    n_frames = max(1, int(round(dur_s * fps)))
    actual_dur = n_frames / float(fps)

    screenshot_path: Path | None = None
    if scene.visual_type == "app_showcase":
        screenshot_path = _find_authentic_screenshot(scene.app_key, app_truth, screenshots_dir)

    used_shot = screenshot_path is not None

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
            app_truth=app_truth,
            screenshot_path=screenshot_path,
        )
        cache_file = vcache / f"{key}.mp4"
        if not force_rerender and cache_file.is_file() and cache_file.stat().st_size > 10_000:
            dest = cache_file
            if output_path is not None and output_path.resolve() != cache_file.resolve():
                output_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(cache_file, output_path)
                dest = output_path
            logger.info("Visual cache HIT: %s (%s)", scene.scene_id, dest.name)
            return VisualAsset(
                scene_index=scene.index,
                scene_id=scene.scene_id,
                video_path=str(dest),
                width=fmt.width,
                height=fmt.height,
                fps=fps,
                duration_s=round(actual_dur, 3),
                visual_type=scene.visual_type,
                used_authentic_screenshot=used_shot,
                cached=True,
            )

    target_file = cache_file if cache_file is not None else (
        output_path if output_path is not None else Path(f"{scene.scene_id}.mp4")
    )
    target_file.parent.mkdir(parents=True, exist_ok=True)
    tmp_file = target_file.with_suffix(".tmp.mp4")

    accent = ensure_readable_accent(hex_to_rgb(app_truth.accent_hex if app_truth else scene.accent_color))
    secondary = ensure_readable_accent(hex_to_rgb(app_truth.secondary_hex if app_truth else scene.secondary_color))
    app_name = app_truth.name if app_truth else scene.app_key.capitalize()

    layout = _Layout(fmt)
    base_bg = _build_base_background(fmt.width, fmt.height, accent, secondary)

    screenshot_img: Image.Image | None = None
    if screenshot_path is not None:
        try:
            screenshot_img = Image.open(screenshot_path).convert("RGB")
        except Exception as exc:
            logger.warning("Failed to open screenshot %s: %s", screenshot_path, exc)
            screenshot_img = None
            used_shot = False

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
        "Rendering scene %s [%s] %dx%d @ %dfps (%.2fs, %d frames)",
        scene.scene_id, scene.visual_type, fmt.width, fmt.height, fps, actual_dur, n_frames,
    )

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        for i in range(n_frames):
            t_s = i / float(fps)
            frac = i / max(1.0, n_frames - 1.0)
            gp = global_progress_start + (global_progress_end - global_progress_start) * frac

            dx = int(t_s * 12.0) % layout.grid_step
            dy = int(t_s * 8.0) % layout.grid_step
            frame_arr = _apply_grid_safe(base_bg, layout.grid_step, dx, dy)
            img = Image.fromarray(frame_arr, mode="RGB")
            draw = ImageDraw.Draw(img)

            _draw_chrome(draw, layout, app_name, scene.index + 1, total_scenes, accent, gp)

            vt = scene.visual_type
            if vt == "hook_kinetic":
                _render_hook_kinetic(img, draw, scene, layout, accent, secondary, t_s, actual_dur, app_truth)
            elif vt == "terminal_demo":
                _render_terminal_demo(img, draw, scene, layout, accent, secondary, t_s, actual_dur, app_truth)
            elif vt == "feature_grid":
                _render_feature_grid(img, draw, scene, layout, accent, secondary, t_s, actual_dur, app_truth)
            elif vt == "comparison_split":
                _render_comparison_split(img, draw, scene, layout, accent, secondary, t_s, actual_dur, app_truth)
            elif vt == "metric_highlight":
                _render_metric_highlight(img, draw, scene, layout, accent, secondary, t_s, actual_dur, app_truth)
            elif vt == "app_showcase":
                _render_app_showcase(img, draw, scene, layout, accent, secondary, t_s, actual_dur, app_truth, screenshot_img)
            elif vt == "cta_card":
                _render_cta_card(img, draw, scene, layout, accent, secondary, t_s, actual_dur, app_truth)
            else:
                _render_feature_grid(img, draw, scene, layout, accent, secondary, t_s, actual_dur, app_truth)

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
        used_authentic_screenshot=used_shot,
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
    """Render all scenes of a storyboard aligned with voice timings and xfade overlap padding."""
    scenes = storyboard.scenes
    n = len(scenes)
    fps = cfg.fps
    t_dur = cfg.transition_duration_s if transition_duration_s is None else float(transition_duration_s)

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

        truth = truth_base.get(sc.app_key) if truth_base else None
        asset = render_scene_clip(
            scene=sc,
            fmt=storyboard.format,
            duration_s=render_dur,
            fps=fps,
            cache_dir=cfg.cache_dir,
            app_truth=truth,
            screenshots_dir=cfg.screenshots_dir,
            total_scenes=n,
            global_progress_start=gp0,
            global_progress_end=gp1,
            force_rerender=force_rerender,
        )
        assets.append(asset)

    return assets
