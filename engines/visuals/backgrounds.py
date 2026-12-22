from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from engines.visuals.themes import VisualTheme, get_theme, mix_rgb


def _make_base_gradient(
    width: int,
    height: int,
    theme: VisualTheme,
) -> Image.Image:
    """Precompute a rich vertical + subtle diagonal gradient with ambient vignette."""
    top = np.array(theme.bg_top_rgb, dtype=np.float32)
    bot = np.array(theme.bg_bottom_rgb, dtype=np.float32)
    accent = np.array(theme.accent_rgb, dtype=np.float32)
    secondary = np.array(theme.secondary_rgb, dtype=np.float32)

    # Compute at half resolution then bilinear-upscale for fast init & smooth dithering-free bands.
    hw = max(2, width // 2)
    hh = max(2, height // 2)

    ys = np.linspace(0.0, 1.0, hh, dtype=np.float32)[:, None]
    xs = np.linspace(0.0, 1.0, hw, dtype=np.float32)[None, :]

    t = np.clip(ys * 0.88 + xs * 0.12, 0.0, 1.0)[..., None]
    grad = top * (1.0 - t) + bot * t

    # Soft ambient radial pools to eliminate flat plastic look
    glow1 = np.exp(-(((xs - 0.22) / 0.52) ** 2 + ((ys - 0.24) / 0.45) ** 2))[..., None]
    glow2 = np.exp(-(((xs - 0.80) / 0.55) ** 2 + ((ys - 0.78) / 0.48) ** 2))[..., None]

    if theme.is_light:
        grad = grad + (accent - grad) * (glow1 * 0.065) + (secondary - grad) * (glow2 * 0.045)
        # Subtle crisp bright center highlight
        center_hi = np.exp(-(((xs - 0.5) / 0.65) ** 2 + ((ys - 0.42) / 0.55) ** 2))[..., None]
        grad = grad + (255.0 - grad) * (center_hi * 0.28)
    else:
        grad = grad + accent * (glow1 * 0.16) + secondary * (glow2 * 0.10)
        # Gentle corner vignette to pull focus to the center
        rad2 = ((xs - 0.5) * 1.15) ** 2 + ((ys - 0.48) * 1.10) ** 2
        vig = np.clip(1.0 - rad2 * 0.42, 0.52, 1.0)[..., None]
        grad = grad * vig

    arr = np.clip(grad, 0, 255).astype(np.uint8)
    img = Image.fromarray(arr, mode="RGB")
    if img.size != (width, height):
        img = img.resize((width, height), Image.Resampling.BILINEAR)
    return img


def _make_dot_grid_overlay(
    width: int,
    height: int,
    theme: VisualTheme,
) -> Image.Image:
    """Precompute subtle static dot grid for geo_float (arctic_minimal)."""
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    step = max(36, int(min(width, height) * 0.055))
    dot_color = (*mix_rgb(theme.border_rgb, theme.accent_rgb, 0.25), 95 if theme.is_light else 70)
    r = 2
    for y in range(step // 2, height, step):
        for x in range(step // 2, width, step):
            draw.ellipse((x - r, y - r, x + r, y + r), fill=dot_color)
    return overlay


@dataclass
class BackgroundState:
    width: int
    height: int
    half_w: int
    half_h: int
    theme: VisualTheme
    base_rgb: Image.Image
    static_overlay: Image.Image | None
    rng: np.random.Generator
    extras: dict[str, Any]


class BackgroundRenderer:
    """Fast continuous 30 FPS animated background renderer (Pillow + NumPy).

    Supports all 6 visual world styles across 1080x1920, 1920x1080, and 1080x1080.
    Dynamic layers render at half resolution and upscale bilinearly for smooth
    organic glow and sub-20 ms per-frame performance on CPU.
    """

    def __init__(
        self,
        width: int,
        height: int,
        theme: VisualTheme | str,
        seed: int = 42,
    ) -> None:
        self.width = max(64, int(width))
        self.height = max(64, int(height))
        self.theme = get_theme(theme) if isinstance(theme, str) else theme
        self.seed = int(seed)
        self.state = self._build_state()

    def _build_state(self) -> BackgroundState:
        w, h = self.width, self.height
        # Half-res dynamic overlay gives crisp glow and ~4x fewer pixels to draw/blend
        hw = max(32, w // 2)
        hh = max(32, h // 2)
        rng = np.random.default_rng(self.seed)

        base_rgb = _make_base_gradient(w, h, self.theme)
        static_overlay: Image.Image | None = None
        extras: dict[str, Any] = {}
        style = self.theme.bg_style

        if style == "synth_grid":
            n_particles = 42
            extras["px"] = rng.uniform(0.02, 0.98, n_particles)
            extras["py"] = rng.uniform(0.0, 1.0, n_particles)
            extras["pspeed"] = rng.uniform(0.035, 0.11, n_particles)
            extras["prad"] = rng.uniform(1.6, 4.2, n_particles)
            extras["pphase"] = rng.uniform(0.0, math.tau, n_particles)
            extras["pcol"] = rng.random(n_particles)

        elif style == "light_beams":
            n_beams = 6
            extras["beam_base_x"] = np.linspace(-0.1, 1.05, n_beams) + rng.uniform(-0.05, 0.05, n_beams)
            extras["beam_width"] = rng.uniform(0.09, 0.20, n_beams)
            extras["beam_speed"] = rng.uniform(0.18, 0.42, n_beams)
            extras["beam_phase"] = rng.uniform(0.0, math.tau, n_beams)
            extras["beam_skew"] = rng.uniform(0.22, 0.42, n_beams)
            n_bars = 28
            extras["bar_phase"] = rng.uniform(0.0, math.tau, n_bars)
            extras["bar_freq"] = rng.uniform(1.6, 4.2, n_bars)
            extras["bar_base"] = rng.uniform(0.12, 0.42, n_bars)

        elif style == "aurora_waves":
            n_x = 40
            extras["xs_norm"] = np.linspace(-0.02, 1.02, n_x)
            n_orbs = 12
            extras["ox"] = rng.uniform(0.05, 0.95, n_orbs)
            extras["oy"] = rng.uniform(0.08, 0.92, n_orbs)
            extras["orad"] = rng.uniform(0.045, 0.115, n_orbs)
            extras["ospeed"] = rng.uniform(0.12, 0.28, n_orbs)
            extras["ophase"] = rng.uniform(0.0, math.tau, n_orbs)
            extras["ocol"] = rng.random(n_orbs)

        elif style == "sonar_rings":
            n_lines = 22
            extras["sl_x"] = rng.uniform(-0.2, 1.2, n_lines)
            extras["sl_y"] = rng.uniform(0.0, 1.0, n_lines)
            extras["sl_len"] = rng.uniform(0.08, 0.22, n_lines)
            extras["sl_speed"] = rng.uniform(0.22, 0.55, n_lines)
            extras["sl_alpha"] = rng.uniform(0.18, 0.48, n_lines)

        elif style == "geo_float":
            dot_layer = _make_dot_grid_overlay(w, h, self.theme)
            base_rgba = base_rgb.convert("RGBA")
            base_rgb = Image.alpha_composite(base_rgba, dot_layer).convert("RGB")
            n_shapes = 16
            extras["gx"] = rng.uniform(0.04, 0.96, n_shapes)
            extras["gy"] = rng.uniform(0.05, 0.95, n_shapes)
            extras["gsize"] = rng.uniform(0.055, 0.14, n_shapes)
            extras["gspeed"] = rng.uniform(0.025, 0.065, n_shapes)
            extras["grot_spd"] = rng.uniform(-0.35, 0.35, n_shapes)
            extras["grot0"] = rng.uniform(0.0, math.tau, n_shapes)
            extras["gphase"] = rng.uniform(0.0, math.tau, n_shapes)
            extras["gkind"] = rng.integers(0, 4, n_shapes)  # 0=circle, 1=hex, 2=diamond, 3=tri
            extras["gcolor"] = rng.random(n_shapes)
            extras["gfilled"] = rng.random(n_shapes) > 0.38

        elif style == "constellation":
            n_nodes = 34
            extras["cx"] = rng.uniform(0.05, 0.95, n_nodes)
            extras["cy"] = rng.uniform(0.05, 0.95, n_nodes)
            extras["camp_x"] = rng.uniform(0.025, 0.065, n_nodes)
            extras["camp_y"] = rng.uniform(0.025, 0.065, n_nodes)
            extras["cfreq_x"] = rng.uniform(0.22, 0.55, n_nodes)
            extras["cfreq_y"] = rng.uniform(0.20, 0.52, n_nodes)
            extras["cph_x"] = rng.uniform(0.0, math.tau, n_nodes)
            extras["cph_y"] = rng.uniform(0.0, math.tau, n_nodes)
            extras["crad"] = rng.uniform(1.8, 4.4, n_nodes)
            extras["ccol"] = rng.random(n_nodes)
            # Small twinkling starfield
            n_stars = 50
            extras["stx"] = rng.uniform(0.0, 1.0, n_stars)
            extras["sty"] = rng.uniform(0.0, 1.0, n_stars)
            extras["stph"] = rng.uniform(0.0, math.tau, n_stars)

        return BackgroundState(
            width=w,
            height=h,
            half_w=hw,
            half_h=hh,
            theme=self.theme,
            base_rgb=base_rgb,
            static_overlay=static_overlay,
            rng=rng,
            extras=extras,
        )

    def render_frame(self, t_s: float, audio_level: float = 0.0) -> Image.Image:
        """Render a single RGB frame at timestamp t_s (seconds) with optional audio reactivity [0..1]."""
        t = float(t_s)
        audio = 0.0 if audio_level <= 0.0 else (1.0 if audio_level >= 1.0 else float(audio_level))

        st = self.state
        w, h = st.width, st.height
        # Draw translucent RGBA vector layers directly onto a copy of the precomputed
        # RGB gradient: zero resize overhead, crisp native resolution, ~3-12 ms/frame.
        frame = st.base_rgb.copy()
        draw = ImageDraw.Draw(frame, "RGBA")

        style = st.theme.bg_style
        if style == "synth_grid":
            self._draw_synth_grid(draw, w, h, t, audio)
        elif style == "light_beams":
            self._draw_light_beams(draw, w, h, t, audio)
        elif style == "aurora_waves":
            self._draw_aurora_waves(draw, w, h, t, audio)
        elif style == "sonar_rings":
            self._draw_sonar_rings(draw, w, h, t, audio)
        elif style == "geo_float":
            self._draw_geo_float(draw, w, h, t, audio)
        elif style == "constellation":
            self._draw_constellation(draw, w, h, t, audio)
        else:
            self._draw_synth_grid(draw, w, h, t, audio)

        return frame

    # ------------------------------------------------------------------
    # Style 1: synth_grid (cyber_emerald)
    # ------------------------------------------------------------------
    def _draw_synth_grid(
        self,
        draw: ImageDraw.ImageDraw,
        w: int,
        h: int,
        t: float,
        audio: float,
    ) -> None:
        accent = self.theme.accent_rgb
        secondary = self.theme.secondary_rgb
        horizon_y = int(h * 0.56)
        cx = w * 0.5 + math.sin(t * 0.25) * (w * 0.03)

        # Smooth horizon atmospheric glow (18 thin layers to avoid visible banding)
        glow_h = int(h * (0.15 + audio * 0.04))
        n_bands = 18
        for i in range(n_bands):
            frac = i / float(n_bands)
            falloff = frac * frac
            band_y = int(horizon_y - glow_h * (1.0 - frac))
            band_y2 = int(horizon_y + glow_h * 0.30 * (1.0 - frac))
            alpha = int((3 + falloff * 13) * (1.0 + audio * 0.4))
            draw.rectangle((0, band_y, w, band_y2), fill=(*accent, min(40, alpha)))

        # Crisp glowing horizon line
        s = max(1.0, min(w, h) / 540.0)
        draw.line((0, horizon_y, w, horizon_y), fill=(*secondary, int(110 + audio * 60)), width=max(2, int(2.5 * s)))
        draw.line((0, horizon_y, w, horizon_y), fill=(*accent, 185), width=max(1, int(s)))

        # Perspective receding vertical lines
        num_v = 15
        spread = w * 1.45
        line_w = max(1, int(round(s)))
        for i in range(-num_v, num_v + 1):
            bx = cx + (i / num_v) * spread
            alpha = max(22, int(92 * (1.0 - abs(i) / (num_v + 2))))
            col = secondary if i == 0 else accent
            draw.line((cx + i * 2.5 * s, horizon_y, bx, h), fill=(*col, alpha), width=line_w)

        # Continuously scrolling horizontal depth lines (exponential perspective)
        num_h = 14
        scroll = (t * (0.55 + audio * 0.25)) % 1.0
        floor_h = h - horizon_y
        for i in range(num_h):
            z = (i + scroll) / num_h
            # Quadratic perspective mapping for smooth acceleration toward viewer
            y = horizon_y + (z * z) * floor_h
            alpha = int(min(155, 22 + z * 115 + audio * 28))
            width_px = max(1, int(round((1.0 if z < 0.6 else 1.8) * s)))
            col = mix_rgb(accent, secondary, z * 0.45)
            draw.line((0, int(y), w, int(y)), fill=(*col, alpha), width=width_px)

        # Rising floating particles
        ex = self.state.extras
        px_arr = ex["px"]
        py_arr = ex["py"]
        pspd = ex["pspeed"]
        prad = ex["prad"]
        pph = ex["pphase"]
        pcol = ex["pcol"]
        for i in range(len(px_arr)):
            x = (px_arr[i] + math.sin(t * 0.7 + pph[i]) * 0.025) * w
            y = ((py_arr[i] - t * pspd[i]) % 1.0) * h
            r = prad[i] * s * (1.0 + audio * 0.35)
            col = secondary if pcol[i] > 0.62 else accent
            twinkle = 0.55 + 0.45 * math.sin(t * 2.2 + pph[i])
            a_core = int(170 * twinkle)
            a_halo = int(52 * twinkle)
            draw.ellipse((x - r * 2.2, y - r * 2.2, x + r * 2.2, y + r * 2.2), fill=(*col, a_halo))
            draw.ellipse((x - r, y - r, x + r, y + r), fill=(*col, a_core))

    # ------------------------------------------------------------------
    # Style 2: light_beams (studio_crimson)
    # ------------------------------------------------------------------
    def _draw_light_beams(
        self,
        draw: ImageDraw.ImageDraw,
        w: int,
        h: int,
        t: float,
        audio: float,
    ) -> None:
        accent = self.theme.accent_rgb
        secondary = self.theme.secondary_rgb
        ex = self.state.extras

        # Sweeping volumetric diagonal beams
        bx_arr = ex["beam_base_x"]
        bw_arr = ex["beam_width"]
        bs_arr = ex["beam_speed"]
        bp_arr = ex["beam_phase"]
        bk_arr = ex["beam_skew"]
        for i in range(len(bx_arr)):
            sway = math.sin(t * bs_arr[i] + bp_arr[i]) * 0.14
            top_x = (bx_arr[i] + sway) * w
            beam_w = bw_arr[i] * w * (1.0 + audio * 0.20)
            skew_x = bk_arr[i] * w + math.cos(t * bs_arr[i] * 0.7 + bp_arr[i]) * w * 0.08
            col = accent if i % 2 == 0 else secondary
            intensity = 0.5 + 0.5 * math.sin(t * (bs_arr[i] * 1.1) + bp_arr[i] * 1.3)
            alpha_outer = int((18 + 20 * intensity) * (1.0 + audio * 0.5))
            alpha_inner = int((26 + 28 * intensity) * (1.0 + audio * 0.6))

            poly_outer = [
                (top_x - beam_w * 0.6, -10),
                (top_x + beam_w * 0.6, -10),
                (top_x + skew_x + beam_w * 1.1, h + 10),
                (top_x + skew_x - beam_w * 0.3, h + 10),
            ]
            poly_inner = [
                (top_x - beam_w * 0.22, -10),
                (top_x + beam_w * 0.22, -10),
                (top_x + skew_x + beam_w * 0.6, h + 10),
                (top_x + skew_x + beam_w * 0.05, h + 10),
            ]
            draw.polygon(poly_outer, fill=(*col, min(110, alpha_outer)))
            draw.polygon(poly_inner, fill=(*col, min(130, alpha_inner)))

        # Diffused bottom reactive spectrum bars
        bar_ph = ex["bar_phase"]
        bar_fr = ex["bar_freq"]
        bar_bs = ex["bar_base"]
        n_bars = len(bar_ph)
        slot_w = w / n_bars
        gap = max(2.0, slot_w * 0.24)
        max_bar_h = h * (0.28 + audio * 0.16)
        for i in range(n_bars):
            wave = 0.5 + 0.5 * math.sin(t * bar_fr[i] + bar_ph[i])
            wave2 = 0.5 + 0.5 * math.cos(t * (bar_fr[i] * 0.63) - i * 0.35)
            lvl = bar_bs[i] * 0.45 + wave * 0.35 + wave2 * 0.20
            lvl = lvl * (0.55 + audio * 0.95)
            bh = max(6.0, lvl * max_bar_h)
            x0 = i * slot_w + gap * 0.5
            x1 = (i + 1) * slot_w - gap * 0.5
            y0 = h - bh
            col = mix_rgb(accent, secondary, i / max(1, n_bars - 1))
            draw.rectangle((x0, y0, x1, h), fill=(*col, int(55 + lvl * 65)))
            draw.rectangle((x0, y0, x1, y0 + 3), fill=(*secondary, int(95 + lvl * 90)))

    # ------------------------------------------------------------------
    # Style 3: aurora_waves (electric_cobalt)
    # ------------------------------------------------------------------
    def _draw_aurora_waves(
        self,
        draw: ImageDraw.ImageDraw,
        w: int,
        h: int,
        t: float,
        audio: float,
    ) -> None:
        accent = self.theme.accent_rgb
        secondary = self.theme.secondary_rgb
        ex = self.state.extras

        # Soft drifting bokeh orbs
        ox = ex["ox"]
        oy = ex["oy"]
        orad = ex["orad"]
        ospd = ex["ospeed"]
        oph = ex["ophase"]
        ocol = ex["ocol"]
        min_dim = min(w, h)
        for i in range(len(ox)):
            cx = (ox[i] + math.sin(t * ospd[i] + oph[i]) * 0.06) * w
            cy = (oy[i] + math.cos(t * ospd[i] * 0.8 + oph[i]) * 0.05) * h
            r = orad[i] * min_dim * (1.0 + audio * 0.14)
            col = accent if ocol[i] < 0.55 else secondary
            draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(*col, 24))
            draw.ellipse((cx - r * 0.58, cy - r * 0.58, cx + r * 0.58, cy + r * 0.58), fill=(*col, 32))

        # Flowing multi-band sinusoidal aurora ribbons
        xs_norm = ex["xs_norm"]
        bands = [
            (0.32, 0.065, 1.0, 0.0, accent, 0.19, 44),
            (0.50, 0.080, -0.82, 2.1, secondary, 0.18, 38),
            (0.68, 0.060, 1.15, 4.0, mix_rgb(accent, secondary, 0.45), 0.16, 40),
        ]
        for y_base, amp, spd, phase, col, thickness, alpha in bands:
            amp_px = amp * h * (1.0 + audio * 0.42)
            thick_px = thickness * h
            top_pts: list[tuple[float, float]] = []
            bot_pts: list[tuple[float, float]] = []
            for xn in xs_norm:
                x = float(xn * w)
                y_off = (
                    math.sin(xn * math.tau * 1.15 + t * spd + phase) * amp_px
                    + math.cos(xn * math.tau * 2.1 - t * spd * 0.65 + phase) * amp_px * 0.35
                )
                yt = y_base * h + y_off
                yb = yt + thick_px * (0.75 + 0.25 * math.sin(xn * math.pi))
                top_pts.append((x, yt))
                bot_pts.append((x, yb))
            poly = top_pts + list(reversed(bot_pts))
            draw.polygon(poly, fill=(*col, min(115, int(alpha * (1.0 + audio * 0.45)))))
            # Bright glowing upper ridge line
            draw.line(top_pts, fill=(*col, min(195, int(alpha * 2.8 + 30))), width=max(3, int(min(w, h) / 220)))

    # ------------------------------------------------------------------
    # Style 4: sonar_rings (sunset_amber)
    # ------------------------------------------------------------------
    def _draw_sonar_rings(
        self,
        draw: ImageDraw.ImageDraw,
        w: int,
        h: int,
        t: float,
        audio: float,
    ) -> None:
        accent = self.theme.accent_rgb
        secondary = self.theme.secondary_rgb
        cx = w * 0.5
        cy = h * 0.48
        max_r = math.hypot(w, h) * 0.62

        # Soft radar sweep sector rotating continuously
        sweep_deg = (t * 42.0) % 360.0
        sweep_r = min(w, h) * 0.56
        bbox = (cx - sweep_r, cy - sweep_r, cx + sweep_r, cy + sweep_r)
        draw.pieslice(bbox, start=sweep_deg - 42, end=sweep_deg, fill=(*accent, 22))
        draw.pieslice(bbox, start=sweep_deg - 10, end=sweep_deg, fill=(*secondary, 44))

        # Expanding concentric sonar rings
        s = max(1.0, min(w, h) / 540.0)
        n_rings = 6
        speed = 0.24 + audio * 0.08
        for i in range(n_rings):
            p = (t * speed + i / n_rings) % 1.0
            r = p * max_r
            fade = (1.0 - p) ** 1.35
            alpha = int(fade * (150 + audio * 55))
            if alpha <= 4 or r < 4:
                continue
            col = mix_rgb(secondary, accent, p)
            ring_w = max(2, int(round(3.2 * s * (1.0 - p * 0.55))))
            draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(*col, min(210, alpha)), width=ring_w)

        # Subtle center pulse core
        core_r = min(w, h) * (0.045 + 0.015 * math.sin(t * 3.0) + audio * 0.025)
        draw.ellipse((cx - core_r * 2.1, cy - core_r * 2.1, cx + core_r * 2.1, cy + core_r * 2.1), fill=(*accent, 34))
        draw.ellipse((cx - core_r, cy - core_r, cx + core_r, cy + core_r), fill=(*secondary, 78))

        # Fine diagonal speed lines drifting across canvas
        ex = self.state.extras
        sl_x = ex["sl_x"]
        sl_y = ex["sl_y"]
        sl_len = ex["sl_len"]
        sl_spd = ex["sl_speed"]
        sl_a = ex["sl_alpha"]
        diag_dx = 0.72
        diag_dy = -0.69
        min_dim = min(w, h)
        for i in range(len(sl_x)):
            travel = (t * sl_spd[i]) % 1.5
            x0 = ((sl_x[i] + travel * 0.55) % 1.35 - 0.15) * w
            y0 = ((sl_y[i] - travel * 0.55) % 1.35 - 0.15) * h
            length = sl_len[i] * min_dim
            x1 = x0 + diag_dx * length
            y1 = y0 + diag_dy * length
            col = secondary if i % 3 == 0 else accent
            draw.line((x0, y0, x1, y1), fill=(*col, int(sl_a[i] * 170)), width=1)

    # ------------------------------------------------------------------
    # Style 5: geo_float (arctic_minimal — CLEAN LIGHT MODE)
    # ------------------------------------------------------------------
    def _draw_geo_float(
        self,
        draw: ImageDraw.ImageDraw,
        w: int,
        h: int,
        t: float,
        audio: float,
    ) -> None:
        accent = self.theme.accent_rgb
        secondary = self.theme.secondary_rgb
        white = (255, 255, 255)
        ex = self.state.extras
        min_dim = min(w, h)

        gx = ex["gx"]
        gy = ex["gy"]
        gsize = ex["gsize"]
        gspd = ex["gspeed"]
        grot_s = ex["grot_spd"]
        grot0 = ex["grot0"]
        gph = ex["gphase"]
        gkind = ex["gkind"]
        gcol = ex["gcolor"]
        gfill = ex["gfilled"]

        for i in range(len(gx)):
            cx = (gx[i] + math.sin(t * 0.45 + gph[i]) * 0.035) * w
            cy = ((gy[i] - t * gspd[i] * 0.4) % 1.24 - 0.12) * h
            r = gsize[i] * min_dim * (1.0 + audio * 0.08)
            ang = grot0[i] + t * grot_s[i]
            if gcol[i] < 0.48:
                base_col = accent
                alpha_fill = 28
                alpha_edge = 72
            elif gcol[i] < 0.78:
                base_col = secondary
                alpha_fill = 22
                alpha_edge = 62
            else:
                base_col = white
                alpha_fill = 95
                alpha_edge = 135

            kind = int(gkind[i])
            if kind == 0:
                if gfill[i]:
                    draw.ellipse(
                        (cx - r, cy - r, cx + r, cy + r),
                        fill=(*base_col, alpha_fill),
                        outline=(*base_col, alpha_edge),
                        width=2,
                    )
                else:
                    draw.ellipse(
                        (cx - r, cy - r, cx + r, cy + r),
                        outline=(*base_col, alpha_edge + 20),
                        width=3,
                    )
            else:
                sides = 6 if kind == 1 else (4 if kind == 2 else 3)
                pts = [
                    (
                        cx + math.cos(ang + k * math.tau / sides) * r,
                        cy + math.sin(ang + k * math.tau / sides) * r,
                    )
                    for k in range(sides)
                ]
                if gfill[i]:
                    draw.polygon(pts, fill=(*base_col, alpha_fill), outline=(*base_col, alpha_edge))
                else:
                    draw.polygon(pts, outline=(*base_col, alpha_edge + 18))
                    # Thick clean ring stroke
                    draw.line(pts + [pts[0]], fill=(*base_col, alpha_edge + 18), width=2)

    # ------------------------------------------------------------------
    # Style 6: constellation (neon_violet)
    # ------------------------------------------------------------------
    def _draw_constellation(
        self,
        draw: ImageDraw.ImageDraw,
        w: int,
        h: int,
        t: float,
        audio: float,
    ) -> None:
        accent = self.theme.accent_rgb
        secondary = self.theme.secondary_rgb
        ex = self.state.extras

        # Twinkling faint background star dust
        s = max(1.0, min(w, h) / 540.0)
        stx = ex["stx"]
        sty = ex["sty"]
        stph = ex["stph"]
        star_r = max(1.2, 1.1 * s)
        for i in range(len(stx)):
            tw = 0.4 + 0.6 * math.sin(t * 2.4 + stph[i])
            x = stx[i] * w
            y = sty[i] * h
            draw.ellipse((x - star_r, y - star_r, x + star_r, y + star_r), fill=(250, 245, 255, int(115 * tw)))

        # Compute animated node positions vectorized in NumPy
        xs = (ex["cx"] + np.sin(t * ex["cfreq_x"] + ex["cph_x"]) * ex["camp_x"]) * w
        ys = (ex["cy"] + np.cos(t * ex["cfreq_y"] + ex["cph_y"]) * ex["camp_y"]) * h

        max_dist = min(w, h) * 0.28
        max_dist2 = max_dist * max_dist

        dx = xs[:, None] - xs[None, :]
        dy = ys[:, None] - ys[None, :]
        d2 = dx * dx + dy * dy

        # Draw upper-triangle edges within max_dist
        edge_w = max(1, int(round(s * 0.9)))
        ii, jj = np.nonzero((d2 < max_dist2) & (np.triu(np.ones_like(d2, dtype=bool), k=1)))
        for idx in range(len(ii)):
            i = int(ii[idx])
            j = int(jj[idx])
            dist = math.sqrt(float(d2[i, j]))
            fade = 1.0 - (dist / max_dist)
            alpha = int(fade * fade * (135 + audio * 60))
            if alpha <= 6:
                continue
            mix_t = 0.5 * (float(ex["ccol"][i]) + float(ex["ccol"][j]))
            col = mix_rgb(accent, secondary, mix_t)
            draw.line((float(xs[i]), float(ys[i]), float(xs[j]), float(ys[j])), fill=(*col, min(210, alpha)), width=edge_w)

        # Draw glowing nodes
        crad = ex["crad"]
        ccol = ex["ccol"]
        for i in range(len(xs)):
            x = float(xs[i])
            y = float(ys[i])
            r = float(crad[i]) * s * (1.0 + audio * 0.28)
            col = secondary if ccol[i] > 0.58 else accent
            draw.ellipse((x - r * 2.8, y - r * 2.8, x + r * 2.8, y + r * 2.8), fill=(*col, 42))
            draw.ellipse((x - r * 1.4, y - r * 1.4, x + r * 1.4, y + r * 1.4), fill=(*col, 118))
            draw.ellipse((x - r * 0.65, y - r * 0.65, x + r * 0.65, y + r * 0.65), fill=(250, 245, 255, 220))


__all__ = [
    "BackgroundRenderer",
    "BackgroundState",
]
