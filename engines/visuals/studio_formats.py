from __future__ import annotations

import html
import json
import logging
from pathlib import Path

from PIL import Image

from core.config import EngineConfig
from core.models import Storyboard, VideoFormat, VoiceClip
from core.truth_base import AppTruth
from engines.scripts.showcase_scripts import ShowcaseBeat, ShowcasePlan
from engines.visuals.hyperframes_composer import (
    HyperFramesProject,
    _build_subtitle_chunks,
    _copy_runtime,
    _prepare_app_media,
)

logger = logging.getLogger("ntm_engine.studio_formats")

# Exact normalized (x0, y0, x1, y1) real UI panel crops verified against v0.3 screenshots
UI_CROP_BOXES: dict[str, dict[str, tuple[float, float, float, float]]] = {
    "clipcut": {
        "presets": (0.595, 0.135, 0.990, 0.515),     # PRESET DE EXPORTACIÓN (Discord <10 MB, WhatsApp <25 MB, GIF HD)
        "transform": (0.595, 0.525, 0.990, 0.935),   # TRANSFORMACIÓN Y AUDIO PRO (9:16, Velocidad, Volumen)
    },
    "safetune": {
        "profiles": (0.235, 0.190, 0.990, 0.955),    # 5 Perfiles Curados (PC Modesta, Anti-IA, Gaming, Ultra Clean)
        "topbar": (0.235, 0.045, 0.990, 0.205),      # Estado / CPU / RAM / 37.2 MB
    },
    "streamlite": {
        "controls": (0.010, 0.635, 0.990, 0.985),    # MEZCLADOR DE AUDIO + RENDIMIENTO + CONTROLES
    },
}


def _esc(text: str) -> str:
    return html.escape(str(text or ""), quote=True)


def _generate_ui_crops(app_key: str, primary_shot_abs: Path | None, hf_assets: Path) -> dict[str, str]:
    """Generate crisp, exact Pillow crops of real app panels (zero black voids, zero clipped buttons)."""
    crops: dict[str, str] = {}
    if primary_shot_abs is None or not primary_shot_abs.is_file():
        return crops
    spec = UI_CROP_BOXES.get(app_key, {})
    if not spec:
        return crops
    out_dir = hf_assets / f"crops_{app_key}"
    out_dir.mkdir(parents=True, exist_ok=True)
    with Image.open(primary_shot_abs) as im:
        im_w, im_h = im.size
        for crop_name, (x0, y0, x1, y1) in spec.items():
            box = (
                max(0, int(round(x0 * im_w))),
                max(0, int(round(y0 * im_h))),
                min(im_w, int(round(x1 * im_w))),
                min(im_h, int(round(y1 * im_h))),
            )
            dst = out_dir / f"crop_{crop_name}.png"
            cropped = im.crop(box)
            # Upscale crisply if needed so macro panels look sharp at 1080p
            if cropped.width < 920:
                scale = 960.0 / max(1, cropped.width)
                cropped = cropped.resize(
                    (int(round(cropped.width * scale)), int(round(cropped.height * scale))),
                    Image.Resampling.LANCZOS,
                )
            cropped.save(dst, format="PNG")
            crops[crop_name] = f"assets/crops_{app_key}/{dst.name}"
    return crops


def _svg_cursor(cid: str, accent: str) -> str:
    return (
        f'<svg id="{cid}" class="sf-cursor" viewBox="0 0 64 64" width="76" height="76" aria-hidden="true">'
        f'<path d="M10 6 L10 52 L22 40 L31 58 L39 54 L30 37 L46 37 Z" '
        f'fill="#FFFFFF" stroke="#0B0D12" stroke-width="4.4" stroke-linejoin="round"/>'
        f'<circle cx="13" cy="10" r="3.6" fill="{accent}"/></svg>'
    )


def _svg_check(color: str, size: int = 56) -> str:
    return (
        f'<svg viewBox="0 0 64 64" width="{size}" height="{size}" aria-hidden="true">'
        f'<circle cx="32" cy="32" r="26" fill="{color}" stroke="#0B0D12" stroke-width="4"/>'
        f'<path d="M19 33 L28 42 L46 22" fill="none" stroke="#FFFFFF" stroke-width="6" '
        f'stroke-linecap="round" stroke-linejoin="round"/></svg>'
    )


def _svg_shield(color: str, size: int = 112) -> str:
    return (
        f'<svg viewBox="0 0 96 96" width="{size}" height="{size}" aria-hidden="true">'
        f'<path d="M48 8 L82 22 V48 C82 70 66 82 48 88 C30 82 14 70 14 48 V22 Z" '
        f'fill="{color}" stroke="#0B0D12" stroke-width="5" stroke-linejoin="round"/>'
        f'<path d="M32 48 L44 60 L66 36" fill="none" stroke="#FFFFFF" stroke-width="7" '
        f'stroke-linecap="round" stroke-linejoin="round"/></svg>'
    )


def _svg_warn(color: str = "#FACC15", size: int = 72) -> str:
    return (
        f'<svg viewBox="0 0 64 64" width="{size}" height="{size}" aria-hidden="true">'
        f'<path d="M32 8 L58 54 H6 Z" fill="{color}" stroke="#0B0D12" stroke-width="4.5" stroke-linejoin="round"/>'
        f'<line x1="32" y1="24" x2="32" y2="39" stroke="#0B0D12" stroke-width="5.5" stroke-linecap="round"/>'
        f'<circle cx="32" cy="47" r="3.4" fill="#0B0D12"/></svg>'
    )


def _svg_undo(color: str, size: int = 46) -> str:
    return (
        f'<svg viewBox="0 0 48 48" width="{size}" height="{size}" aria-hidden="true">'
        f'<path d="M14 18 H30 C37 18 40 23 40 29 C40 35 35 38 28 38 H18" fill="none" stroke="{color}" stroke-width="5" stroke-linecap="round"/>'
        f'<path d="M18 10 L9 18 L18 26" fill="none" stroke="{color}" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/></svg>'
    )


def _beat_windows(beats: list[ShowcaseBeat], voice_clips: list[VoiceClip], total_duration_s: float) -> list[tuple[ShowcaseBeat, float, float]]:
    clip_map = {vc.scene_index: vc for vc in voice_clips}
    starts: list[float] = []
    for i, b in enumerate(beats):
        if i == 0:
            starts.append(0.0)
        elif b.index in clip_map:
            starts.append(max(starts[-1] + 0.5, round(float(clip_map[b.index].start_s) - 0.08, 3)))
        else:
            prev_len = max(2.8, len(beats[i - 1].narration.split()) / 2.8)
            starts.append(round(starts[-1] + prev_len, 3))
    out: list[tuple[ShowcaseBeat, float, float]] = []
    for i, b in enumerate(beats):
        s = starts[i]
        e = starts[i + 1] if (i + 1 < len(beats)) else round(total_duration_s, 3)
        if e <= s + 0.35:
            e = s + 0.6
        out.append((b, s, e))
    return out


def _spark_burst_html(bid: str, color: str) -> str:
    """12-ray high-impact neon + white burst radiating from exact click/impact center."""
    rays = []
    for i in range(12):
        ang = i * 30
        ray_col = color if (i % 2 == 0) else "#FFFFFF"
        rays.append(
            f'<div class="sf-ray" style="background:{ray_col};color:{ray_col};'
            f'transform:rotate({ang}deg) translateY(-54px);"></div>'
        )
    return f'<div id="{bid}" class="sf-burst" aria-hidden="true">{"".join(rays)}</div>'


def _kinetic_words_html(text: str, id_prefix: str) -> str:
    """Wrap each word so headlines slam in word-by-word with tight kinetic timing."""
    words = str(text or "").split()
    return " ".join(
        f'<span class="kw" id="{id_prefix}-w{wi}">{_esc(wd)}</span>'
        for wi, wd in enumerate(words)
    )


def _ji_fx_layers_html(idx: int, flash_color: str = "rgba(56,189,248,0.45)") -> str:
    """Live animated cyber-grid, sweeping diagonal light beam, and full-screen impact flash."""
    return (
        f'<div class="ji-grid-bg" id="ji-grid-{idx}" aria-hidden="true"></div>'
        f'<div class="ji-beam" id="ji-beam-{idx}" aria-hidden="true"></div>'
        f'<div class="sf-flash-overlay" id="ji-fl-{idx}" '
        f'style="background:radial-gradient(circle at 50% 48%, {flash_color} 0%, rgba(255,255,255,0.0) 70%);" '
        f'aria-hidden="true"></div>'
    )


def _ji_fx_layers_js(idx: int, f0: int, f1: int) -> list[str]:
    """Keep background grid & diagonal light beam continuously moving across the whole beat."""
    return [
        f"M.kf('#ji-grid-{idx}', 'y', [[{f0}, 0, 'cruise'], [{f1}, 72, 'cruise']]);",
        f"M.kf('#ji-beam-{idx}', 'x', [[{f0}, -900, 'cruise'], [{f1}, 1250, 'cruise']]);",
    ]


def _ambient_sparks_html(idx: int, accent: str, sec: str, is_light: bool = False) -> str:
    """10 energetic floating micro-elements so every frame feels intensely alive."""
    pts = [
        (5, 16, 18, accent, 14),
        (92, 20, 18, sec, -16),
        (9, 60, 16, "#111827" if is_light else "#FFFFFF", 22),
        (90, 56, 20, accent, -12),
        (16, 30, 14, sec, 18),
        (85, 34, 15, accent, -20),
        (12, 46, 12, accent, 8),
        (88, 44, 13, sec, -10),
        (24, 12, 12, sec, 24),
        (76, 12, 12, accent, -24),
    ]
    return "\n".join(
        f'<div id="spk-{idx}-{k}" class="sf-spark" '
        f'style="left:{px}%;top:{py}%;width:{sz}px;height:{sz}px;background:{col};opacity:{0.56 if is_light else 0.48};transform:rotate({rot}deg);" '
        f'aria-hidden="true"></div>'
        for k, (px, py, sz, col, rot) in enumerate(pts)
    )


def _spark_drift_js(idx: int, f0: int, f1: int) -> list[str]:
    return [
        f"D.livingDrift(M, '#spk-{idx}-{k}', {f0}, {f1}, {14 + (k % 3) * 8}, {20 + (k % 2) * 12}, {28 if k % 2 == 0 else -28}, {0.14 + (k % 3) * 0.03:.3f});"
        for k in range(10)
    ]


def _sheen_js(sel: str, f0: int, f1: int) -> str:
    """Sweeping diagonal light sheen crossing UI cards for continuous premium polish."""
    mid = f0 + max(18, int((f1 - f0) * 0.45))
    return (
        f"M.kf('{sel}', 'x', [[{f0}, -1100, 'cruise'], [{mid}, 1100, 'softInOut'], "
        f"[{mid + 4}, -1100, 'cruise'], [{f1}, 1100, 'softInOut']]);"
    )


def _build_beat_html_js(
    beat: ShowcaseBeat,
    plan: ShowcasePlan,
    start_s: float,
    end_s: float,
    fps: int,
    w: int,
    h: int,
    shot_rel: str | None,
    crops: dict[str, str],
    demo_frames: list[str],
    is_last: bool,
) -> tuple[str, str, list[dict[str, object]]]:
    idx = beat.index
    f0 = int(round(start_s * fps))
    f1 = int(round(end_s * fps))
    dur_f = max(20, f1 - f0)
    k = beat.beat_kind
    accent = plan.accent_hex
    sec = plan.secondary_hex
    app_w = int(w * 0.94)
    crop_src = crops.get(beat.crop_key, shot_rel or "") if beat.crop_key else (shot_rel or "")

    sparks = _ambient_sparks_html(idx, accent, sec, beat.is_light_bg)
    js: list[str] = [f"M.show('#scene-{idx}', {f0}, {f1 if not is_last else 'Infinity'});"]
    js.extend(_spark_drift_js(idx, f0, f1))
    sfx_ev: list[dict[str, object]] = []

    def _sfx(name: str, frame: int, gain_db: float = -1.0) -> None:
        sfx_ev.append({"sfx": name, "t_s": round(max(0.0, frame / float(fps)), 3), "gain_db": gain_db, "scene_index": idx, "scene_id": beat.scene_id})

    if idx > 0:
        js.append(f"M.mark({f0}, 'cut', 'beat_{idx}_{k}');")
        _sfx("swipe", f0, -1.0)

    # ==================================================================
    # FORMAT A: pulso_editorial (SafeTune) — HYPER-KINETIC DOPAMINE v4.3
    # ==================================================================
    if k == "split_pain_vs_speed":
        err_f = f0 + 28
        pop2_f = min(f1 - 18, f0 + max(56, int(dur_f * 0.54)))
        for tf in range(f0 + 6, err_f, 5):
            _sfx("tick", tf, 0.5)
        html_body = f"""
        <div class="pe-split-wrap" id="wrap-{idx}">
          {_ji_fx_layers_html(idx, "rgba(244,63,94,0.52)")}
          {sparks}
          <div class="pe-card-pain" id="pe-pain-{idx}" data-ui="1">
            <div class="pe-alert-tag">⚠ Windows saturado</div>
            <div class="pe-pain-title">Lento y lleno de anuncios</div>
            <div class="pe-bar-track"><div class="pe-bar-red" id="pe-bar-{idx}"></div></div>
          </div>
          <div class="pe-clean-title" id="pe-clean-{idx}">{_kinetic_words_html("¿Y miedo a romper tu PC?", f"pe-cl-{idx}")}</div>
          <div class="pe-safe-badge" id="pe-sb-{idx}" data-ui="1">38 TWEAKS REVERSIBLES</div>
          <div class="sf-ripple" id="pe-erip-{idx}" style="border-color:#F43F5E;"></div>
          {_spark_burst_html(f"pe-ebr-{idx}", "#F43F5E")}
        </div>
        """
        js += _ji_fx_layers_js(idx, f0, f1) + [
            f"D.squashLand(M, '#pe-pain-{idx}', {f0}, {{ dropY: -50, enterFrames: 7 }});",
            f"M.kf('#pe-bar-{idx}', 'scaleX', [[{f0 + 4}, 0.20, 'cruise'], [{err_f - 1}, 0.96, 'whip']]);",
            f"D.screenFlash(M, '#ji-fl-{idx}', {err_f}, 0.36);",
            f"D.cameraPunch(M, '#scene-{idx}', {err_f}, 14);",
            f"D.rippleBurst(M, '#pe-erip-{idx}', {err_f + 1}, {int(w * 0.5)}, {int(h * 0.30)}, 240);",
            f"D.spawnClickBurst(M, '#pe-ebr-{idx}', {err_f + 1}, {int(w * 0.5)}, {int(h * 0.30)});",
            f"M.kf('#pe-pain-{idx}', 'x', [[{err_f}, 0, 'cruise'], [{err_f + 2}, -22, 'cruise'], [{err_f + 4}, 22, 'cruise'], [{err_f + 6}, -12, 'cruise'], [{err_f + 8}, 0, 'softLand']]);",
            f"D.overlapGroup(M, '#pe-cl-{idx} .kw', {f0 + 18}, 4, {{ fromY: 36, fromScale: 1.42, frames: 6 }});",
            f"D.oversizeArrival(M, '#pe-sb-{idx}', {pop2_f}, 1.85, {{ frames: 7, fromRotation: -3, ease: 'crashIn' }});",
            f"D.pulseBeacon(M, '#pe-sb-{idx}', {pop2_f + 9}, {f1}, 14, 1.08);",
            f"D.screenFlash(M, '#ji-fl-{idx}', {pop2_f + 1}, 0.24);",
            f"D.cameraPunch(M, '#scene-{idx}', {pop2_f + 1}, 9);",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 8, 0.45, 0.12);",
        ]
        _sfx("slam", f0 + 1, 1.0)
        _sfx("error", err_f, 1.5)
        _sfx("slam", err_f + 1, 1.5)
        _sfx("pop", pop2_f, 1.5)
        _sfx("ding", pop2_f + 2, 1.0)

    elif k == "app_full_hero":
        badge_list = beat.badges[:3]
        badges = "".join(
            f'<div class="pe-chip" id="pe-ch-{idx}-{bi}" data-ui="1">{_esc(b)}</div>'
            for bi, b in enumerate(badge_list)
        )
        eq_bars = "".join(
            f'<div class="ji-eq-bar" id="pe-eq-{idx}-{ei}" style="background:{accent if ei % 2 == 0 else sec};"></div>'
            for ei in range(16)
        )
        b_times = [
            f0 + min(24, int(dur_f * 0.24)),
            f0 + min(52, int(dur_f * 0.50)),
            f0 + min(80, int(dur_f * 0.74)),
        ]
        html_body = f"""
        <div class="sf-stage pe-dark-stage" id="wrap-{idx}">
          {_ji_fx_layers_html(idx, "rgba(16,185,129,0.50)")}
          {sparks}
          <div class="pe-hero-halo" id="pe-hl-{idx}" aria-hidden="true"></div>
          <div class="pe-hero-head" id="pe-hh-{idx}"><span class="c-emerald">{_esc(beat.headline)}</span></div>
          <div class="pe-hero-sub" id="pe-hs-{idx}">{_kinetic_words_html(beat.subtext, f"pe-hs-{idx}")}</div>
          <div class="pe-app-shell sf-sheen-host" id="pe-app-{idx}" data-ui="captured" style="width:{app_w}px;">
            <img class="sf-app-img" src="{shot_rel or ''}" alt="SafeTune" />
            <div class="ji-eq-row" aria-hidden="true">{eq_bars}</div>
            <div class="sf-sheen" id="pe-shn-{idx}" aria-hidden="true"></div>
          </div>
          <div class="pe-chip-row" id="pe-chips-{idx}">{badges}</div>
          {_spark_burst_html(f"pe-hbr0-{idx}", accent)}
          {_spark_burst_html(f"pe-hbr1-{idx}", sec)}
          {_spark_burst_html(f"pe-hbr2-{idx}", "#22C55E")}
        </div>
        """
        js += _ji_fx_layers_js(idx, f0, f1) + [
            f"D.screenFlash(M, '#ji-fl-{idx}', {f0}, 0.34);",
            f"D.oversizeArrival(M, '#pe-hh-{idx}', {f0}, 1.78, {{ frames: 7, ease: 'crashIn' }});",
            f"D.pulseBeacon(M, '#pe-hl-{idx}', {f0}, {f1}, 22, 1.22);",
            f"D.overlapGroup(M, '#pe-hs-{idx} .kw', {f0 + 4}, 3, {{ fromY: 22, fromScale: 1.25, frames: 6 }});",
            f"D.squashLand(M, '#pe-app-{idx}', {f0 + 4}, {{ dropY: 75, enterFrames: 8 }});",
            f"M.kf('#pe-app-{idx}', 'scale', [[{f0 + 13}, 1.0, 'cruise'], [{f1}, 1.07, 'cruise']]);",
            _sheen_js(f"#pe-shn-{idx}", f0 + 8, f1),
            f"D.cameraPunch(M, '#scene-{idx}', {f0 + 2}, 10);",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.11);",
        ]
        for ei in range(16):
            kfs = []
            step_f = max(4, (f1 - f0) // 10)
            for si, sf in enumerate(range(f0, f1 + 1, step_f)):
                hv = 0.25 + 0.75 * abs(((ei * 7 + si * 5) % 11) / 10.0)
                kfs.append(f"[{sf}, {hv:.2f}, 'softInOut']")
            if len(kfs) >= 2:
                js.append(f"M.kf('#pe-eq-{idx}-{ei}', 'scaleY', [{', '.join(kfs)}]);")
        _sfx("slam", f0 + 1, 1.5)
        _sfx("swipe", f0 + 4, 0.0)
        for bi in range(len(badge_list)):
            bt = b_times[bi]
            bx = int(w * (0.24 + bi * 0.26))
            by = int(h * 0.67)
            js += [
                f"D.oversizeArrival(M, '#pe-ch-{idx}-{bi}', {bt}, 2.0, {{ frames: 6, fromRotation: {-7 if bi % 2 == 0 else 7}, ease: 'crashIn' }});",
                f"D.spawnClickBurst(M, '#pe-hbr{bi}-{idx}', {bt + 1}, {bx}, {by});",
                f"D.cameraPunch(M, '#scene-{idx}', {bt + 1}, 8);",
            ]
            _sfx("pop" if bi < 2 else "ding", bt, 1.5)
            _sfx("slam", bt + 1, -0.5)

    elif k == "light_flash_macro_zoom":
        # EXACT grid-measured Pillow crop of SafeTune's 5 profiles:
        #   PC Modesta 'Cargar y simular'  -> left:87.5% top:28.5% width:10% height:9%
        #   Ultra Clean 'Cargar y simular' -> left:38.5% top:87%   width:9.5% height:8.5%
        c1 = f0 + max(18, int(dur_f * 0.28))
        c2 = f0 + max(38, int(dur_f * 0.60))
        html_body = f"""
        <div class="sf-stage pe-light-scene" id="wrap-{idx}">
          {_ji_fx_layers_html(idx, "rgba(16,185,129,0.42)")}
          {sparks}
          <div class="pe-flash-word" id="pe-fw-{idx}">{_kinetic_words_html(beat.headline, f"pe-fw-{idx}")}</div>
          <div class="pe-flash-sub" id="pe-fs-{idx}">{_esc(beat.subtext)}</div>
          <div class="sf-crop-card pe-crop-card sf-sheen-host" id="pe-mf-{idx}" data-ui="captured" style="width:{app_w}px;">
            <img class="sf-crop-img" src="{crop_src}" alt="SafeTune perfiles reales" />
            <div class="sf-focus-ring" id="pe-fr1-{idx}" style="left:87.5%;top:28.5%;width:10%;height:9%;border-color:{accent};"></div>
            <div class="sf-focus-ring" id="pe-fr2-{idx}" style="left:38.5%;top:87%;width:9.5%;height:8.5%;border-color:#059669;"></div>
            <div class="sf-ripple" id="pe-rip1-{idx}" style="border-color:{accent};"></div>
            <div class="sf-ripple" id="pe-rip1b-{idx}" style="border-color:#111827;"></div>
            {_spark_burst_html(f"pe-br1-{idx}", accent)}
            <div class="sf-ripple" id="pe-rip2-{idx}" style="border-color:#059669;"></div>
            <div class="sf-ripple" id="pe-rip2b-{idx}" style="border-color:#111827;"></div>
            {_spark_burst_html(f"pe-br2-{idx}", "#059669")}
            <div class="sf-sheen" id="pe-msh-{idx}" aria-hidden="true"></div>
            {_svg_cursor(f"pe-cur-{idx}", accent)}
          </div>
          <div class="sf-pill-row" id="pe-pr-{idx}">
            <div class="pe-tag-pill" id="pe-tp1-{idx}" data-ui="1">PC Modesta</div>
            <div class="pe-tag-pill" id="pe-tp2-{idx}" data-ui="1">Simular primero</div>
          </div>
        </div>
        """
        js += _ji_fx_layers_js(idx, f0, f1) + [
            f"D.overlapGroup(M, '#pe-fw-{idx} .kw', {f0}, 3, {{ fromY: 36, fromScale: 1.5, frames: 6 }});",
            f"D.squashLand(M, '#pe-mf-{idx}', {f0 + 4}, {{ dropY: 65, enterFrames: 7 }});",
            _sheen_js(f"#pe-msh-{idx}", f0 + 9, f1),
            f"D.oversizeArrival(M, '#pe-fr1-{idx}', {max(f0 + 4, c1 - 5)}, 1.32, {{ frames: 5, hideAt: {c2 - 3} }});",
            f"D.arcCursorToEl(M, '#pe-cur-{idx}', {{ x: 240, y: 520 }}, '#pe-fr1-{idx}', {f0 + 8}, {max(10, c1 - f0 - 8)}, {c1}, {{ rippleEl: '#pe-rip1-{idx}', rippleEl2: '#pe-rip1b-{idx}', burstEl: '#pe-br1-{idx}', rippleSize: 185, flashRing: '#pe-fr1-{idx}', flashFill: 'rgba(16,185,129,0.52)', flashGlow: '{accent}', screenFlashEl: '#ji-fl-{idx}', screenFlashPeak: 0.30, pressTarget: false }});",
            f"D.oversizeArrival(M, '#pe-tp1-{idx}', {c1 + 2}, 1.9, {{ frames: 6, fromRotation: -6, ease: 'crashIn' }});",
            f"D.cameraPunch(M, '#scene-{idx}', {c1 + 1}, 9);",
            f"D.oversizeArrival(M, '#pe-fr2-{idx}', {c2 - 5}, 1.32, {{ frames: 5 }});",
            f"D.arcCursorToEl(M, '#pe-cur-{idx}', {{ x: 760, y: 240 }}, '#pe-fr2-{idx}', {c1 + 8}, {max(10, c2 - c1 - 8)}, {c2}, {{ rippleEl: '#pe-rip2-{idx}', rippleEl2: '#pe-rip2b-{idx}', burstEl: '#pe-br2-{idx}', rippleSize: 185, flashRing: '#pe-fr2-{idx}', flashFill: 'rgba(16,185,129,0.56)', flashGlow: '#10B981', screenFlashEl: '#ji-fl-{idx}', screenFlashPeak: 0.34, hideAt: {f1}, pressTarget: false }});",
            f"D.oversizeArrival(M, '#pe-tp2-{idx}', {c2 + 2}, 1.9, {{ frames: 6, fromRotation: 6, ease: 'crashIn' }});",
            f"D.cameraPunch(M, '#scene-{idx}', {c2 + 1}, 10);",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.11);",
        ]
        _sfx("slam", f0 + 1, 1.0)
        _sfx("pop", f0 + 4, 0.5)
        _sfx("click", c1, 2.0)
        _sfx("ding", c1 + 2, 1.0)
        _sfx("click", c2, 2.0)
        _sfx("ding", c2 + 2, 1.0)

    elif k == "app_pan_showcase":
        # EXACT grid-measured button: Gaming Seguro 'Cargar y simular' -> left:38.5% top:58% width:9.5% height:8.5%
        chip_list = beat.badges[:3]
        chips = "".join(
            f'<div class="pe-tag-pill" id="pe-pt-{idx}-{ci}" data-ui="1">{_esc(b)}</div>'
            for ci, b in enumerate(chip_list)
        )
        c1 = f0 + max(18, int(dur_f * 0.34))
        c_times = [f0 + min(22, int(dur_f * 0.22)), c1 + 4, min(f1 - 14, c1 + max(24, int(dur_f * 0.34)))]
        html_body = f"""
        <div class="sf-stage pe-dark-stage" id="wrap-{idx}">
          {_ji_fx_layers_html(idx, "rgba(16,185,129,0.50)")}
          {sparks}
          <div class="pe-mid-head" id="pe-mh-{idx}">{_kinetic_words_html(beat.headline, f"pe-mh-{idx}")}</div>
          <div class="sf-crop-card pe-crop-dark sf-sheen-host" id="pe-pf-{idx}" data-ui="captured" style="width:{app_w}px;">
            <img class="sf-crop-img" src="{crop_src}" alt="SafeTune botones claros" />
            <div class="sf-focus-ring" id="pe-pfr-{idx}" style="left:38.5%;top:58%;width:9.5%;height:8.5%;border-color:{accent};"></div>
            <div class="sf-ripple" id="pe-prip-{idx}" style="border-color:{accent};"></div>
            <div class="sf-ripple" id="pe-prip2-{idx}" style="border-color:#FFFFFF;"></div>
            {_spark_burst_html(f"pe-pbr-{idx}", accent)}
            <div class="sf-sheen" id="pe-psh-{idx}" aria-hidden="true"></div>
            {_svg_cursor(f"pe-pcur-{idx}", accent)}
          </div>
          <div class="pe-tag-row" id="pe-tr-{idx}">{chips}</div>
          {_spark_burst_html(f"pe-tbr-{idx}", sec)}
        </div>
        """
        js += _ji_fx_layers_js(idx, f0, f1) + [
            f"D.overlapGroup(M, '#pe-mh-{idx} .kw', {f0}, 3, {{ fromY: 36, fromScale: 1.4, frames: 6 }});",
            f"D.squashLand(M, '#pe-pf-{idx}', {f0 + 3}, {{ dropY: -50, enterFrames: 8 }});",
            _sheen_js(f"#pe-psh-{idx}", f0 + 8, f1),
            f"D.oversizeArrival(M, '#pe-pfr-{idx}', {max(f0 + 4, c1 - 5)}, 1.32, {{ frames: 5 }});",
            f"D.arcCursorToEl(M, '#pe-pcur-{idx}', {{ x: 820, y: 180 }}, '#pe-pfr-{idx}', {f0 + 10}, {max(12, c1 - f0 - 10)}, {c1}, {{ rippleEl: '#pe-prip-{idx}', rippleEl2: '#pe-prip2-{idx}', burstEl: '#pe-pbr-{idx}', rippleSize: 190, flashRing: '#pe-pfr-{idx}', flashFill: 'rgba(16,185,129,0.52)', flashGlow: '{accent}', screenFlashEl: '#ji-fl-{idx}', screenFlashPeak: 0.34, hideAt: {f1}, pressTarget: false }});",
            f"D.cameraPunch(M, '#scene-{idx}', {c1 + 1}, 10);",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.11);",
        ]
        _sfx("pop", f0 + 3, 0.5)
        _sfx("click", c1, 2.0)
        _sfx("ding", c1 + 2, 1.0)
        for ci in range(len(chip_list)):
            ct = c_times[ci]
            js += [
                f"D.oversizeArrival(M, '#pe-pt-{idx}-{ci}', {ct}, 1.9, {{ frames: 6, fromRotation: {-6 if ci % 2 == 0 else 6}, ease: 'crashIn' }});",
            ]
            _sfx("pop" if ci < 2 else "ding", ct, 1.2)
        js.append(f"D.spawnClickBurst(M, '#pe-tbr-{idx}', {c_times[-1] + 1}, {int(w * 0.5)}, {int(h * 0.67)});")

    elif k == "rollback_shield_payoff":
        t_c1 = f0 + min(26, int(dur_f * 0.28))
        t_c2 = f0 + min(56, int(dur_f * 0.56))
        html_body = f"""
        <div class="sf-stage pe-light-scene" id="wrap-{idx}">
          {_ji_fx_layers_html(idx, "rgba(16,185,129,0.48)")}
          {sparks}
          <div class="pe-mid-head pe-ink-dark" id="pe-rh-{idx}">{_kinetic_words_html(beat.headline, f"pe-rh-{idx}")}</div>
          <div class="pe-shield-box" id="pe-sh-{idx}" data-ui="1">
            <div id="pe-shic-{idx}">{_svg_shield(accent, 148)}</div>
            <div class="pe-undo-row" id="pe-ur-{idx}">{_svg_undo("#111827", 50)}<span>{_esc(beat.subtext)}</span></div>
          </div>
          <div class="pe-proof-row" id="pe-pr-{idx}">
            <div class="pe-proof-chip" id="pe-pc1-{idx}" data-ui="1">✓ Copia automática</div>
            <div class="pe-proof-chip" id="pe-pc2-{idx}" data-ui="1">✓ 1 clic para volver</div>
          </div>
          {_spark_burst_html(f"pe-shbr-{idx}", accent)}
          <div class="sf-ripple" id="pe-shrip-{idx}" style="border-color:{accent};"></div>
        </div>
        """
        js += _ji_fx_layers_js(idx, f0, f1) + [
            f"D.overlapGroup(M, '#pe-rh-{idx} .kw', {f0}, 3, {{ fromY: 36, fromScale: 1.45, frames: 6 }});",
            f"D.squashLand(M, '#pe-sh-{idx}', {f0 + 4}, {{ dropY: -78, enterFrames: 8 }});",
            f"D.pulseBeacon(M, '#pe-shic-{idx}', {f0 + 14}, {f1}, 18, 1.09);",
            f"D.screenFlash(M, '#ji-fl-{idx}', {f0 + 12}, 0.34);",
            f"D.rippleBurst(M, '#pe-shrip-{idx}', {f0 + 12}, {int(w * 0.5)}, {int(h * 0.41)}, 250);",
            f"D.spawnClickBurst(M, '#pe-shbr-{idx}', {f0 + 12}, {int(w * 0.5)}, {int(h * 0.41)});",
            f"D.cameraPunch(M, '#scene-{idx}', {f0 + 12}, 11);",
            f"D.oversizeArrival(M, '#pe-pc1-{idx}', {t_c1}, 1.9, {{ frames: 6, fromRotation: -5, ease: 'crashIn' }});",
            f"D.oversizeArrival(M, '#pe-pc2-{idx}', {t_c2}, 1.9, {{ frames: 6, fromRotation: 5, ease: 'crashIn' }});",
            f"D.cameraPunch(M, '#scene-{idx}', {t_c2 + 1}, 8);",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 8, 0.4, 0.12);",
        ]
        _sfx("slam", f0 + 1, 1.0)
        _sfx("ding", f0 + 12, 1.5)
        _sfx("pop", t_c1, 1.2)
        _sfx("chime", t_c2, 1.2)

    elif k == "editorial_cta":
        click_f = f0 + max(26, int(dur_f * 0.56))
        pop_f = min(f1 - 10, click_f + 4)
        html_body = f"""
        <div class="sf-stage pe-dark-stage" id="wrap-{idx}">
          {_ji_fx_layers_html(idx, "rgba(16,185,129,0.58)")}
          {sparks}
          <div class="ji-cta-top-tag" id="pe-ctag-{idx}" data-ui="1">GRATIS EN GITHUB</div>
          <div class="pe-cta-q" id="pe-cq-{idx}">{_kinetic_words_html(beat.headline, f"pe-cq-{idx}")}</div>
          <div class="pe-cta-pill" id="pe-cpill-{idx}" data-ui="1">
            <span class="pe-dot-live" aria-hidden="true"></span>
            <span>{_esc(beat.badges[0] if beat.badges else plan.github_url)}</span>
          </div>
          <div class="pe-cta-note" id="pe-cn-{idx}">{_esc(beat.subtext)}</div>
          <div class="ji-cta-boom" id="pe-cbm-{idx}" data-ui="1">¡GRATIS Y OPEN SOURCE!</div>
          <div class="sf-ripple" id="pe-crip-{idx}" style="border-color:{accent};"></div>
          <div class="sf-ripple" id="pe-crip2-{idx}" style="border-color:#FFFFFF;"></div>
          {_spark_burst_html(f"pe-cbr-{idx}", accent)}
          {_svg_cursor(f"pe-ctacur-{idx}", accent)}
        </div>
        """
        js += _ji_fx_layers_js(idx, f0, f1) + [
            f"D.overlapGroup(M, '#pe-cq-{idx} .kw', {f0}, 4, {{ fromY: 44, fromScale: 1.45, frames: 7 }});",
            f"D.oversizeArrival(M, '#pe-ctag-{idx}', {f0 + 4}, 1.75, {{ frames: 6, fromRotation: -4, ease: 'crashIn' }});",
            f"D.squashLand(M, '#pe-cpill-{idx}', {f0 + 10}, {{ dropY: 52, enterFrames: 8 }});",
            f"D.pulseBeacon(M, '#pe-cpill-{idx}', {f0 + 28}, {max(f0 + 30, click_f - 2)}, 14, 1.07);",
            f"D.anticipateLaunch(M, '#pe-cn-{idx}', {f0 + 16}, 0, 32, {{ mode: 'enter', launchFrames: 8 }});",
            f"D.arcCursorToEl(M, '#pe-ctacur-{idx}', {{ x: {int(w * 0.86)}, y: {int(h * 0.72)} }}, '#pe-cpill-{idx}', {max(f0 + 12, click_f - 18)}, 16, {click_f}, {{ rippleEl: '#pe-crip-{idx}', rippleEl2: '#pe-crip2-{idx}', burstEl: '#pe-cbr-{idx}', rippleSize: 210, flashRing: '#pe-cpill-{idx}', flashFill: '#22C55E', flashGlow: '#10B981', screenFlashEl: '#ji-fl-{idx}', screenFlashPeak: 0.48, hideAt: {f1} }});",
            f"D.oversizeArrival(M, '#pe-cbm-{idx}', {pop_f}, 1.48, {{ frames: 7, fromRotation: -4, ease: 'crashIn' }});",
            f"D.pulseBeacon(M, '#pe-cbm-{idx}', {pop_f + 8}, {f1}, 12, 1.08);",
            f"D.cameraPunch(M, '#scene-{idx}', {click_f + 1}, 12);",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.4, 0.12);",
        ]
        _sfx("slam", f0 + 1, 1.0)
        _sfx("tick", f0 + 5, 0.5)
        _sfx("pop", f0 + 11, 1.0)
        _sfx("click", click_f, 2.5)
        _sfx("slam", click_f + 1, 1.5)
        _sfx("chime", click_f + 3, 1.5)

    # ==================================================================
    # FORMAT B: dolor_a_prueba (StreamLite) — HYPER-KINETIC DOPAMINE v4.3
    # ==================================================================
    elif k == "lag_window_pain_sim":
        err_f = f0 + 36
        pop2_f = min(f1 - 16, err_f + 22)
        for tf in range(f0 + 6, err_f, 5):
            _sfx("tick", tf, 0.5)
        html_body = f"""
        <div class="sf-stage dp-stage" id="wrap-{idx}">
          {_ji_fx_layers_html(idx, "rgba(255,77,46,0.60)")}
          {sparks}
          <div class="dp-hook-head" id="dp-hh-{idx}">{_kinetic_words_html(beat.headline, f"dp-hh-{idx}")}</div>
          <div class="dp-lag-win" id="dp-win-{idx}" data-ui="1" style="width:{int(w * 0.89)}px;">
            <div class="dp-win-bar">
              <div class="dp-dots"><span></span><span></span><span></span></div>
              <div class="dp-win-title">GrabadorPesado.exe (No responde)</div>
            </div>
            <div class="dp-win-body">
              <div class="dp-spinner" id="dp-spin-{idx}" aria-hidden="true"></div>
              <div class="dp-metrics">
                <div class="dp-m-box"><div class="dp-m-lbl">MEMORIA RAM</div><div class="dp-m-val dp-red" id="dp-ram-{idx}">22%</div></div>
                <div class="dp-m-box"><div class="dp-m-lbl">FPS DEL JUEGO</div><div class="dp-m-val dp-amber" id="dp-fps-{idx}">60</div></div>
              </div>
              <div class="dp-ram-track"><div class="dp-ram-fill" id="dp-ramfill-{idx}"></div></div>
            </div>
          </div>
          <div class="dp-lag-stamp" id="dp-ls-{idx}" data-ui="1">¡LAG TOTAL!</div>
          <div class="sf-ripple" id="dp-erip-{idx}" style="border-color:#FF4D2E;"></div>
          {_spark_burst_html(f"dp-ebr-{idx}", "#FF4D2E")}
        </div>
        """
        js += _ji_fx_layers_js(idx, f0, f1) + [
            f"D.overlapGroup(M, '#dp-hh-{idx} .kw', {f0}, 4, {{ fromY: 42, fromScale: 1.45, frames: 7 }});",
            f"D.squashLand(M, '#dp-win-{idx}', {f0 + 3}, {{ dropY: -60, enterFrames: 7 }});",
            f"M.kf('#dp-spin-{idx}', 'rotation', [[{f0}, 0, 'cruise'], [{f1}, 1260, 'cruise']]);",
            f"M.count('#dp-ram-{idx}', {{ from: 22, to: 88, at: {f0 + 6}, frames: {max(12, err_f - f0 - 6)}, round: true, format: v => v + '%' }});",
            f"M.count('#dp-fps-{idx}', {{ from: 60, to: 19, at: {f0 + 6}, frames: {max(12, err_f - f0 - 6)}, round: true, format: v => String(v) }});",
            f"M.kf('#dp-ramfill-{idx}', 'scaleX', [[{f0 + 6}, 0.22, 'cruise'], [{err_f}, 0.96, 'whip']]);",
            f"D.screenFlash(M, '#ji-fl-{idx}', {err_f}, 0.44);",
            f"D.cameraPunch(M, '#scene-{idx}', {err_f}, 16);",
            f"D.rippleBurst(M, '#dp-erip-{idx}', {err_f + 1}, {int(w * 0.5)}, {int(h * 0.47)}, 250);",
            f"D.spawnClickBurst(M, '#dp-ebr-{idx}', {err_f + 1}, {int(w * 0.5)}, {int(h * 0.47)});",
            f"M.kf('#dp-win-{idx}', 'x', [[{err_f}, 0, 'cruise'], [{err_f + 2}, -26, 'cruise'], [{err_f + 4}, 26, 'cruise'], [{err_f + 6}, -14, 'cruise'], [{err_f + 8}, 0, 'softLand']]);",
            f"D.oversizeArrival(M, '#dp-ls-{idx}', {pop2_f}, 1.9, {{ frames: 6, fromRotation: -6, ease: 'crashIn' }});",
            f"D.pulseBeacon(M, '#dp-ls-{idx}', {pop2_f + 8}, {f1}, 12, 1.09);",
            f"D.cameraPunch(M, '#scene-{idx}', {pop2_f + 1}, 10);",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.4, 0.12);",
        ]
        _sfx("slam", f0 + 1, 1.0)
        _sfx("error", err_f, 1.8)
        _sfx("slam", err_f + 1, 2.0)
        _sfx("error", pop2_f, 0.8)
        _sfx("pop", pop2_f + 2, 1.5)

    elif k == "app_full_hero_badge":
        badge_list = beat.badges[:3]
        badges = "".join(
            f'<div class="dp-badge" id="dp-bg-{idx}-{bi}" data-ui="1">{_esc(b)}</div>'
            for bi, b in enumerate(badge_list)
        )
        eq_bars = "".join(
            f'<div class="ji-eq-bar" id="dp-eq-{idx}-{ei}" style="background:{accent if ei % 2 == 0 else sec};"></div>'
            for ei in range(16)
        )
        b_times = [
            f0 + min(24, int(dur_f * 0.24)),
            f0 + min(52, int(dur_f * 0.50)),
            f0 + min(80, int(dur_f * 0.74)),
        ]
        html_body = f"""
        <div class="sf-stage dp-stage" id="wrap-{idx}">
          {_ji_fx_layers_html(idx, "rgba(255,159,28,0.52)")}
          {sparks}
          <div class="dp-hero-halo" id="dp-hl-{idx}" aria-hidden="true"></div>
          <div class="dp-brand-head" id="dp-bh-{idx}">{_esc(beat.headline)}</div>
          <div class="dp-hero-sub" id="dp-bs-{idx}">{_kinetic_words_html(beat.subtext, f"dp-bs-{idx}")}</div>
          <div class="dp-app-shell sf-sheen-host" id="dp-app-{idx}" data-ui="captured" style="width:{app_w}px;">
            <img class="sf-app-img" src="{shot_rel or ''}" alt="StreamLite" />
            <div class="dp-ram-pill" id="dp-rp-{idx}" data-ui="1">{_esc(beat.callout_label)}</div>
            <div class="ji-eq-row" aria-hidden="true">{eq_bars}</div>
            <div class="sf-sheen" id="dp-shn-{idx}" aria-hidden="true"></div>
          </div>
          <div class="dp-badge-row" id="dp-br-{idx}">{badges}</div>
          {_spark_burst_html(f"dp-hbr0-{idx}", sec)}
          {_spark_burst_html(f"dp-hbr1-{idx}", accent)}
          {_spark_burst_html(f"dp-hbr2-{idx}", "#22C55E")}
        </div>
        """
        js += _ji_fx_layers_js(idx, f0, f1) + [
            f"D.screenFlash(M, '#ji-fl-{idx}', {f0}, 0.36);",
            f"D.oversizeArrival(M, '#dp-bh-{idx}', {f0}, 1.8, {{ frames: 7, ease: 'crashIn' }});",
            f"D.pulseBeacon(M, '#dp-hl-{idx}', {f0}, {f1}, 22, 1.22);",
            f"D.overlapGroup(M, '#dp-bs-{idx} .kw', {f0 + 4}, 3, {{ fromY: 22, fromScale: 1.25, frames: 6 }});",
            f"D.squashLand(M, '#dp-app-{idx}', {f0 + 4}, {{ dropY: 70, enterFrames: 8 }});",
            f"M.kf('#dp-app-{idx}', 'scale', [[{f0 + 13}, 1.0, 'cruise'], [{f1}, 1.07, 'cruise']]);",
            _sheen_js(f"#dp-shn-{idx}", f0 + 8, f1),
            f"D.oversizeArrival(M, '#dp-rp-{idx}', {f0 + 12}, 2.0, {{ frames: 6, fromRotation: 5, ease: 'crashIn' }});",
            f"D.pulseBeacon(M, '#dp-rp-{idx}', {f0 + 20}, {f1}, 16, 1.09);",
            f"D.cameraPunch(M, '#scene-{idx}', {f0 + 2}, 10);",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.11);",
        ]
        for ei in range(16):
            kfs = []
            step_f = max(4, (f1 - f0) // 10)
            for si, sf in enumerate(range(f0, f1 + 1, step_f)):
                hv = 0.25 + 0.75 * abs(((ei * 7 + si * 5) % 11) / 10.0)
                kfs.append(f"[{sf}, {hv:.2f}, 'softInOut']")
            if len(kfs) >= 2:
                js.append(f"M.kf('#dp-eq-{idx}-{ei}', 'scaleY', [{', '.join(kfs)}]);")
        _sfx("slam", f0 + 1, 1.5)
        _sfx("swipe", f0 + 4, 0.0)
        _sfx("ding", f0 + 12, 1.0)
        for bi in range(len(badge_list)):
            bt = b_times[bi]
            bx = int(w * (0.24 + bi * 0.26))
            by = int(h * 0.67)
            js += [
                f"D.oversizeArrival(M, '#dp-bg-{idx}-{bi}', {bt}, 2.0, {{ frames: 6, fromRotation: {-7 if bi % 2 == 0 else 7}, ease: 'crashIn' }});",
                f"D.spawnClickBurst(M, '#dp-hbr{bi}-{idx}', {bt + 1}, {bx}, {by});",
                f"D.cameraPunch(M, '#scene-{idx}', {bt + 1}, 8);",
            ]
            _sfx("pop" if bi < 2 else "ding", bt, 1.5)
            _sfx("slam", bt + 1, -0.5)

    elif k == "highway_analogy_vs":
        pop_gpu = min(f1 - 16, f0 + max(42, int(dur_f * 0.56)))
        html_body = f"""
        <div class="sf-stage dp-stage" id="wrap-{idx}">
          {_ji_fx_layers_html(idx, "rgba(34,197,94,0.46)")}
          {sparks}
          <div class="dp-mid-head" id="dp-ah-{idx}">{_kinetic_words_html(beat.headline, f"dp-ah-{idx}")}</div>
          <div class="dp-lanes" style="width:{int(w * 0.90)}px;">
            <div class="dp-lane dp-lane-bad" id="dp-lb-{idx}" data-ui="1">
              <div class="dp-lane-hdr"><span>OTROS PROGRAMAS</span><span class="dp-pill-stop">PAUSA</span></div>
              <div class="dp-road"><div class="dp-block"></div><div class="dp-block b2"></div><div class="dp-block b3"></div><div class="dp-gate">||</div></div>
            </div>
            <div class="dp-lane dp-lane-good" id="dp-lg-{idx}" data-ui="1">
              <div class="dp-lane-hdr"><span>STREAMLITE</span><span class="dp-pill-go">SIN FRENOS</span></div>
              <div class="dp-road"><div class="dp-runner" id="dp-run-{idx}"></div><div class="dp-stream-line"></div></div>
            </div>
          </div>
          <div class="ji-bonus-pill" id="dp-gpup-{idx}" data-ui="1">DIRECTO A GPU</div>
          {_spark_burst_html(f"dp-gpubr-{idx}", "#22C55E")}
        </div>
        """
        js += _ji_fx_layers_js(idx, f0, f1) + [
            f"D.overlapGroup(M, '#dp-ah-{idx} .kw', {f0}, 3, {{ fromY: 36, fromScale: 1.4, frames: 6 }});",
            f"D.squashLand(M, '#dp-lb-{idx}', {f0 + 4}, {{ dropY: -48, enterFrames: 7 }});",
            f"M.kf('#dp-lb-{idx}', 'x', [[{f0 + 18}, 0, 'cruise'], [{f0 + 20}, -18, 'cruise'], [{f0 + 22}, 18, 'cruise'], [{f0 + 24}, 0, 'softLand']]);",
            f"D.squashLand(M, '#dp-lg-{idx}', {f0 + 8}, {{ dropY: 48, enterFrames: 7 }});",
            f"M.kf('#dp-run-{idx}', 'x', [[{f0 + 10}, 0, 'cruise'], [{f0 + 34}, {int(w * 0.72)}, 'whip'], [{f0 + 36}, 0, 'cruise'], [{f0 + 62}, {int(w * 0.72)}, 'whip'], [{f0 + 64}, 0, 'cruise'], [{f1}, {int(w * 0.72)}, 'whip']]);",
            f"D.oversizeArrival(M, '#dp-gpup-{idx}', {pop_gpu}, 2.0, {{ frames: 7, ease: 'crashIn' }});",
            f"D.spawnClickBurst(M, '#dp-gpubr-{idx}', {pop_gpu + 1}, {int(w * 0.5)}, {int(h * 0.67)});",
            f"D.screenFlash(M, '#ji-fl-{idx}', {pop_gpu + 1}, 0.34);",
            f"D.cameraPunch(M, '#scene-{idx}', {pop_gpu + 1}, 10);",
            f"D.pulseBeacon(M, '#dp-gpup-{idx}', {pop_gpu + 9}, {f1}, 14, 1.08);",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.11);",
        ]
        _sfx("slam", f0 + 1, 1.0)
        _sfx("error", f0 + 18, 0.8)
        _sfx("swipe", f0 + 12, 0.5)
        _sfx("swipe", f0 + 38, 0.5)
        _sfx("ding", pop_gpu, 1.5)
        _sfx("slam", pop_gpu + 1, 1.0)

    elif k == "app_macro_zoom_click":
        # EXACT grid-measured Pillow crop of StreamLite controls:
        #   MEZCLADOR DE AUDIO -> left:1%    top:8%    width:40%   height:80%
        #   Iniciar Grabación  -> left:77.5% top:28.5% width:21.5% height:11%
        c1 = f0 + max(18, int(dur_f * 0.28))
        c2 = f0 + max(38, int(dur_f * 0.58))
        bonus_f = min(f1 - 14, c2 + 18)
        html_body = f"""
        <div class="sf-stage dp-stage" id="wrap-{idx}">
          {_ji_fx_layers_html(idx, "rgba(255,77,46,0.52)")}
          {sparks}
          <div class="dp-mid-head" id="dp-mh-{idx}">{_kinetic_words_html(beat.headline, f"dp-mh-{idx}")}</div>
          <div class="sf-crop-card dp-crop-card sf-sheen-host" id="dp-mf-{idx}" data-ui="captured" style="width:{app_w}px;">
            <img class="sf-crop-img" src="{crop_src}" alt="StreamLite controles reales" />
            <div class="sf-focus-ring" id="dp-fr1-{idx}" style="left:1%;top:8%;width:40%;height:80%;border-color:{sec};"></div>
            <div class="sf-focus-ring" id="dp-fr2-{idx}" style="left:77.5%;top:28.5%;width:21.5%;height:11%;border-color:{accent};"></div>
            <div class="sf-ripple" id="dp-rip1-{idx}" style="border-color:{sec};"></div>
            <div class="sf-ripple" id="dp-rip1b-{idx}" style="border-color:#FFFFFF;"></div>
            {_spark_burst_html(f"dp-br1-{idx}", sec)}
            <div class="sf-ripple" id="dp-rip2-{idx}" style="border-color:{accent};"></div>
            <div class="sf-ripple" id="dp-rip2b-{idx}" style="border-color:#FFFFFF;"></div>
            {_spark_burst_html(f"dp-br2-{idx}", accent)}
            <div class="sf-sheen" id="dp-msh-{idx}" aria-hidden="true"></div>
            {_svg_cursor(f"dp-cur-{idx}", sec)}
          </div>
          <div class="dp-badge-row" id="dp-br2-{idx}">
            <div class="dp-badge" id="dp-mb1-{idx}" data-ui="1">Audio en vivo</div>
            <div class="dp-badge" id="dp-mb2-{idx}" data-ui="1">Iniciar Grabación</div>
          </div>
          <div class="ji-bonus-pill" id="dp-bp-{idx}" data-ui="1">Sin bajar FPS</div>
          {_spark_burst_html(f"dp-bbr-{idx}", "#22C55E")}
        </div>
        """
        js += _ji_fx_layers_js(idx, f0, f1) + [
            f"D.overlapGroup(M, '#dp-mh-{idx} .kw', {f0}, 3, {{ fromY: 36, fromScale: 1.4, frames: 6 }});",
            f"D.squashLand(M, '#dp-mf-{idx}', {f0 + 3}, {{ dropY: 55, enterFrames: 7 }});",
            _sheen_js(f"#dp-msh-{idx}", f0 + 8, f1),
            f"D.oversizeArrival(M, '#dp-fr1-{idx}', {max(f0 + 4, c1 - 5)}, 1.25, {{ frames: 5, hideAt: {c2 - 3} }});",
            f"D.arcCursorToEl(M, '#dp-cur-{idx}', {{ x: 800, y: 80 }}, '#dp-fr1-{idx}', {f0 + 8}, {max(10, c1 - f0 - 8)}, {c1}, {{ rippleEl: '#dp-rip1-{idx}', rippleEl2: '#dp-rip1b-{idx}', burstEl: '#dp-br1-{idx}', rippleSize: 185, flashRing: '#dp-fr1-{idx}', flashFill: 'rgba(255,159,28,0.42)', flashGlow: '{sec}', screenFlashEl: '#ji-fl-{idx}', screenFlashPeak: 0.30, pressTarget: false }});",
            f"D.oversizeArrival(M, '#dp-mb1-{idx}', {c1 + 2}, 1.9, {{ frames: 6, fromRotation: -5, ease: 'crashIn' }});",
            f"D.cameraPunch(M, '#scene-{idx}', {c1 + 1}, 9);",
            f"D.oversizeArrival(M, '#dp-fr2-{idx}', {c2 - 5}, 1.32, {{ frames: 5 }});",
            f"D.arcCursorToEl(M, '#dp-cur-{idx}', {{ x: 240, y: 175 }}, '#dp-fr2-{idx}', {c1 + 8}, {max(10, c2 - c1 - 8)}, {c2}, {{ rippleEl: '#dp-rip2-{idx}', rippleEl2: '#dp-rip2b-{idx}', burstEl: '#dp-br2-{idx}', rippleSize: 185, flashRing: '#dp-fr2-{idx}', flashFill: 'rgba(255,77,46,0.52)', flashGlow: '{accent}', screenFlashEl: '#ji-fl-{idx}', screenFlashPeak: 0.36, hideAt: {f1}, pressTarget: false }});",
            f"D.oversizeArrival(M, '#dp-mb2-{idx}', {c2 + 2}, 1.9, {{ frames: 6, fromRotation: 5, ease: 'crashIn' }});",
            f"D.cameraPunch(M, '#scene-{idx}', {c2 + 1}, 11);",
            f"D.oversizeArrival(M, '#dp-bp-{idx}', {bonus_f}, 2.0, {{ frames: 7, ease: 'crashIn' }});",
            f"D.spawnClickBurst(M, '#dp-bbr-{idx}', {bonus_f + 1}, {int(w * 0.5)}, {int(h * 0.67)});",
            f"D.pulseBeacon(M, '#dp-bp-{idx}', {bonus_f + 9}, {f1}, 14, 1.08);",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.11);",
        ]
        _sfx("pop", f0 + 3, 0.5)
        _sfx("click", c1, 2.0)
        _sfx("ding", c1 + 2, 1.0)
        _sfx("click", c2, 2.0)
        _sfx("ding", c2 + 2, 1.0)
        _sfx("pop", bonus_f, 1.5)
        _sfx("ding", bonus_f + 2, 1.0)

    elif k == "app_live_demo_chips":
        chip_list = beat.badges[:3]
        chips = "".join(
            f'<div class="dp-badge" id="dp-lc-{idx}-{ci}" data-ui="1">{_esc(b)}</div>'
            for ci, b in enumerate(chip_list)
        )
        c_times = [
            f0 + min(22, int(dur_f * 0.22)),
            f0 + min(48, int(dur_f * 0.48)),
            f0 + min(74, int(dur_f * 0.72)),
        ]
        if demo_frames:
            media_inner = "".join(
                f'<img class="demo-seq-img" id="dp-dm-{idx}-{fi}" src="{src}" style="display:{"block" if fi == 0 else "none"};" alt="" />'
                for fi, src in enumerate(demo_frames)
            )
        else:
            media_inner = f'<img class="sf-app-img" src="{shot_rel or ""}" alt="StreamLite demo" />'
        html_body = f"""
        <div class="sf-stage dp-stage" id="wrap-{idx}">
          {_ji_fx_layers_html(idx, "rgba(255,159,28,0.48)")}
          {sparks}
          <div class="dp-mid-head" id="dp-lh-{idx}">{_kinetic_words_html(beat.headline, f"dp-lh-{idx}")}</div>
          <div class="dp-app-shell sf-sheen-host" id="dp-la-{idx}" data-ui="captured" style="width:{app_w}px;">
            {media_inner}
            <div class="sf-sheen" id="dp-lsh-{idx}" aria-hidden="true"></div>
          </div>
          <div class="dp-badge-row" id="dp-lc-{idx}">{chips}</div>
          {_spark_burst_html(f"dp-lbr-{idx}", sec)}
        </div>
        """
        js += _ji_fx_layers_js(idx, f0, f1) + [
            f"D.overlapGroup(M, '#dp-lh-{idx} .kw', {f0}, 3, {{ fromY: 36, fromScale: 1.4, frames: 6 }});",
            f"D.squashLand(M, '#dp-la-{idx}', {f0 + 3}, {{ dropY: -48, enterFrames: 8 }});",
            f"M.kf('#dp-la-{idx}', 'scale', [[{f0 + 12}, 1.0, 'cruise'], [{f1}, 1.06, 'cruise']]);",
            _sheen_js(f"#dp-lsh-{idx}", f0 + 8, f1),
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.11);",
        ]
        _sfx("slam", f0 + 1, 1.2)
        _sfx("swipe", f0 + 4, 0.0)
        for ci in range(len(chip_list)):
            ct = c_times[ci]
            js += [
                f"D.oversizeArrival(M, '#dp-lc-{idx}-{ci}', {ct}, 1.95, {{ frames: 6, fromRotation: {-6 if ci % 2 == 0 else 6}, ease: 'crashIn' }});",
                f"D.cameraPunch(M, '#scene-{idx}', {ct + 1}, 8);",
            ]
            _sfx("pop" if ci < 2 else "ding", ct, 1.2)
        js.append(f"D.spawnClickBurst(M, '#dp-lbr-{idx}', {c_times[-1] + 1}, {int(w * 0.5)}, {int(h * 0.67)});")
        if demo_frames:
            n_df = len(demo_frames)
            js.append(
                f"""(function() {{
                  var imgs = Array.prototype.slice.call(document.querySelectorAll('#dp-la-{idx} .demo-seq-img'));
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
                }})();"""
            )

    elif k == "gamer_cta":
        click_f = f0 + max(26, int(dur_f * 0.56))
        pop_f = min(f1 - 10, click_f + 4)
        html_body = f"""
        <div class="sf-stage dp-stage" id="wrap-{idx}">
          {_ji_fx_layers_html(idx, "rgba(255,77,46,0.58)")}
          {sparks}
          <div class="ji-cta-top-tag" id="dp-ctag-{idx}" data-ui="1">GRATIS EN GITHUB</div>
          <div class="dp-cta-q" id="dp-cq-{idx}">{_kinetic_words_html(beat.headline, f"dp-cq-{idx}")}</div>
          <div class="dp-cta-btn" id="dp-cb-{idx}" data-ui="1">{_esc(beat.badges[0] if beat.badges else plan.github_url)}</div>
          <div class="dp-cta-sub" id="dp-cs-{idx}">{_esc(beat.subtext)}</div>
          <div class="ji-cta-boom" id="dp-cbm-{idx}" data-ui="1">¡GRATIS Y OPEN SOURCE!</div>
          <div class="sf-ripple" id="dp-crip-{idx}" style="border-color:{sec};"></div>
          <div class="sf-ripple" id="dp-crip2-{idx}" style="border-color:#FFFFFF;"></div>
          {_spark_burst_html(f"dp-cbr-{idx}", sec)}
          {_svg_cursor(f"dp-cc-{idx}", sec)}
        </div>
        """
        js += _ji_fx_layers_js(idx, f0, f1) + [
            f"D.overlapGroup(M, '#dp-cq-{idx} .kw', {f0}, 4, {{ fromY: 44, fromScale: 1.45, frames: 7 }});",
            f"D.oversizeArrival(M, '#dp-ctag-{idx}', {f0 + 4}, 1.75, {{ frames: 6, fromRotation: -4, ease: 'crashIn' }});",
            f"D.squashLand(M, '#dp-cb-{idx}', {f0 + 10}, {{ dropY: 52, enterFrames: 8 }});",
            f"D.pulseBeacon(M, '#dp-cb-{idx}', {f0 + 28}, {max(f0 + 30, click_f - 2)}, 14, 1.07);",
            f"D.anticipateLaunch(M, '#dp-cs-{idx}', {f0 + 16}, 0, 32, {{ mode: 'enter', launchFrames: 8 }});",
            f"D.arcCursorToEl(M, '#dp-cc-{idx}', {{ x: {int(w * 0.85)}, y: {int(h * 0.72)} }}, '#dp-cb-{idx}', {max(f0 + 12, click_f - 18)}, 16, {click_f}, {{ rippleEl: '#dp-crip-{idx}', rippleEl2: '#dp-crip2-{idx}', burstEl: '#dp-cbr-{idx}', rippleSize: 210, flashRing: '#dp-cb-{idx}', flashFill: '#22C55E', flashGlow: '#FF9F1C', screenFlashEl: '#ji-fl-{idx}', screenFlashPeak: 0.48, hideAt: {f1} }});",
            f"D.oversizeArrival(M, '#dp-cbm-{idx}', {pop_f}, 1.48, {{ frames: 7, fromRotation: -4, ease: 'crashIn' }});",
            f"D.pulseBeacon(M, '#dp-cbm-{idx}', {pop_f + 8}, {f1}, 12, 1.08);",
            f"D.cameraPunch(M, '#scene-{idx}', {click_f + 1}, 12);",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.4, 0.12);",
        ]
        _sfx("slam", f0 + 1, 1.0)
        _sfx("tick", f0 + 5, 0.5)
        _sfx("pop", f0 + 11, 1.0)
        _sfx("click", click_f, 2.5)
        _sfx("slam", click_f + 1, 1.5)
        _sfx("chime", click_f + 3, 1.5)

    # ==================================================================
    # FORMAT C: joya_interactiva (ClipCut) — HYPER-KINETIC DOPAMINE v4.3
    # ==================================================================
    elif k == "chat_error_pain_hook":
        err_f = f0 + 28
        pop2_f = min(f1 - 18, f0 + max(58, int(dur_f * 0.56)))
        for tf in range(f0 + 6, err_f, 5):
            _sfx("tick", tf, 0.5)
        html_body = f"""
        <div class="sf-stage ji-stage" id="wrap-{idx}">
          {_ji_fx_layers_html(idx, "rgba(239,68,68,0.62)")}
          {sparks}
          <div class="ji-hook-head" id="ji-hh-{idx}">{_kinetic_words_html(beat.headline, f"ji-hh-{idx}")}</div>
          <div class="ji-chat-card" id="ji-cc-{idx}" data-ui="1" style="width:{int(w * 0.89)}px;">
            <div class="ji-file-row">
              <div class="ji-file-ico">MP4</div>
              <div class="ji-file-meta">
                <div class="ji-file-name">clip_final.mp4</div>
                <div class="ji-file-sz">48.2 MB</div>
              </div>
              <div class="ji-up-pct" id="ji-pct-{idx}">0%</div>
            </div>
            <div class="ji-up-track"><div class="ji-up-fill" id="ji-upf-{idx}"></div></div>
            <div class="ji-err-banner" id="ji-eb-{idx}">✕ Demasiado pesado (Límite 10 MB)</div>
          </div>
          <div class="ji-fail-row" id="ji-frow-{idx}">
            <div class="ji-fail-badge" id="ji-fb1-{idx}" data-ui="1">48.2 MB &gt; 10 MB</div>
            <div class="ji-fail-bubble" id="ji-fb2-{idx}" data-ui="1">¡NO SE ENVÍA!</div>
          </div>
          <div class="sf-ripple" id="ji-erip-{idx}" style="border-color:#EF4444;"></div>
          {_spark_burst_html(f"ji-ebr-{idx}", "#EF4444")}
        </div>
        """
        js += _ji_fx_layers_js(idx, f0, f1) + [
            f"D.overlapGroup(M, '#ji-hh-{idx} .kw', {f0}, 4, {{ fromY: 44, fromScale: 1.45, frames: 7, tiltDeg: 3.5 }});",
            f"D.squashLand(M, '#ji-cc-{idx}', {f0 + 3}, {{ dropY: -65, enterFrames: 7 }});",
            f"M.kf('#ji-upf-{idx}', 'scaleX', [[{f0 + 5}, 0.04, 'cruise'], [{err_f - 1}, 0.99, 'whip']]);",
            f"M.count('#ji-pct-{idx}', {{ from: 0, to: 99, at: {f0 + 5}, frames: {max(8, err_f - f0 - 6)}, round: true, format: v => v + '%' }});",
            f"M.kf('#ji-upf-{idx}', 'backgroundColor', [[{err_f - 2}, '#38BDF8', 'cruise'], [{err_f}, '#EF4444', 'cruise']]);",
            f"D.oversizeArrival(M, '#ji-eb-{idx}', {err_f}, 1.75, {{ frames: 6, ease: 'crashIn' }});",
            f"D.screenFlash(M, '#ji-fl-{idx}', {err_f}, 0.42);",
            f"D.cameraPunch(M, '#scene-{idx}', {err_f}, 16);",
            f"D.rippleBurst(M, '#ji-erip-{idx}', {err_f + 1}, {int(w * 0.5)}, {int(h * 0.47)}, 240);",
            f"D.spawnClickBurst(M, '#ji-ebr-{idx}', {err_f + 1}, {int(w * 0.5)}, {int(h * 0.47)});",
            f"M.kf('#ji-cc-{idx}', 'x', [[{err_f}, 0, 'cruise'], [{err_f + 2}, -26, 'cruise'], [{err_f + 4}, 26, 'cruise'], [{err_f + 6}, -16, 'cruise'], [{err_f + 8}, 12, 'cruise'], [{err_f + 10}, 0, 'softLand']]);",
            f"D.oversizeArrival(M, '#ji-fb1-{idx}', {pop2_f}, 1.9, {{ frames: 6, fromRotation: -6, ease: 'crashIn' }});",
            f"D.oversizeArrival(M, '#ji-fb2-{idx}', {pop2_f + 8}, 2.0, {{ frames: 6, fromRotation: 5, ease: 'crashIn' }});",
            f"D.pulseBeacon(M, '#ji-fb2-{idx}', {pop2_f + 15}, {f1}, 14, 1.09);",
            f"D.screenFlash(M, '#ji-fl-{idx}', {pop2_f + 8}, 0.28);",
            f"D.cameraPunch(M, '#scene-{idx}', {pop2_f + 8}, 10);",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 8, 0.45, 0.12);",
        ]
        _sfx("slam", f0 + 1, 1.0)
        _sfx("pop", f0 + 4, 0.0)
        _sfx("error", err_f, 1.5)
        _sfx("slam", err_f + 1, 2.0)
        _sfx("error", pop2_f, 0.5)
        _sfx("pop", pop2_f + 8, 1.5)

    elif k == "app_full_hero_stamps":
        badge_list = beat.badges[:3]
        stamps = "".join(
            f'<div class="ji-stamp-chip" id="ji-sc-{idx}-{bi}" data-ui="1">{_esc(b)}</div>'
            for bi, b in enumerate(badge_list)
        )
        eq_bars = "".join(
            f'<div class="ji-eq-bar" id="ji-eq-{idx}-{ei}" style="background:{accent if ei % 2 == 0 else sec};"></div>'
            for ei in range(16)
        )
        b_times = [
            f0 + min(24, int(dur_f * 0.24)),
            f0 + min(52, int(dur_f * 0.50)),
            f0 + min(80, int(dur_f * 0.74)),
        ]
        html_body = f"""
        <div class="sf-stage ji-stage" id="wrap-{idx}">
          {_ji_fx_layers_html(idx, "rgba(56,189,248,0.52)")}
          {sparks}
          <div class="ji-hero-halo" id="ji-hl-{idx}" aria-hidden="true"></div>
          <div class="ji-brand-head" id="ji-bh-{idx}">{_esc(beat.headline)}</div>
          <div class="ji-sub-head" id="ji-sh-{idx}">{_kinetic_words_html(beat.subtext, f"ji-sh-{idx}")}</div>
          <div class="ji-app-shell sf-sheen-host" id="ji-app-{idx}" data-ui="captured" style="width:{app_w}px;">
            <img class="sf-app-img" src="{shot_rel or ''}" alt="ClipCut" />
            <div class="ji-eq-row" aria-hidden="true">{eq_bars}</div>
            <div class="sf-sheen" id="ji-shn-{idx}" aria-hidden="true"></div>
          </div>
          <div class="ji-stamp-row" id="ji-sr-{idx}">{stamps}</div>
          {_spark_burst_html(f"ji-sbr0-{idx}", "#22C55E")}
          {_spark_burst_html(f"ji-sbr1-{idx}", accent)}
          {_spark_burst_html(f"ji-sbr2-{idx}", sec)}
        </div>
        """
        js += _ji_fx_layers_js(idx, f0, f1) + [
            f"D.screenFlash(M, '#ji-fl-{idx}', {f0}, 0.36);",
            f"D.oversizeArrival(M, '#ji-bh-{idx}', {f0}, 1.8, {{ frames: 7, ease: 'crashIn' }});",
            f"D.pulseBeacon(M, '#ji-hl-{idx}', {f0}, {f1}, 24, 1.22);",
            f"D.overlapGroup(M, '#ji-sh-{idx} .kw', {f0 + 4}, 3, {{ fromY: 22, fromScale: 1.25, frames: 6 }});",
            f"D.squashLand(M, '#ji-app-{idx}', {f0 + 4}, {{ dropY: 75, enterFrames: 8 }});",
            f"M.kf('#ji-app-{idx}', 'scale', [[{f0 + 13}, 1.0, 'cruise'], [{f1}, 1.07, 'cruise']]);",
            _sheen_js(f"#ji-shn-{idx}", f0 + 8, f1),
            f"D.cameraPunch(M, '#scene-{idx}', {f0 + 2}, 10);",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.11);",
        ]
        # Animate live equalizer bars deterministically across the entire beat
        for ei in range(16):
            kfs = []
            step_f = max(4, (f1 - f0) // 10)
            for si, sf in enumerate(range(f0, f1 + 1, step_f)):
                hv = 0.25 + 0.75 * abs(((ei * 7 + si * 5) % 11) / 10.0)
                kfs.append(f"[{sf}, {hv:.2f}, 'softInOut']")
            if len(kfs) >= 2:
                js.append(f"M.kf('#ji-eq-{idx}-{ei}', 'scaleY', [{', '.join(kfs)}]);")

        _sfx("slam", f0 + 1, 1.5)
        _sfx("swipe", f0 + 4, 0.0)
        for bi in range(len(badge_list)):
            bt = b_times[bi]
            bx = int(w * (0.24 + bi * 0.26))
            by = int(h * 0.67)
            js += [
                f"D.oversizeArrival(M, '#ji-sc-{idx}-{bi}', {bt}, 2.1, {{ frames: 6, fromRotation: {-8 if bi % 2 == 0 else 8}, ease: 'crashIn' }});",
                f"D.spawnClickBurst(M, '#ji-sbr{bi}-{idx}', {bt + 1}, {bx}, {by});",
                f"D.cameraPunch(M, '#scene-{idx}', {bt + 1}, 8);",
            ]
            _sfx("pop" if bi < 2 else "ding", bt, 1.5)
            _sfx("slam", bt + 1, -0.5)

    elif k == "app_macro_click_stamp":
        # EXACT grid-measured Pillow crop of PRESET DE EXPORTACIÓN:
        #   Discord <10 MB  -> left:50% top:12% width:45% height:18%
        #   WhatsApp <25 MB -> left:4%  top:34% width:44% height:18%
        c1 = f0 + max(18, int(dur_f * 0.28))
        c2 = f0 + max(38, int(dur_f * 0.56))
        stamp_f = min(f1 - 14, c2 + 12)
        for tf in range(c1 + 4, stamp_f, 4):
            _sfx("tick", tf, 0.5)
        html_body = f"""
        <div class="sf-stage ji-stage" id="wrap-{idx}">
          {_ji_fx_layers_html(idx, "rgba(34,197,94,0.52)")}
          {sparks}
          <div class="ji-mid-head" id="ji-mh-{idx}">{_kinetic_words_html(beat.headline, f"ji-mh-{idx}")}</div>
          <div class="sf-crop-card ji-crop-card sf-sheen-host" id="ji-mf-{idx}" data-ui="captured" style="width:{app_w}px;">
            <img class="sf-crop-img" src="{crop_src}" alt="ClipCut Presets de Exportación" />
            <div class="sf-focus-ring" id="ji-fr1-{idx}" style="left:50%;top:12%;width:45%;height:18%;border-color:{sec};"></div>
            <div class="sf-focus-ring" id="ji-fr2-{idx}" style="left:4%;top:34%;width:44%;height:18%;border-color:{accent};"></div>
            <div class="sf-ripple" id="ji-rip1-{idx}" style="border-color:{sec};"></div>
            <div class="sf-ripple" id="ji-rip1b-{idx}" style="border-color:#FFFFFF;"></div>
            {_spark_burst_html(f"ji-br1-{idx}", sec)}
            <div class="sf-ripple" id="ji-rip2-{idx}" style="border-color:{accent};"></div>
            <div class="sf-ripple" id="ji-rip2b-{idx}" style="border-color:#FFFFFF;"></div>
            {_spark_burst_html(f"ji-br2-{idx}", accent)}
            <div class="sf-sheen" id="ji-msh-{idx}" aria-hidden="true"></div>
            {_svg_cursor(f"ji-cur-{idx}", accent)}
          </div>
          <div class="ji-compress-bar" id="ji-cbar-{idx}" data-ui="1" style="width:{int(w * 0.86)}px;">
            <div class="ji-cb-top"><span>48.2 MB</span><span class="ji-cb-ok" id="ji-cval-{idx}">9.5 MB</span></div>
            <div class="ji-cb-track"><div class="ji-cb-fill" id="ji-cfill-{idx}"></div></div>
          </div>
          <div class="ji-listo-stamp" id="ji-st-{idx}" data-ui="1">
            {_svg_check("#22C55E", 50)}
            <span>{_esc(beat.stamp_text or "LISTO (9.5 MB)")}</span>
          </div>
          {_spark_burst_html(f"ji-stbr-{idx}", "#22C55E")}
        </div>
        """
        js += _ji_fx_layers_js(idx, f0, f1) + [
            f"D.overlapGroup(M, '#ji-mh-{idx} .kw', {f0}, 3, {{ fromY: 36, fromScale: 1.4, frames: 6 }});",
            f"D.squashLand(M, '#ji-mf-{idx}', {f0 + 3}, {{ dropY: 55, enterFrames: 7 }});",
            _sheen_js(f"#ji-msh-{idx}", f0 + 8, f1),
            f"D.oversizeArrival(M, '#ji-fr1-{idx}', {max(f0 + 4, c1 - 5)}, 1.32, {{ frames: 5, hideAt: {c2 - 3} }});",
            f"D.arcCursorToEl(M, '#ji-cur-{idx}', {{ x: 180, y: 520 }}, '#ji-fr1-{idx}', {f0 + 8}, {max(10, c1 - f0 - 8)}, {c1}, {{ rippleEl: '#ji-rip1-{idx}', rippleEl2: '#ji-rip1b-{idx}', burstEl: '#ji-br1-{idx}', rippleSize: 190, flashRing: '#ji-fr1-{idx}', flashFill: 'rgba(244,114,182,0.46)', flashGlow: '{sec}', screenFlashEl: '#ji-fl-{idx}', screenFlashPeak: 0.34, pressTarget: false }});",
            f"D.oversizeArrival(M, '#ji-fr2-{idx}', {c2 - 5}, 1.32, {{ frames: 5 }});",
            f"D.arcCursorToEl(M, '#ji-cur-{idx}', {{ x: 700, y: 150 }}, '#ji-fr2-{idx}', {c1 + 8}, {max(10, c2 - c1 - 8)}, {c2}, {{ rippleEl: '#ji-rip2-{idx}', rippleEl2: '#ji-rip2b-{idx}', burstEl: '#ji-br2-{idx}', rippleSize: 190, flashRing: '#ji-fr2-{idx}', flashFill: 'rgba(56,189,248,0.46)', flashGlow: '{accent}', screenFlashEl: '#ji-fl-{idx}', screenFlashPeak: 0.34, hideAt: {f1}, pressTarget: false }});",
            f"D.cameraPunch(M, '#scene-{idx}', {c1 + 1}, 9);",
            f"D.cameraPunch(M, '#scene-{idx}', {c2 + 1}, 9);",
            f"D.squashLand(M, '#ji-cbar-{idx}', {c1 + 2}, {{ dropY: 36, enterFrames: 6 }});",
            f"M.kf('#ji-cfill-{idx}', 'scaleX', [[{c1 + 4}, 0.08, 'cruise'], [{stamp_f}, 1.0, 'whip']]);",
            f"M.count('#ji-cval-{idx}', {{ from: 48, to: 9, at: {c1 + 4}, frames: {max(10, stamp_f - (c1 + 4))}, round: true, format: v => v + '.5 MB' }});",
            f"D.oversizeArrival(M, '#ji-st-{idx}', {stamp_f}, 2.5, {{ frames: 7, fromRotation: -14, ease: 'crashIn' }});",
            f"D.spawnClickBurst(M, '#ji-stbr-{idx}', {stamp_f + 1}, {int(w * 0.5)}, {int(h * 0.67)});",
            f"D.screenFlash(M, '#ji-fl-{idx}', {stamp_f + 1}, 0.42);",
            f"D.cameraPunch(M, '#scene-{idx}', {stamp_f + 1}, 14);",
            f"D.pulseBeacon(M, '#ji-st-{idx}', {stamp_f + 9}, {f1}, 14, 1.08);",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.11);",
        ]
        _sfx("pop", f0 + 3, 0.5)
        _sfx("click", c1, 2.0)
        _sfx("ding", c1 + 2, 1.0)
        _sfx("click", c2, 2.0)
        _sfx("ding", c2 + 2, 1.0)
        _sfx("slam", stamp_f + 1, 2.0)
        _sfx("chime", stamp_f + 3, 1.0)

    elif k == "app_macro_reels_trick":
        # EXACT grid-measured Pillow crop of TRANSFORMACIÓN Y AUDIO PRO:
        #   9:16 -> left:34.5% top:9.5% width:11% height:9%
        #   2x   -> left:50.5% top:19.5% width:9% height:9%
        c1 = f0 + max(18, int(dur_f * 0.28))
        c2 = f0 + max(38, int(dur_f * 0.58))
        bonus_f = min(f1 - 14, c2 + 18)
        chips = "".join(
            f'<div class="ji-trick-pill" id="ji-tp-{idx}-{ci}" data-ui="1">{_esc(b)}</div>'
            for ci, b in enumerate(beat.badges[:2])
        )
        html_body = f"""
        <div class="sf-stage ji-stage" id="wrap-{idx}">
          {_ji_fx_layers_html(idx, "rgba(244,114,182,0.52)")}
          {sparks}
          <div class="ji-mid-head" id="ji-rh-{idx}">{_kinetic_words_html(beat.headline, f"ji-rh-{idx}")}</div>
          <div class="sf-crop-card ji-crop-card sf-sheen-host" id="ji-rf-{idx}" data-ui="captured" style="width:{app_w}px;">
            <img class="sf-crop-img" src="{crop_src}" alt="ClipCut Transformación y Audio Pro" />
            <div class="sf-focus-ring" id="ji-rfr1-{idx}" style="left:34.5%;top:9.5%;width:11%;height:9%;border-color:{accent};"></div>
            <div class="sf-focus-ring" id="ji-rfr2-{idx}" style="left:50.5%;top:19.5%;width:9%;height:9%;border-color:{sec};"></div>
            <div class="sf-ripple" id="ji-rrip1-{idx}" style="border-color:{accent};"></div>
            <div class="sf-ripple" id="ji-rrip1b-{idx}" style="border-color:#FFFFFF;"></div>
            {_spark_burst_html(f"ji-rbr1-{idx}", accent)}
            <div class="sf-ripple" id="ji-rrip2-{idx}" style="border-color:{sec};"></div>
            <div class="sf-ripple" id="ji-rrip2b-{idx}" style="border-color:#FFFFFF;"></div>
            {_spark_burst_html(f"ji-rbr2-{idx}", sec)}
            <div class="sf-sheen" id="ji-rsh-{idx}" aria-hidden="true"></div>
            {_svg_cursor(f"ji-rcur-{idx}", accent)}
          </div>
          <div class="ji-trick-row" id="ji-tr-{idx}">{chips}</div>
          <div class="ji-bonus-pill" id="ji-bp-{idx}" data-ui="1">Listo para TikTok y Reels</div>
          {_spark_burst_html(f"ji-bbr-{idx}", "#22C55E")}
        </div>
        """
        js += _ji_fx_layers_js(idx, f0, f1) + [
            f"D.overlapGroup(M, '#ji-rh-{idx} .kw', {f0}, 3, {{ fromY: 36, fromScale: 1.4, frames: 6 }});",
            f"D.squashLand(M, '#ji-rf-{idx}', {f0 + 3}, {{ dropY: -50, enterFrames: 8 }});",
            _sheen_js(f"#ji-rsh-{idx}", f0 + 8, f1),
            f"D.oversizeArrival(M, '#ji-rfr1-{idx}', {max(f0 + 4, c1 - 5)}, 1.35, {{ frames: 5, hideAt: {c2 - 3} }});",
            f"D.arcCursorToEl(M, '#ji-rcur-{idx}', {{ x: 180, y: 500 }}, '#ji-rfr1-{idx}', {f0 + 8}, {max(10, c1 - f0 - 8)}, {c1}, {{ rippleEl: '#ji-rrip1-{idx}', rippleEl2: '#ji-rrip1b-{idx}', burstEl: '#ji-rbr1-{idx}', rippleSize: 185, flashRing: '#ji-rfr1-{idx}', flashFill: 'rgba(56,189,248,0.52)', flashGlow: '{accent}', screenFlashEl: '#ji-fl-{idx}', screenFlashPeak: 0.34, pressTarget: false }});",
            f"D.oversizeArrival(M, '#ji-tp-{idx}-0', {c1 + 2}, 1.9, {{ frames: 6, fromRotation: -6, ease: 'crashIn' }});",
            f"D.cameraPunch(M, '#scene-{idx}', {c1 + 1}, 9);",
            f"D.oversizeArrival(M, '#ji-rfr2-{idx}', {c2 - 5}, 1.35, {{ frames: 5 }});",
            f"D.arcCursorToEl(M, '#ji-rcur-{idx}', {{ x: 400, y: 110 }}, '#ji-rfr2-{idx}', {c1 + 8}, {max(10, c2 - c1 - 8)}, {c2}, {{ rippleEl: '#ji-rrip2-{idx}', rippleEl2: '#ji-rrip2b-{idx}', burstEl: '#ji-rbr2-{idx}', rippleSize: 185, flashRing: '#ji-rfr2-{idx}', flashFill: 'rgba(244,114,182,0.52)', flashGlow: '{sec}', screenFlashEl: '#ji-fl-{idx}', screenFlashPeak: 0.34, hideAt: {f1}, pressTarget: false }});",
            f"D.oversizeArrival(M, '#ji-tp-{idx}-1', {c2 + 2}, 1.9, {{ frames: 6, fromRotation: 6, ease: 'crashIn' }});",
            f"D.cameraPunch(M, '#scene-{idx}', {c2 + 1}, 10);",
            f"D.oversizeArrival(M, '#ji-bp-{idx}', {bonus_f}, 2.1, {{ frames: 7, ease: 'crashIn' }});",
            f"D.spawnClickBurst(M, '#ji-bbr-{idx}', {bonus_f + 1}, {int(w * 0.5)}, {int(h * 0.67)});",
            f"D.screenFlash(M, '#ji-fl-{idx}', {bonus_f + 1}, 0.36);",
            f"D.pulseBeacon(M, '#ji-bp-{idx}', {bonus_f + 9}, {f1}, 14, 1.08);",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.11);",
        ]
        _sfx("pop", f0 + 3, 0.5)
        _sfx("click", c1, 2.0)
        _sfx("ding", c1 + 2, 1.0)
        _sfx("click", c2, 2.0)
        _sfx("ding", c2 + 2, 1.0)
        _sfx("pop", bonus_f, 1.5)
        _sfx("ding", bonus_f + 2, 1.0)

    elif k == "ojo_honest_caveat":
        ojo_list = beat.badges[:3]
        items = "".join(
            f'<div class="ji-ojo-item" id="ji-oi-{idx}-{i}" style="border-left:8px solid {"#FACC15" if i < 2 else "#22C55E"};" data-ui="1">'
            f'<span class="ji-ojo-dot" style="background:{"#FACC15" if i < 2 else "#22C55E"};"></span>'
            f'<span>{_esc(b)}</span></div>'
            for i, b in enumerate(ojo_list)
        )
        t_items = [
            f0 + min(18, int(dur_f * 0.14)),
            f0 + min(56, int(dur_f * 0.42)),
            f0 + min(96, int(dur_f * 0.70)),
        ]
        html_body = f"""
        <div class="sf-stage ji-stage" id="wrap-{idx}">
          {_ji_fx_layers_html(idx, "rgba(250,204,21,0.48)")}
          {sparks}
          <div class="ji-ojo-head" id="ji-oh-{idx}">{_svg_warn("#FACC15", 82)}<span>{_esc(beat.headline)}</span></div>
          <div class="ji-ojo-card" id="ji-oc-{idx}" data-ui="1" style="width:{int(w * 0.89)}px;">{items}</div>
        </div>
        """
        js += _ji_fx_layers_js(idx, f0, f1) + [
            f"D.screenFlash(M, '#ji-fl-{idx}', {f0}, 0.34);",
            f"D.oversizeArrival(M, '#ji-oh-{idx}', {f0}, 1.8, {{ frames: 7, ease: 'crashIn' }});",
            f"D.pulseBeacon(M, '#ji-oh-{idx}', {f0 + 9}, {f1}, 20, 1.05);",
            f"D.squashLand(M, '#ji-oc-{idx}', {f0 + 4}, {{ dropY: 55, enterFrames: 7 }});",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.11);",
        ]
        _sfx("slam", f0 + 1, 1.5)
        _sfx("error", f0 + 3, 0.0)
        for i in range(len(ojo_list)):
            ti = t_items[i]
            dir_x = -80 if i % 2 == 0 else 80
            js += [
                f"D.anticipateLaunch(M, '#ji-oi-{idx}-{i}', {ti}, {dir_x}, 0, {{ mode: 'enter', launchFrames: 7 }});",
                f"D.cameraPunch(M, '#scene-{idx}', {ti + 5}, 7);",
                f"D.screenFlash(M, '#ji-fl-{idx}', {ti + 5}, 0.18);",
            ]
            _sfx("swipe", ti, 0.0)
            _sfx("pop" if i < 2 else "ding", ti + 4, 1.5)

    # ==================================================================
    # FORMAT D: motor_autonomo (NTM Video Engine) — HYPER-KINETIC v4.3
    # ==================================================================
    elif k == "ve_meta_terminal_hook":
        done_f = f0 + 34
        pop_f = min(f1 - 14, done_f + 22)
        for tf in range(f0 + 6, done_f, 5):
            _sfx("tick", tf, 0.5)
        html_body = f"""
        <div class="sf-stage ve-stage" id="wrap-{idx}">
          {_ji_fx_layers_html(idx, "rgba(139,92,246,0.58)")}
          {sparks}
          <div class="ve-hook-head" id="ve-hh-{idx}">{_kinetic_words_html(beat.headline, f"ve-hh-{idx}")}</div>
          <div class="ve-term-card" id="ve-tm-{idx}" data-ui="1" style="width:{int(w * 0.90)}px;">
            <div class="ve-term-bar">
              <div class="ve-dots"><span></span><span></span><span></span></div>
              <div class="ve-term-title">Windows PowerShell</div>
            </div>
            <div class="ve-term-body">
              <div class="ve-cmd-line"><span class="ve-prompt">$</span> <span>python main.py --mode autonomous</span></div>
              <div class="ve-log-line" id="ve-l1-{idx}">[OK] Guion + 6 escenas listas</div>
              <div class="ve-log-line" id="ve-l2-{idx}">[OK] Voz expresiva + 70 SFX</div>
              <div class="ve-log-line" id="ve-l3-{idx}">[OK] Video MP4 exportado 10/10</div>
              <div class="ve-prog-wrap">
                <div class="ve-prog-track"><div class="ve-prog-fill" id="ve-pf-{idx}"></div></div>
                <div class="ve-prog-pct" id="ve-pct-{idx}">0%</div>
              </div>
            </div>
          </div>
          <div class="ve-stamp-pill" id="ve-sp-{idx}" data-ui="1">100% POR CÓDIGO</div>
          <div class="sf-ripple" id="ve-rip-{idx}" style="border-color:{sec};"></div>
          {_spark_burst_html(f"ve-br-{idx}", accent)}
        </div>
        """
        js += _ji_fx_layers_js(idx, f0, f1) + [
            f"D.overlapGroup(M, '#ve-hh-{idx} .kw', {f0}, 4, {{ fromY: 42, fromScale: 1.45, frames: 7 }});",
            f"D.squashLand(M, '#ve-tm-{idx}', {f0 + 3}, {{ dropY: -60, enterFrames: 7 }});",
            f"M.kf('#ve-pf-{idx}', 'scaleX', [[{f0 + 6}, 0.05, 'cruise'], [{done_f}, 1.0, 'whip']]);",
            f"M.count('#ve-pct-{idx}', {{ from: 0, to: 100, at: {f0 + 6}, frames: {max(10, done_f - f0 - 6)}, round: true, format: v => v + '%' }});",
            f"D.anticipateLaunch(M, '#ve-l1-{idx}', {f0 + 12}, -50, 0, {{ mode: 'enter', launchFrames: 6 }});",
            f"D.anticipateLaunch(M, '#ve-l2-{idx}', {f0 + 22}, -50, 0, {{ mode: 'enter', launchFrames: 6 }});",
            f"D.anticipateLaunch(M, '#ve-l3-{idx}', {done_f - 1}, -50, 0, {{ mode: 'enter', launchFrames: 6 }});",
            f"D.screenFlash(M, '#ji-fl-{idx}', {done_f}, 0.42);",
            f"D.cameraPunch(M, '#scene-{idx}', {done_f}, 14);",
            f"D.rippleBurst(M, '#ve-rip-{idx}', {done_f + 1}, {int(w * 0.5)}, {int(h * 0.48)}, 240);",
            f"D.spawnClickBurst(M, '#ve-br-{idx}', {done_f + 1}, {int(w * 0.5)}, {int(h * 0.48)});",
            f"D.oversizeArrival(M, '#ve-sp-{idx}', {pop_f}, 1.85, {{ frames: 6, fromRotation: -4, ease: 'crashIn' }});",
            f"D.pulseBeacon(M, '#ve-sp-{idx}', {pop_f + 8}, {f1}, 12, 1.08);",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 8, 0.42, 0.12);",
        ]
        _sfx("slam", f0 + 1, 1.2)
        _sfx("pop", f0 + 12, 0.8)
        _sfx("pop", f0 + 22, 0.8)
        _sfx("ding", done_f, 1.5)
        _sfx("slam", done_f + 1, 1.8)
        _sfx("chime", pop_f, 1.0)

    elif k == "ve_pipeline_nodes":
        node_labels = beat.badges[:4]
        n_times = [
            f0 + max(14, int(dur_f * 0.16)),
            f0 + max(28, int(dur_f * 0.36)),
            f0 + max(44, int(dur_f * 0.56)),
            f0 + max(60, int(dur_f * 0.76)),
        ]
        nodes_html = "".join(
            f'<div class="ve-node" id="ve-nd-{idx}-{ni}" data-ui="1">'
            f'<span class="ve-node-idx">{ni + 1}</span>'
            f'<span class="ve-node-txt">{_esc(lbl)}</span>'
            f'<span class="ve-node-tag" id="ve-nt-{idx}-{ni}">AUTO</span>'
            f'</div>'
            for ni, lbl in enumerate(node_labels)
        )
        html_body = f"""
        <div class="sf-stage ve-stage" id="wrap-{idx}">
          {_ji_fx_layers_html(idx, "rgba(34,211,238,0.50)")}
          {sparks}
          <div class="ve-hero-halo" id="ve-hl-{idx}" aria-hidden="true"></div>
          <div class="ve-brand-head" id="ve-bh-{idx}">{_esc(beat.headline)}</div>
          <div class="ve-sub-head" id="ve-sh-{idx}">{_kinetic_words_html(beat.subtext, f"ve-sh-{idx}")}</div>
          <div class="ve-node-grid" id="ve-ng-{idx}" style="width:{int(w * 0.90)}px;">
            {nodes_html}
          </div>
          <div class="sf-ripple" id="ve-nrip1-{idx}" style="border-color:{accent};"></div>
          <div class="sf-ripple" id="ve-nrip2-{idx}" style="border-color:{sec};"></div>
          {_spark_burst_html(f"ve-nbr1-{idx}", accent)}
          {_spark_burst_html(f"ve-nbr2-{idx}", sec)}
          {_svg_cursor(f"ve-ncur-{idx}", sec)}
        </div>
        """
        js += _ji_fx_layers_js(idx, f0, f1) + [
            f"D.screenFlash(M, '#ji-fl-{idx}', {f0}, 0.34);",
            f"D.oversizeArrival(M, '#ve-bh-{idx}', {f0}, 1.75, {{ frames: 7, ease: 'crashIn' }});",
            f"D.pulseBeacon(M, '#ve-hl-{idx}', {f0}, {f1}, 22, 1.2);",
            f"D.overlapGroup(M, '#ve-sh-{idx} .kw', {f0 + 4}, 3, {{ fromY: 22, fromScale: 1.25, frames: 6 }});",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.11);",
        ]
        _sfx("slam", f0 + 1, 1.5)
        for ni in range(len(node_labels)):
            nt = n_times[ni]
            dir_x = -80 if ni % 2 == 0 else 80
            js += [
                f"D.anticipateLaunch(M, '#ve-nd-{idx}-{ni}', {max(f0 + 6, nt - 8)}, {dir_x}, 0, {{ mode: 'enter', launchFrames: 7 }});",
                f"D.buttonFlash(M, '#ve-nd-{idx}-{ni}', {nt}, 'rgba(139,92,246,0.42)', '{accent if ni % 2 == 0 else sec}');",
                f"D.cameraPunch(M, '#scene-{idx}', {nt + 1}, 8);",
            ]
            _sfx("swipe", max(f0 + 6, nt - 8), 0.0)
            _sfx("click" if ni in (1, 3) else "pop", nt, 1.6)
            _sfx("ding", nt + 2, 1.0)
        # Cursor arcs to node 2 and node 4 cleanly
        js += [
            f"D.arcCursorToEl(M, '#ve-ncur-{idx}', {{ x: 840, y: 520 }}, '#ve-nd-{idx}-1', {n_times[0] + 2}, {max(10, n_times[1] - n_times[0] - 2)}, {n_times[1]}, {{ rippleEl: '#ve-nrip1-{idx}', burstEl: '#ve-nbr1-{idx}', rippleSize: 185, pressTarget: false }});",
            f"D.arcCursorToEl(M, '#ve-ncur-{idx}', {{ x: 240, y: 760 }}, '#ve-nd-{idx}-3', {n_times[2] + 2}, {max(10, n_times[3] - n_times[2] - 2)}, {n_times[3]}, {{ rippleEl: '#ve-nrip2-{idx}', burstEl: '#ve-nbr2-{idx}', rippleSize: 185, hideAt: {f1}, pressTarget: false }});",
        ]

    elif k == "ve_real_outputs_showcase":
        c1 = f0 + max(18, int(dur_f * 0.30))
        c2 = f0 + max(38, int(dur_f * 0.62))
        chip_list = beat.badges[:3]
        chips = "".join(
            f'<div class="ve-chip" id="ve-ch-{idx}-{ci}" data-ui="1">{_esc(b)}</div>'
            for ci, b in enumerate(chip_list)
        )
        c_times = [f0 + min(20, int(dur_f * 0.22)), c1 + 4, min(f1 - 14, c2 + 4)]
        html_body = f"""
        <div class="sf-stage ve-stage" id="wrap-{idx}">
          {_ji_fx_layers_html(idx, "rgba(139,92,246,0.48)")}
          {sparks}
          <div class="ve-mid-head" id="ve-mh-{idx}">{_kinetic_words_html(beat.headline, f"ve-mh-{idx}")}</div>
          <div class="sf-crop-card ve-collage-card sf-sheen-host" id="ve-cf-{idx}" data-ui="captured" style="width:{app_w}px;">
            <img class="sf-crop-img" src="{shot_rel or ''}" alt="Videos reales generados por NTM Video Engine" />
            <div class="sf-focus-ring" id="ve-fr1-{idx}" style="left:4%;top:4%;width:29.5%;height:86%;border-color:#38BDF8;"></div>
            <div class="sf-focus-ring" id="ve-fr2-{idx}" style="left:66.5%;top:4%;width:29.5%;height:86%;border-color:#FF4D2E;"></div>
            <div class="sf-ripple" id="ve-crip1-{idx}" style="border-color:#38BDF8;"></div>
            <div class="sf-ripple" id="ve-crip1b-{idx}" style="border-color:#FFFFFF;"></div>
            {_spark_burst_html(f"ve-cbr1-{idx}", "#38BDF8")}
            <div class="sf-ripple" id="ve-crip2-{idx}" style="border-color:#FF4D2E;"></div>
            <div class="sf-ripple" id="ve-crip2b-{idx}" style="border-color:#FFFFFF;"></div>
            {_spark_burst_html(f"ve-cbr2-{idx}", "#FF4D2E")}
            <div class="sf-sheen" id="ve-csh-{idx}" aria-hidden="true"></div>
            {_svg_cursor(f"ve-ccur-{idx}", sec)}
          </div>
          <div class="ve-chip-row" id="ve-cr-{idx}">{chips}</div>
        </div>
        """
        js += _ji_fx_layers_js(idx, f0, f1) + [
            f"D.overlapGroup(M, '#ve-mh-{idx} .kw', {f0}, 3, {{ fromY: 36, fromScale: 1.4, frames: 6 }});",
            f"D.squashLand(M, '#ve-cf-{idx}', {f0 + 3}, {{ dropY: 55, enterFrames: 7 }});",
            _sheen_js(f"#ve-csh-{idx}", f0 + 8, f1),
            f"D.oversizeArrival(M, '#ve-fr1-{idx}', {max(f0 + 4, c1 - 5)}, 1.16, {{ frames: 5, hideAt: {c2 - 3} }});",
            f"D.arcCursorToEl(M, '#ve-ccur-{idx}', {{ x: 760, y: 200 }}, '#ve-fr1-{idx}', {f0 + 8}, {max(10, c1 - f0 - 8)}, {c1}, {{ rippleEl: '#ve-crip1-{idx}', rippleEl2: '#ve-crip1b-{idx}', burstEl: '#ve-cbr1-{idx}', rippleSize: 185, flashRing: '#ve-fr1-{idx}', flashFill: 'rgba(56,189,248,0.22)', flashGlow: '#38BDF8', screenFlashEl: '#ji-fl-{idx}', screenFlashPeak: 0.30, pressTarget: false }});",
            f"D.cameraPunch(M, '#scene-{idx}', {c1 + 1}, 9);",
            f"D.oversizeArrival(M, '#ve-fr2-{idx}', {c2 - 5}, 1.16, {{ frames: 5 }});",
            f"D.arcCursorToEl(M, '#ve-ccur-{idx}', {{ x: 260, y: 360 }}, '#ve-fr2-{idx}', {c1 + 8}, {max(10, c2 - c1 - 8)}, {c2}, {{ rippleEl: '#ve-crip2-{idx}', rippleEl2: '#ve-crip2b-{idx}', burstEl: '#ve-cbr2-{idx}', rippleSize: 185, flashRing: '#ve-fr2-{idx}', flashFill: 'rgba(255,77,46,0.22)', flashGlow: '#FF4D2E', screenFlashEl: '#ji-fl-{idx}', screenFlashPeak: 0.32, hideAt: {f1}, pressTarget: false }});",
            f"D.cameraPunch(M, '#scene-{idx}', {c2 + 1}, 10);",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.11);",
        ]
        _sfx("pop", f0 + 3, 0.5)
        _sfx("click", c1, 2.0)
        _sfx("ding", c1 + 2, 1.0)
        _sfx("click", c2, 2.0)
        _sfx("ding", c2 + 2, 1.0)
        for ci in range(len(chip_list)):
            ct = c_times[ci]
            js.append(f"D.oversizeArrival(M, '#ve-ch-{idx}-{ci}', {ct}, 1.9, {{ frames: 6, fromRotation: {-5 if ci % 2 == 0 else 5}, ease: 'crashIn' }});")
            _sfx("pop" if ci < 2 else "ding", ct, 1.2)

    elif k == "ve_qc_autopilot":
        chk_list = beat.badges[:4]
        done_f = f0 + max(32, int(dur_f * 0.52))
        stamp_f = min(f1 - 12, done_f + 10)
        for tf in range(f0 + 6, done_f, 5):
            _sfx("tick", tf, 0.5)
        checks_html = "".join(
            f'<div class="ve-chk-item" id="ve-ck-{idx}-{ci}" data-ui="1">{_svg_check("#22C55E", 38)}<span>{_esc(lbl)}</span></div>'
            for ci, lbl in enumerate(chk_list)
        )
        html_body = f"""
        <div class="sf-stage ve-stage" id="wrap-{idx}">
          {_ji_fx_layers_html(idx, "rgba(34,197,94,0.52)")}
          {sparks}
          <div class="ve-mid-head" id="ve-qh-{idx}">{_kinetic_words_html(beat.headline, f"ve-qh-{idx}")}</div>
          <div class="ve-qc-score-card" id="ve-qs-{idx}" data-ui="1">
            <div class="ve-qc-num" id="ve-qn-{idx}">0/10</div>
            <div class="ve-qc-track"><div class="ve-qc-fill" id="ve-qf-{idx}"></div></div>
          </div>
          <div class="ve-chk-grid" id="ve-qg-{idx}" style="width:{int(w * 0.88)}px;">{checks_html}</div>
          <div class="ji-listo-stamp" id="ve-qst-{idx}" data-ui="1">
            {_svg_check("#22C55E", 50)}
            <span>{_esc(beat.stamp_text or "QC 10/10 APROBADO")}</span>
          </div>
          {_spark_burst_html(f"ve-qbr-{idx}", "#22C55E")}
        </div>
        """
        js += _ji_fx_layers_js(idx, f0, f1) + [
            f"D.overlapGroup(M, '#ve-qh-{idx} .kw', {f0}, 3, {{ fromY: 36, fromScale: 1.4, frames: 6 }});",
            f"D.squashLand(M, '#ve-qs-{idx}', {f0 + 3}, {{ dropY: -48, enterFrames: 7 }});",
            f"M.kf('#ve-qf-{idx}', 'scaleX', [[{f0 + 6}, 0.08, 'cruise'], [{done_f}, 1.0, 'whip']]);",
            f"M.count('#ve-qn-{idx}', {{ from: 0, to: 10, at: {f0 + 6}, frames: {max(12, done_f - f0 - 6)}, round: true, format: v => v + '/10' }});",
            f"D.oversizeArrival(M, '#ve-qst-{idx}', {stamp_f}, 2.1, {{ frames: 7, fromRotation: -10, ease: 'crashIn' }});",
            f"D.spawnClickBurst(M, '#ve-qbr-{idx}', {stamp_f + 1}, {int(w * 0.5)}, {int(h * 0.67)});",
            f"D.screenFlash(M, '#ji-fl-{idx}', {stamp_f + 1}, 0.42);",
            f"D.cameraPunch(M, '#scene-{idx}', {stamp_f + 1}, 13);",
            f"D.pulseBeacon(M, '#ve-qst-{idx}', {stamp_f + 9}, {f1}, 14, 1.08);",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.11);",
        ]
        _sfx("slam", f0 + 1, 1.0)
        for ci in range(len(chk_list)):
            ct = f0 + 10 + ci * max(7, (done_f - f0 - 10) // max(1, len(chk_list)))
            js.append(f"D.anticipateLaunch(M, '#ve-ck-{idx}-{ci}', {ct}, {-60 if ci % 2 == 0 else 60}, 0, {{ mode: 'enter', launchFrames: 6 }});")
            _sfx("pop", ct, 1.0)
        _sfx("slam", stamp_f + 1, 2.0)
        _sfx("chime", stamp_f + 2, 1.4)

    elif k == "ve_honest_stack":
        st_list = beat.badges[:3]
        items = "".join(
            f'<div class="ve-stack-item" id="ve-si-{idx}-{i}" style="border-left:8px solid {accent if i == 0 else (sec if i == 1 else "#22C55E")};" data-ui="1">'
            f'<span class="ji-ojo-dot" style="background:{accent if i == 0 else (sec if i == 1 else "#22C55E")};"></span>'
            f'<span>{_esc(b)}</span></div>'
            for i, b in enumerate(st_list)
        )
        t_items = [
            f0 + min(18, int(dur_f * 0.15)),
            f0 + min(52, int(dur_f * 0.44)),
            f0 + min(86, int(dur_f * 0.72)),
        ]
        html_body = f"""
        <div class="sf-stage ve-stage" id="wrap-{idx}">
          {_ji_fx_layers_html(idx, "rgba(139,92,246,0.48)")}
          {sparks}
          <div class="ve-mid-head" id="ve-stkh-{idx}">{_kinetic_words_html(beat.headline, f"ve-stkh-{idx}")}</div>
          <div class="ve-stack-card" id="ve-stkc-{idx}" data-ui="1" style="width:{int(w * 0.90)}px;">{items}</div>
        </div>
        """
        js += _ji_fx_layers_js(idx, f0, f1) + [
            f"D.screenFlash(M, '#ji-fl-{idx}', {f0}, 0.32);",
            f"D.overlapGroup(M, '#ve-stkh-{idx} .kw', {f0}, 3, {{ fromY: 36, fromScale: 1.4, frames: 6 }});",
            f"D.squashLand(M, '#ve-stkc-{idx}', {f0 + 4}, {{ dropY: 55, enterFrames: 7 }});",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.11);",
        ]
        _sfx("slam", f0 + 1, 1.2)
        for i in range(len(st_list)):
            ti = t_items[i]
            dir_x = -80 if i % 2 == 0 else 80
            js += [
                f"D.anticipateLaunch(M, '#ve-si-{idx}-{i}', {ti}, {dir_x}, 0, {{ mode: 'enter', launchFrames: 7 }});",
                f"D.cameraPunch(M, '#scene-{idx}', {ti + 5}, 7);",
                f"D.screenFlash(M, '#ji-fl-{idx}', {ti + 5}, 0.20);",
            ]
            _sfx("swipe", ti, 0.0)
            _sfx("pop" if i < 2 else "ding", ti + 4, 1.5)

    elif k == "ve_cta":
        click_f = f0 + max(26, int(dur_f * 0.56))
        pop_f = min(f1 - 10, click_f + 4)
        html_body = f"""
        <div class="sf-stage ve-stage" id="wrap-{idx}">
          {_ji_fx_layers_html(idx, "rgba(34,197,94,0.60)")}
          {sparks}
          <div class="ji-cta-top-tag" id="ve-ctag-{idx}" data-ui="1">GRATIS EN GITHUB</div>
          <div class="ve-cta-q" id="ve-cq-{idx}">{_kinetic_words_html(beat.headline, f"ve-cq-{idx}")}</div>
          <div class="ve-cta-pill" id="ve-cp-{idx}" data-ui="1">
            {_svg_check("#22C55E", 44)}
            <span>{_esc(beat.badges[0] if beat.badges else plan.github_url)}</span>
          </div>
          <div class="ve-cta-sub" id="ve-cs-{idx}">{_esc(beat.subtext)}</div>
          <div class="ji-cta-boom" id="ve-cbm-{idx}" data-ui="1">¡100% OPEN SOURCE!</div>
          <div class="sf-ripple" id="ve-frip-{idx}" style="border-color:{sec};"></div>
          <div class="sf-ripple" id="ve-frip2-{idx}" style="border-color:#FFFFFF;"></div>
          {_spark_burst_html(f"ve-fbr-{idx}", sec)}
          {_svg_cursor(f"ve-fcc-{idx}", sec)}
        </div>
        """
        js += _ji_fx_layers_js(idx, f0, f1) + [
            f"D.overlapGroup(M, '#ve-cq-{idx} .kw', {f0}, 4, {{ fromY: 44, fromScale: 1.45, frames: 7 }});",
            f"D.oversizeArrival(M, '#ve-ctag-{idx}', {f0 + 4}, 1.75, {{ frames: 6, fromRotation: -4, ease: 'crashIn' }});",
            f"D.squashLand(M, '#ve-cp-{idx}', {f0 + 10}, {{ dropY: 52, enterFrames: 8 }});",
            f"D.pulseBeacon(M, '#ve-cp-{idx}', {f0 + 28}, {max(f0 + 30, click_f - 2)}, 14, 1.06);",
            f"D.anticipateLaunch(M, '#ve-cs-{idx}', {f0 + 16}, 0, 32, {{ mode: 'enter', launchFrames: 8 }});",
            f"D.arcCursorToEl(M, '#ve-fcc-{idx}', {{ x: {int(w * 0.85)}, y: {int(h * 0.72)} }}, '#ve-cp-{idx}', {max(f0 + 12, click_f - 18)}, 16, {click_f}, {{ rippleEl: '#ve-frip-{idx}', rippleEl2: '#ve-frip2-{idx}', burstEl: '#ve-fbr-{idx}', rippleSize: 210, flashRing: '#ve-cp-{idx}', flashFill: '#22C55E', flashGlow: '#22C55E', screenFlashEl: '#ji-fl-{idx}', screenFlashPeak: 0.48, hideAt: {f1} }});",
            f"D.oversizeArrival(M, '#ve-cbm-{idx}', {pop_f}, 1.48, {{ frames: 7, fromRotation: -4, ease: 'crashIn' }});",
            f"D.pulseBeacon(M, '#ve-cbm-{idx}', {pop_f + 8}, {f1}, 12, 1.08);",
            f"D.cameraPunch(M, '#scene-{idx}', {click_f + 1}, 12);",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.4, 0.12);",
        ]
        _sfx("slam", f0 + 1, 1.0)
        _sfx("tick", f0 + 5, 0.5)
        _sfx("pop", f0 + 11, 1.0)
        _sfx("click", click_f, 2.5)
        _sfx("slam", click_f + 1, 1.5)
        _sfx("chime", click_f + 3, 1.5)

    else:  # joya_cta
        click_f = f0 + max(26, int(dur_f * 0.56))
        pop_f = min(f1 - 10, click_f + 4)
        html_body = f"""
        <div class="sf-stage ji-stage" id="wrap-{idx}">
          {_ji_fx_layers_html(idx, "rgba(34,197,94,0.60)")}
          {sparks}
          <div class="ji-cta-top-tag" id="ji-ctag-{idx}" data-ui="1">GRATIS EN GITHUB</div>
          <div class="ji-cta-q" id="ji-cq-{idx}">{_kinetic_words_html(beat.headline, f"ji-cq-{idx}")}</div>
          <div class="ji-cta-pill" id="ji-cp-{idx}" data-ui="1">
            {_svg_check(sec, 48)}
            <span>{_esc(beat.badges[0] if beat.badges else plan.github_url)}</span>
          </div>
          <div class="ji-cta-sub" id="ji-cs-{idx}">{_esc(beat.subtext)}</div>
          <div class="ji-cta-boom" id="ji-cbm-{idx}" data-ui="1">¡GRATIS Y OPEN SOURCE!</div>
          <div class="sf-ripple" id="ji-crip-{idx}" style="border-color:{sec};"></div>
          <div class="sf-ripple" id="ji-crip2-{idx}" style="border-color:#FFFFFF;"></div>
          {_spark_burst_html(f"ji-cbr-{idx}", sec)}
          {_svg_cursor(f"ji-cc-{idx}", accent)}
        </div>
        """
        js += _ji_fx_layers_js(idx, f0, f1) + [
            f"D.overlapGroup(M, '#ji-cq-{idx} .kw', {f0}, 4, {{ fromY: 44, fromScale: 1.48, frames: 7 }});",
            f"D.oversizeArrival(M, '#ji-ctag-{idx}', {f0 + 4}, 1.75, {{ frames: 6, fromRotation: -4, ease: 'crashIn' }});",
            f"D.squashLand(M, '#ji-cp-{idx}', {f0 + 10}, {{ dropY: 52, enterFrames: 8 }});",
            f"D.pulseBeacon(M, '#ji-cp-{idx}', {f0 + 28}, {max(f0 + 30, click_f - 2)}, 14, 1.07);",
            f"D.anticipateLaunch(M, '#ji-cs-{idx}', {f0 + 16}, 0, 32, {{ mode: 'enter', launchFrames: 8 }});",
            f"D.arcCursorToEl(M, '#ji-cc-{idx}', {{ x: {int(w * 0.85)}, y: {int(h * 0.72)} }}, '#ji-cp-{idx}', {max(f0 + 12, click_f - 18)}, 16, {click_f}, {{ rippleEl: '#ji-crip-{idx}', rippleEl2: '#ji-crip2-{idx}', burstEl: '#ji-cbr-{idx}', rippleSize: 210, flashRing: '#ji-cp-{idx}', flashFill: '#22C55E', flashGlow: '#22C55E', screenFlashEl: '#ji-fl-{idx}', screenFlashPeak: 0.48, hideAt: {f1} }});",
            f"D.oversizeArrival(M, '#ji-cbm-{idx}', {pop_f}, 1.48, {{ frames: 7, fromRotation: -4, ease: 'crashIn' }});",
            f"D.pulseBeacon(M, '#ji-cbm-{idx}', {pop_f + 8}, {f1}, 12, 1.08);",
            f"D.cameraPunch(M, '#scene-{idx}', {click_f + 1}, 12);",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.4, 0.12);",
        ]
        _sfx("slam", f0 + 1, 1.0)
        _sfx("tick", f0 + 5, 0.5)
        _sfx("pop", f0 + 11, 1.0)
        _sfx("click", click_f, 2.5)
        _sfx("slam", click_f + 1, 1.5)
        _sfx("chime", click_f + 3, 1.5)

    scene_html = (
        f'<section class="clip scene {"scene-light" if beat.is_light_bg else "scene-dark"}" '
        f'id="scene-{idx}" data-start="{start_s:.3f}" data-duration="{(end_s - start_s):.3f}">\n'
        f'{html_body}\n</section>\n'
    )
    return scene_html, "\n".join(js), sfx_ev


def _format_css(style: str, w: int, h: int, accent: str, sec: str) -> str:
    if style == "pulso_editorial":
        bg = "background: #090D0C;"
        sub_css = """
        #subtitle-layer { position:absolute; left:6%; right:6%; top:76%; display:flex; justify-content:center; z-index:50; pointer-events:none; }
        #subtitle-box { font-size:50px; font-weight:900; line-height:1.18; letter-spacing:-0.025em; text-align:center; padding:10px 22px; color:#FFFFFF; }
        #subtitle-box.light-mode { color:#111827; }
        .sw { display:inline-block; margin:0 0.14em; }
        .sw-active { color:#10B981; transform:scale(1.10); }
        """
    elif style == "dolor_a_prueba":
        bg = "background: #08090E;"
        sub_css = """
        #subtitle-layer { position:absolute; left:6%; right:6%; top:77%; display:flex; justify-content:center; z-index:50; pointer-events:none; }
        #subtitle-box { font-size:48px; font-weight:900; line-height:1.18; letter-spacing:-0.01em; text-align:center; text-transform:uppercase; padding:8px 18px; color:#F8FAFC; text-shadow:0 6px 20px rgba(0,0,0,0.8); }
        .sw { display:inline-block; margin:0 0.18em; }
        .sw-active { color:#FF9F1C; transform:scale(1.08); }
        """
    elif style == "motor_autonomo":
        bg = "background: #070912;"
        sub_css = """
        #subtitle-layer { position:absolute; left:6%; right:6%; top:77%; display:flex; justify-content:center; z-index:50; pointer-events:none; }
        #subtitle-box { font-size:44px; font-weight:800; line-height:1.22; letter-spacing:-0.015em; text-align:center; padding:14px 28px; border-radius:22px; background:rgba(12,15,30,0.90); border:2.5px solid rgba(139,92,246,0.65); color:#F8FAFC; box-shadow:0 16px 36px rgba(0,0,0,0.5); }
        .sw { display:inline-block; margin:0 0.1em; padding:2px 8px; border-radius:10px; }
        .sw-active { background:#8B5CF6; color:#FFFFFF; font-weight:900; transform:scale(1.08); }
        """
    else:
        bg = "background: #0C101C;"
        sub_css = """
        #subtitle-layer { position:absolute; left:6%; right:6%; top:77%; display:flex; justify-content:center; z-index:50; pointer-events:none; }
        #subtitle-box { font-size:44px; font-weight:800; line-height:1.22; letter-spacing:-0.015em; text-align:center; padding:14px 28px; border-radius:22px; background:rgba(15,23,42,0.88); border:2.5px solid rgba(56,189,248,0.5); color:#F8FAFC; box-shadow:0 16px 36px rgba(0,0,0,0.45); }
        .sw { display:inline-block; margin:0 0.1em; padding:2px 8px; border-radius:10px; }
        .sw-active { background:#38BDF8; color:#090D16; font-weight:900; transform:scale(1.07); }
        """

    return f"""
    * {{ box-sizing:border-box; margin:0; padding:0; }}
    html, body {{ width:{w}px; height:{h}px; overflow:hidden; {bg} color:#F8FAFC; font-family:"Inter","Segoe UI",system-ui,sans-serif; -webkit-font-smoothing:antialiased; }}
    #main {{ position:relative; width:{w}px; height:{h}px; overflow:hidden; }}
    .scene {{ position:absolute; inset:0; overflow:hidden; }}
    .scene-dark {{ background:#090D0C; }}
    .scene-light {{ background:#F8F7F2; color:#111827; background-image: linear-gradient(to right, rgba(17,24,39,0.06) 1.5px, transparent 1.5px), linear-gradient(to bottom, rgba(17,24,39,0.06) 1.5px, transparent 1.5px); background-size:54px 54px; }}
    .sf-stage {{ position:absolute; inset:0; display:flex; flex-direction:column; align-items:center; justify-content:center; padding:70px 30px {int(h * 0.24)}px 30px; gap:26px; }}
    .sf-app-img, .sf-crop-img, .demo-seq-img {{ display:block; width:100%; height:auto; border-radius:18px; }}
    .sf-spark {{ position:absolute; border-radius:5px; pointer-events:none; z-index:1; }}
    .sf-burst {{ position:absolute; width:0; height:0; pointer-events:none; z-index:42; }}
    .sf-ray {{ position:absolute; left:-7px; top:-24px; width:14px; height:48px; border-radius:999px; box-shadow:0 0 18px currentColor; }}
    .sf-flash-overlay {{ position:absolute; inset:-40px; pointer-events:none; z-index:30; opacity:0; }}
    .kw {{ display:inline-block; margin:0 0.08em; }}
    .sf-sheen-host {{ position:relative; overflow:hidden; }}
    .sf-sheen {{ position:absolute; top:-40%; left:0; width:260px; height:180%; background:linear-gradient(105deg, transparent 0%, rgba(255,255,255,0.28) 50%, transparent 100%); pointer-events:none; z-index:15; transform:skewX(-18deg); }}
    .sf-crop-card {{ position:relative; border-radius:26px; border:5px solid #38BDF8; background:#0F1117; overflow:hidden; box-shadow:0 28px 64px rgba(0,0,0,0.45); z-index:5; }}
    .sf-focus-ring {{ position:absolute; border:6px solid {accent}; border-radius:14px; box-shadow:0 0 34px rgba(56,189,248,0.85); pointer-events:none; z-index:20; transform-origin:center center; }}
    .sf-cursor {{ position:absolute; left:0; top:0; z-index:48; pointer-events:none; filter:drop-shadow(0 12px 22px rgba(0,0,0,0.62)); }}
    .sf-ripple {{ position:absolute; border-radius:50%; border:8px solid {accent}; box-shadow:0 0 26px rgba(56,189,248,0.75); pointer-events:none; z-index:38; }}
    .sf-pill-row {{ display:flex; flex-wrap:wrap; gap:16px; justify-content:center; z-index:5; }}

    /* ---- Formato A: pulso_editorial ---- */
    .pe-split-wrap {{ position:absolute; inset:0; display:flex; flex-direction:column; justify-content:center; align-items:center; background:linear-gradient(170deg, #F8F7F2 0%, #EFECE1 41%, #091310 41.2%, #0B1914 100%); padding:120px 56px 460px 56px; gap:110px; }}
    .pe-card-pain {{ background:#FFFFFF; color:#111827; border:4px solid #111827; border-radius:28px; padding:34px 40px; width:880px; box-shadow:0 22px 44px rgba(17,24,39,0.16); display:flex; flex-direction:column; gap:18px; z-index:5; }}
    .pe-alert-tag {{ font-size:30px; font-weight:900; color:#F43F5E; }}
    .pe-pain-title {{ font-size:52px; font-weight:900; line-height:1.05; letter-spacing:-0.03em; }}
    .pe-bar-track {{ width:100%; height:26px; background:#E5E7EB; border-radius:999px; overflow:hidden; border:2.5px solid #111827; }}
    .pe-bar-red {{ width:100%; height:100%; background:#F43F5E; transform-origin:left center; }}
    .pe-clean-title {{ font-size:66px; font-weight:900; color:#FFFFFF; text-align:center; line-height:1.04; letter-spacing:-0.03em; z-index:6; text-shadow:0 8px 24px rgba(0,0,0,0.55); }}
    .pe-safe-badge {{ background:#10B981; color:#06130E; border:4px solid #0B0D12; font-size:36px; font-weight:900; padding:14px 34px; border-radius:999px; box-shadow:0 18px 44px rgba(16,185,129,0.5); z-index:16; }}
    .pe-dark-stage {{ background:radial-gradient(circle at 50% 24%, rgba(16,185,129,0.24) 0%, #07110E 68%); }}
    .pe-hero-halo {{ position:absolute; top:11%; left:50%; width:640px; height:240px; margin-left:-320px; border-radius:50%; background:radial-gradient(circle, rgba(16,185,129,0.45) 0%, rgba(163,230,53,0.22) 45%, transparent 72%); filter:blur(18px); pointer-events:none; z-index:2; }}
    .c-emerald {{ color:#10B981; }}
    .pe-hero-head {{ font-size:98px; font-weight:900; letter-spacing:-0.04em; line-height:0.95; z-index:6; text-shadow:0 0 42px rgba(16,185,129,0.5); }}
    .pe-hero-sub {{ font-size:36px; font-weight:800; color:#A7F3D0; z-index:6; text-align:center; }}
    .pe-mid-head {{ font-size:62px; font-weight:900; letter-spacing:-0.03em; text-align:center; line-height:1.04; color:#FFFFFF; z-index:6; }}
    .pe-ink-dark {{ color:#111827; }}
    .pe-flash-word {{ font-size:102px; font-weight:900; letter-spacing:-0.045em; color:#111827; line-height:0.94; text-align:center; z-index:6; }}
    .pe-flash-sub {{ font-size:38px; font-weight:800; color:#059669; text-align:center; z-index:6; }}
    .pe-app-shell {{ border-radius:24px; border:4px solid #10B981; padding:10px; background:#0F1412; box-shadow:0 28px 64px rgba(16,185,129,0.34); z-index:6; }}
    .pe-crop-card {{ border-color:#111827; }}
    .pe-crop-dark {{ border-color:#10B981; box-shadow:0 28px 66px rgba(16,185,129,0.3); }}
    .pe-chip-row, .pe-tag-row, .pe-proof-row {{ display:flex; flex-wrap:wrap; gap:16px; justify-content:center; z-index:12; }}
    .pe-chip {{ background:#111E19; border:3px solid #10B981; color:#ECFDF5; font-size:32px; font-weight:900; padding:14px 28px; border-radius:999px; box-shadow:0 12px 26px rgba(16,185,129,0.35); }}
    .pe-tag-pill {{ background:#10B981; color:#06130E; border:3.5px solid #0B0D12; font-size:32px; font-weight:900; padding:14px 30px; border-radius:16px; box-shadow:0 14px 30px rgba(16,185,129,0.35); }}
    .pe-shield-box {{ background:#FFFFFF; color:#111827; border:5px solid #111827; border-radius:36px; padding:54px 74px; display:flex; flex-direction:column; align-items:center; gap:28px; box-shadow:0 26px 56px rgba(17,24,39,0.22); z-index:6; }}
    .pe-undo-row {{ display:flex; align-items:center; gap:18px; font-size:44px; font-weight:900; color:#111827; }}
    .pe-proof-chip {{ background:#111827; color:#FFFFFF; border:3.5px solid #10B981; font-size:34px; font-weight:900; padding:16px 34px; border-radius:999px; box-shadow:0 14px 30px rgba(17,24,39,0.25); }}
    .pe-cta-q {{ font-size:70px; font-weight:900; text-align:center; line-height:1.05; letter-spacing:-0.03em; max-width:94%; z-index:6; text-shadow:0 8px 26px rgba(0,0,0,0.55); }}
    .pe-cta-pill {{ display:flex; align-items:center; gap:18px; background:#10B981; color:#06130E; border:4px solid #0B0D12; font-size:36px; font-weight:900; padding:26px 46px; border-radius:999px; box-shadow:0 20px 50px rgba(16,185,129,0.45); z-index:12; }}
    .pe-dot-live {{ width:16px; height:16px; border-radius:50%; background:#06130E; }}
    .pe-cta-note {{ font-size:36px; font-weight:800; color:#A7F3D0; z-index:6; }}

    /* ---- Formato B: dolor_a_prueba (Hyper-Kinetic v4.3) ---- */
    .dp-stage {{ background:radial-gradient(circle at 50% 25%, rgba(255,77,46,0.26) 0%, #08090E 66%); }}
    .dp-hero-halo {{ position:absolute; top:11%; left:50%; width:640px; height:240px; margin-left:-320px; border-radius:50%; background:radial-gradient(circle, rgba(255,77,46,0.48) 0%, rgba(255,159,28,0.25) 45%, transparent 72%); filter:blur(18px); pointer-events:none; z-index:2; }}
    .dp-lag-stamp {{ background:#FF4D2E; color:#FFFFFF; border:4.5px solid #0B0D12; font-size:44px; font-weight:900; padding:16px 38px; border-radius:20px; box-shadow:0 20px 50px rgba(255,77,46,0.55); z-index:18; }}
    .dp-hook-head {{ font-size:74px; font-weight:900; text-align:center; line-height:1.0; letter-spacing:-0.03em; color:#FFFFFF; z-index:6; text-shadow:0 8px 26px rgba(0,0,0,0.55); }}
    .dp-mid-head {{ font-size:64px; font-weight:900; text-align:center; line-height:1.02; color:#FFFFFF; z-index:6; text-shadow:0 8px 24px rgba(0,0,0,0.55); }}
    .dp-brand-head {{ font-size:100px; font-weight:900; letter-spacing:-0.04em; color:#FF9F1C; line-height:0.95; z-index:6; text-shadow:0 0 42px rgba(255,159,28,0.5); }}
    .dp-hero-sub {{ font-size:38px; font-weight:800; color:#FDE68A; z-index:6; text-align:center; }}
    .dp-lag-win {{ background:#11131B; border:3.5px solid #FF4D2E; border-radius:26px; overflow:hidden; box-shadow:0 28px 70px rgba(255,77,46,0.30); z-index:5; }}
    .dp-win-bar {{ display:flex; align-items:center; gap:18px; padding:18px 26px; background:#1A1D29; border-bottom:2px solid #2A2F42; }}
    .dp-dots {{ display:flex; gap:10px; }}
    .dp-dots span {{ width:16px; height:16px; border-radius:50%; background:#FF4D2E; }}
    .dp-dots span:nth-child(2) {{ background:#FF9F1C; }}
    .dp-dots span:nth-child(3) {{ background:#334155; }}
    .dp-win-title {{ font-size:28px; font-weight:800; color:#FECACA; }}
    .dp-win-body {{ padding:40px 36px; display:flex; flex-direction:column; align-items:center; gap:28px; }}
    .dp-spinner {{ width:78px; height:78px; border-radius:50%; border:9px solid #272B3B; border-top-color:#FF4D2E; }}
    .dp-metrics {{ display:flex; gap:26px; width:100%; }}
    .dp-m-box {{ flex:1; background:#0A0C12; border:2.5px solid #282D3F; border-radius:20px; padding:24px; text-align:center; }}
    .dp-m-lbl {{ font-size:24px; font-weight:800; color:#CBD5E1; }}
    .dp-m-val {{ font-size:74px; font-weight:900; font-variant-numeric:tabular-nums; line-height:1.1; }}
    .dp-red {{ color:#FF4D2E; }}
    .dp-amber {{ color:#FF9F1C; }}
    .dp-ram-track {{ width:100%; height:30px; border-radius:999px; background:#1E2230; overflow:hidden; padding:4px; }}
    .dp-ram-fill {{ width:100%; height:100%; border-radius:999px; background:linear-gradient(90deg, #FF9F1C, #FF4D2E); transform-origin:left center; }}
    .dp-app-shell {{ position:relative; border-radius:24px; border:3.5px solid #FF4D2E; padding:10px; background:#0D0F16; box-shadow:0 28px 64px rgba(255,77,46,0.28); z-index:5; }}
    .dp-ram-pill {{ position:absolute; right:24px; top:-26px; background:#FF9F1C; color:#0B0D12; font-size:32px; font-weight:900; padding:12px 28px; border-radius:999px; border:3.5px solid #0B0D12; z-index:20; }}
    .dp-crop-card {{ border-color:#FF9F1C; }}
    .dp-badge-row {{ display:flex; flex-wrap:wrap; gap:16px; justify-content:center; z-index:5; }}
    .dp-badge {{ background:#171A26; border:2.5px solid #FF9F1C; color:#FEF3C7; font-size:30px; font-weight:800; padding:12px 26px; border-radius:14px; }}
    .dp-lanes {{ display:flex; flex-direction:column; gap:28px; z-index:5; }}
    .dp-lane {{ border-radius:26px; padding:28px 32px; display:flex; flex-direction:column; gap:20px; border:3.5px solid #2A2F42; background:#11131D; }}
    .dp-lane-bad {{ border-color:#FF4D2E; }}
    .dp-lane-good {{ border-color:#22C55E; }}
    .dp-lane-hdr {{ display:flex; justify-content:space-between; align-items:center; font-size:32px; font-weight:900; }}
    .dp-pill-stop {{ background:#FF4D2E; color:#FFFFFF; padding:8px 20px; border-radius:999px; font-size:26px; }}
    .dp-pill-go {{ background:#22C55E; color:#06130E; padding:8px 20px; border-radius:999px; font-size:26px; }}
    .dp-road {{ position:relative; height:94px; border-radius:18px; background:#090B10; border:2px dashed #334155; display:flex; align-items:center; padding:0 22px; gap:18px; overflow:hidden; }}
    .dp-block {{ width:110px; height:52px; border-radius:12px; background:#FF4D2E; opacity:0.88; }}
    .dp-block.b2 {{ background:#F97316; }}
    .dp-block.b3 {{ background:#EF4444; }}
    .dp-gate {{ margin-left:auto; width:64px; height:64px; border-radius:14px; background:#7F1D1D; border:3px solid #FF4D2E; display:flex; align-items:center; justify-content:center; font-weight:900; font-size:30px; }}
    .dp-runner {{ width:126px; height:48px; border-radius:999px; background:#22C55E; box-shadow:0 0 28px rgba(34,197,94,0.85); z-index:2; }}
    .dp-stream-line {{ position:absolute; left:0; right:0; top:50%; height:4px; background:rgba(34,197,94,0.28); }}
    .dp-cta-q {{ font-size:74px; font-weight:900; text-align:center; color:#FFFFFF; line-height:1.02; z-index:6; text-shadow:0 8px 26px rgba(0,0,0,0.55); }}
    .dp-cta-btn {{ background:#FF4D2E; color:#FFFFFF; border:4px solid #0B0D12; font-size:36px; font-weight:900; padding:26px 46px; border-radius:20px; box-shadow:0 20px 50px rgba(255,77,46,0.48); z-index:12; }}
    .dp-cta-sub {{ font-size:36px; font-weight:800; color:#FDE68A; z-index:6; }}

    /* ---- Formato C: joya_interactiva (Hyper-Kinetic v4.3) ---- */
    .ji-stage {{ background:radial-gradient(circle at 50% 24%, rgba(56,189,248,0.28) 0%, #090D18 68%); }}
    .ji-grid-bg {{ position:absolute; inset:-80px 0 0 0; background-image:linear-gradient(to right, rgba(56,189,248,0.10) 1.5px, transparent 1.5px), linear-gradient(to bottom, rgba(56,189,248,0.10) 1.5px, transparent 1.5px); background-size:68px 68px; pointer-events:none; z-index:0; }}
    .ji-beam {{ position:absolute; top:-20%; left:0; width:360px; height:140%; background:linear-gradient(105deg, transparent 0%, rgba(56,189,248,0.18) 50%, transparent 100%); transform:skewX(-18deg); pointer-events:none; z-index:1; }}
    .ji-hook-head {{ font-size:74px; font-weight:900; text-align:center; line-height:1.02; color:#FFFFFF; max-width:94%; z-index:6; text-shadow:0 8px 28px rgba(0,0,0,0.55); }}
    .ji-brand-head {{ font-size:108px; font-weight:900; letter-spacing:-0.04em; color:#38BDF8; line-height:0.95; z-index:6; text-shadow:0 0 42px rgba(56,189,248,0.55); }}
    .ji-hero-halo {{ position:absolute; top:11%; left:50%; width:640px; height:240px; margin-left:-320px; border-radius:50%; background:radial-gradient(circle, rgba(56,189,248,0.45) 0%, rgba(244,114,182,0.22) 45%, transparent 72%); filter:blur(18px); pointer-events:none; z-index:2; }}
    .ji-sub-head {{ font-size:38px; font-weight:800; color:#BAE6FD; z-index:6; text-align:center; }}
    .ji-mid-head {{ font-size:66px; font-weight:900; text-align:center; line-height:1.04; color:#FFFFFF; max-width:94%; z-index:6; text-shadow:0 8px 24px rgba(0,0,0,0.55); }}
    .ji-chat-card {{ background:#151B2E; border:4px solid #38BDF8; border-radius:30px; padding:34px; display:flex; flex-direction:column; gap:22px; box-shadow:0 28px 66px rgba(0,0,0,0.55); z-index:6; }}
    .ji-file-row {{ display:flex; align-items:center; gap:24px; background:#0E1322; border-radius:22px; padding:24px; border:2.5px solid #26304A; }}
    .ji-file-meta {{ flex:1; min-width:0; }}
    .ji-file-ico {{ width:96px; height:96px; border-radius:20px; background:#38BDF8; color:#090D16; font-size:30px; font-weight:900; display:flex; align-items:center; justify-content:center; flex-shrink:0; }}
    .ji-file-name {{ font-size:38px; font-weight:900; color:#FFFFFF; }}
    .ji-file-sz {{ font-size:34px; font-weight:900; color:#F87171; }}
    .ji-up-pct {{ font-size:44px; font-weight:900; color:#38BDF8; font-variant-numeric:tabular-nums; flex-shrink:0; }}
    .ji-up-track {{ width:100%; height:24px; border-radius:999px; background:#1F2937; overflow:hidden; border:2px solid #334155; }}
    .ji-up-fill {{ width:100%; height:100%; background:#38BDF8; transform-origin:left center; }}
    .ji-err-banner {{ background:#991B1B; border:4px solid #EF4444; color:#FEE2E2; font-size:34px; font-weight:900; padding:22px 24px; border-radius:20px; text-align:center; box-shadow:0 0 36px rgba(239,68,68,0.5); }}
    .ji-fail-row {{ display:flex; flex-wrap:wrap; gap:18px; justify-content:center; align-items:center; z-index:12; }}
    .ji-fail-badge {{ background:#111827; border:4px solid #EF4444; color:#FCA5A5; font-size:34px; font-weight:900; padding:14px 28px; border-radius:16px; box-shadow:0 16px 36px rgba(239,68,68,0.35); }}
    .ji-fail-bubble {{ background:#EF4444; color:#FFFFFF; border:4px solid #0B0D12; font-size:38px; font-weight:900; padding:14px 32px; border-radius:999px; box-shadow:0 18px 40px rgba(239,68,68,0.55); }}
    .ji-app-shell {{ border-radius:24px; border:4px solid #38BDF8; padding:10px; background:#101627; box-shadow:0 28px 64px rgba(56,189,248,0.35); z-index:6; }}
    .ji-eq-row {{ display:flex; align-items:flex-end; justify-content:space-between; gap:8px; height:42px; padding:8px 10px 4px 10px; }}
    .ji-eq-bar {{ flex:1; height:100%; border-radius:999px; transform-origin:bottom center; opacity:0.9; }}
    .ji-crop-card {{ border-color:#38BDF8; box-shadow:0 28px 70px rgba(56,189,248,0.32); }}
    .ji-stamp-row, .ji-trick-row {{ display:flex; flex-wrap:wrap; gap:18px; justify-content:center; z-index:12; }}
    .ji-stamp-chip {{ background:#22C55E; color:#06130E; font-size:32px; font-weight:900; padding:14px 30px; border-radius:16px; border:4px solid #0B0D12; box-shadow:0 14px 30px rgba(34,197,94,0.4); }}
    .ji-compress-bar {{ background:#111827; border:3.5px solid #38BDF8; border-radius:22px; padding:18px 26px; display:flex; flex-direction:column; gap:12px; z-index:10; box-shadow:0 16px 38px rgba(56,189,248,0.25); }}
    .ji-cb-top {{ display:flex; justify-content:space-between; font-size:32px; font-weight:900; color:#F87171; }}
    .ji-cb-ok {{ color:#22C55E; font-variant-numeric:tabular-nums; }}
    .ji-cb-track {{ width:100%; height:24px; background:#1F2937; border-radius:999px; overflow:hidden; }}
    .ji-cb-fill {{ width:100%; height:100%; background:linear-gradient(90deg, #38BDF8, #22C55E); transform-origin:left center; }}
    .ji-listo-stamp {{ display:flex; align-items:center; gap:14px; background:#22C55E; color:#06130E; border:5px solid #0B0D12; border-radius:22px; padding:16px 36px; font-size:44px; font-weight:900; box-shadow:0 20px 50px rgba(34,197,94,0.55); transform:rotate(-2.5deg); z-index:25; }}
    .ji-trick-pill {{ background:#182138; border:3.5px solid #38BDF8; color:#E0F2FE; font-size:34px; font-weight:900; padding:14px 32px; border-radius:999px; box-shadow:0 14px 32px rgba(56,189,248,0.32); }}
    .ji-bonus-pill {{ background:#22C55E; color:#06130E; border:4px solid #0B0D12; font-size:36px; font-weight:900; padding:16px 36px; border-radius:999px; box-shadow:0 18px 44px rgba(34,197,94,0.5); z-index:16; }}
    .ji-ojo-head {{ display:flex; align-items:center; gap:20px; font-size:84px; font-weight:900; color:#FACC15; z-index:6; text-shadow:0 0 36px rgba(250,204,21,0.45); }}
    .ji-ojo-card {{ background:#151B2E; border:4.5px solid #FACC15; border-radius:30px; padding:34px; display:flex; flex-direction:column; gap:22px; box-shadow:0 26px 60px rgba(250,204,21,0.22); z-index:6; }}
    .ji-ojo-item {{ display:flex; align-items:center; gap:20px; font-size:38px; font-weight:900; color:#F8FAFC; background:#0E1322; border-radius:18px; padding:22px 24px; box-shadow:0 12px 28px rgba(0,0,0,0.35); }}
    .ji-ojo-dot {{ width:24px; height:24px; border-radius:50%; flex-shrink:0; }}
    .ji-cta-top-tag {{ background:#22C55E; color:#06130E; border:3.5px solid #0B0D12; font-size:30px; font-weight:900; padding:10px 28px; border-radius:999px; letter-spacing:0.04em; z-index:10; box-shadow:0 14px 30px rgba(34,197,94,0.4); }}
    .ji-cta-q {{ font-size:70px; font-weight:900; text-align:center; color:#FFFFFF; line-height:1.04; max-width:94%; z-index:6; text-shadow:0 8px 26px rgba(0,0,0,0.55); }}
    .ji-cta-pill {{ display:flex; align-items:center; gap:18px; background:#38BDF8; color:#090D16; border:4px solid #0B0D12; font-size:36px; font-weight:900; padding:26px 46px; border-radius:999px; box-shadow:0 20px 50px rgba(56,189,248,0.45); z-index:12; }}
    .ji-cta-sub {{ font-size:36px; font-weight:800; color:#BAE6FD; z-index:6; }}
    .ji-cta-boom {{ background:#FACC15; color:#0B0D12; border:4px solid #0B0D12; font-size:38px; font-weight:900; padding:16px 38px; border-radius:18px; box-shadow:0 20px 46px rgba(250,204,21,0.5); z-index:18; }}

    /* ---- Formato D: motor_autonomo (NTM Video Engine v4.3) ---- */
    .ve-stage {{ background:radial-gradient(circle at 50% 24%, rgba(139,92,246,0.30) 0%, #070912 68%); }}
    .ve-hero-halo {{ position:absolute; top:11%; left:50%; width:680px; height:240px; margin-left:-340px; border-radius:50%; background:radial-gradient(circle, rgba(139,92,246,0.52) 0%, rgba(34,211,238,0.28) 45%, transparent 72%); filter:blur(18px); pointer-events:none; z-index:2; }}
    .ve-hook-head {{ font-size:68px; font-weight:900; text-align:center; line-height:1.03; color:#FFFFFF; max-width:94%; z-index:6; text-shadow:0 8px 26px rgba(0,0,0,0.6); }}
    .ve-brand-head {{ font-size:78px; font-weight:900; letter-spacing:-0.03em; color:#C4B5FD; line-height:0.98; text-align:center; z-index:6; text-shadow:0 0 42px rgba(139,92,246,0.65); }}
    .ve-sub-head {{ font-size:36px; font-weight:800; color:#67E8F9; z-index:6; text-align:center; }}
    .ve-mid-head {{ font-size:64px; font-weight:900; text-align:center; line-height:1.04; color:#FFFFFF; max-width:94%; z-index:6; text-shadow:0 8px 24px rgba(0,0,0,0.55); }}
    .ve-term-card {{ background:#0D111E; border:4px solid #8B5CF6; border-radius:28px; overflow:hidden; box-shadow:0 28px 70px rgba(139,92,246,0.34); z-index:6; }}
    .ve-term-bar {{ display:flex; align-items:center; gap:18px; padding:18px 24px; background:#161B2E; border-bottom:2.5px solid #2B3352; }}
    .ve-dots {{ display:flex; gap:10px; }}
    .ve-dots span {{ width:16px; height:16px; border-radius:50%; background:#F43F5E; }}
    .ve-dots span:nth-child(2) {{ background:#FACC15; }}
    .ve-dots span:nth-child(3) {{ background:#22C55E; }}
    .ve-term-title {{ font-size:26px; font-weight:800; color:#CBD5E1; }}
    .ve-term-body {{ padding:30px 28px; display:flex; flex-direction:column; gap:18px; font-family:Consolas,"Cascadia Mono",monospace; }}
    .ve-cmd-line {{ font-size:30px; font-weight:800; color:#E2E8F0; background:#070A12; padding:16px 20px; border-radius:16px; border:2px solid #2D365A; }}
    .ve-prompt {{ color:#22D3EE; font-weight:900; }}
    .ve-log-line {{ font-size:30px; font-weight:800; color:#4ADE80; padding:6px 4px; }}
    .ve-prog-wrap {{ display:flex; align-items:center; gap:18px; margin-top:6px; }}
    .ve-prog-track {{ flex:1; height:24px; border-radius:999px; background:#1E243B; overflow:hidden; }}
    .ve-prog-fill {{ width:100%; height:100%; background:linear-gradient(90deg, #8B5CF6, #22D3EE, #22C55E); transform-origin:left center; }}
    .ve-prog-pct {{ font-size:38px; font-weight:900; color:#22D3EE; font-variant-numeric:tabular-nums; min-width:96px; text-align:right; }}
    .ve-stamp-pill {{ background:#22D3EE; color:#070912; border:4px solid #0B0D12; font-size:38px; font-weight:900; padding:14px 36px; border-radius:999px; box-shadow:0 18px 44px rgba(34,211,238,0.5); z-index:16; }}
    .ve-node-grid {{ display:flex; flex-direction:column; gap:20px; z-index:8; }}
    .ve-node {{ display:flex; align-items:center; gap:20px; background:#11162A; border:3.5px solid #8B5CF6; border-radius:22px; padding:22px 26px; box-shadow:0 16px 36px rgba(139,92,246,0.22); }}
    .ve-node-idx {{ width:54px; height:54px; border-radius:14px; background:#8B5CF6; color:#FFFFFF; font-size:32px; font-weight:900; display:flex; align-items:center; justify-content:center; flex-shrink:0; }}
    .ve-node-txt {{ flex:1; font-size:36px; font-weight:900; color:#F8FAFC; }}
    .ve-node-tag {{ font-size:22px; font-weight:900; color:#070912; background:#22D3EE; padding:8px 16px; border-radius:999px; }}
    .ve-collage-card {{ border-color:#8B5CF6; box-shadow:0 28px 70px rgba(139,92,246,0.34); }}
    .ve-chip-row {{ display:flex; flex-wrap:wrap; gap:16px; justify-content:center; z-index:12; }}
    .ve-chip {{ background:#161B33; border:3px solid #22D3EE; color:#E0F2FE; font-size:30px; font-weight:900; padding:12px 26px; border-radius:999px; box-shadow:0 12px 26px rgba(34,211,238,0.30); }}
    .ve-qc-score-card {{ width:78%; background:#11162A; border:4px solid #22C55E; border-radius:24px; padding:22px 30px; display:flex; align-items:center; gap:24px; z-index:8; box-shadow:0 18px 44px rgba(34,197,94,0.26); }}
    .ve-qc-num {{ font-size:56px; font-weight:900; color:#4ADE80; font-variant-numeric:tabular-nums; min-width:140px; }}
    .ve-qc-track {{ flex:1; height:26px; border-radius:999px; background:#1E293B; overflow:hidden; }}
    .ve-qc-fill {{ width:100%; height:100%; background:linear-gradient(90deg, #8B5CF6, #22C55E); transform-origin:left center; }}
    .ve-chk-grid {{ display:flex; flex-direction:column; gap:16px; z-index:8; }}
    .ve-chk-item {{ display:flex; align-items:center; gap:18px; background:#0F1426; border:2.5px solid #22C55E; border-radius:18px; padding:16px 22px; font-size:34px; font-weight:900; color:#F8FAFC; }}
    .ve-stack-card {{ background:#11162A; border:4.5px solid #8B5CF6; border-radius:30px; padding:34px; display:flex; flex-direction:column; gap:22px; box-shadow:0 26px 60px rgba(139,92,246,0.26); z-index:6; }}
    .ve-stack-item {{ display:flex; align-items:center; gap:20px; font-size:36px; font-weight:900; color:#F8FAFC; background:#0B0F1F; border-radius:18px; padding:22px 24px; box-shadow:0 12px 28px rgba(0,0,0,0.35); }}
    .ve-cta-q {{ font-size:66px; font-weight:900; text-align:center; color:#FFFFFF; line-height:1.04; max-width:94%; z-index:6; text-shadow:0 8px 26px rgba(0,0,0,0.55); }}
    .ve-cta-pill {{ display:flex; align-items:center; gap:16px; background:#8B5CF6; color:#FFFFFF; border:4px solid #0B0D12; font-size:30px; font-weight:900; padding:24px 36px; border-radius:999px; box-shadow:0 20px 50px rgba(139,92,246,0.5); z-index:12; max-width:94%; }}
    .ve-cta-sub {{ font-size:36px; font-weight:800; color:#67E8F9; z-index:6; }}

    {sub_css}
    """


def build_studio_format_project(
    plan: ShowcasePlan,
    storyboard: Storyboard,
    voice_clips: list[VoiceClip],
    cfg: EngineConfig,
    truth_base: dict[str, AppTruth] | None,
    project_dir: Path,
    total_duration_s: float,
    narration_wav: Path | None = None,
) -> HyperFramesProject:
    hf_root = Path(project_dir) / "hyperframes"
    hf_assets = hf_root / "assets"
    hf_root.mkdir(parents=True, exist_ok=True)
    hf_assets.mkdir(parents=True, exist_ok=True)

    _copy_runtime(cfg, hf_root)

    fmt: VideoFormat = storyboard.format
    w, h = fmt.width, fmt.height
    fps = cfg.fps
    shots, demo_frames = _prepare_app_media(plan.app_key, truth_base, cfg, hf_assets)
    primary_shot = shots[0] if shots else None
    primary_shot_abs = (hf_root / primary_shot) if primary_shot else None
    crops = _generate_ui_crops(plan.app_key, primary_shot_abs, hf_assets)

    sub_chunks = _build_subtitle_chunks(storyboard, voice_clips, total_duration_s, max_words_per_chunk=4)
    windows = _beat_windows(plan.beats, voice_clips, total_duration_s)

    sections_html: list[str] = []
    scripts_js: list[str] = []
    all_sfx_events: list[dict[str, object]] = []
    light_ranges: list[list[float]] = []
    used_real_count = 0

    for idx, (beat, s_start, s_end) in enumerate(windows):
        is_last = idx == len(windows) - 1
        if beat.is_light_bg:
            light_ranges.append([round(s_start, 3), round(s_end, 3)])
        if (beat.use_real_app and primary_shot) or (beat.use_demo_frames and demo_frames):
            used_real_count += 1
        sec_html, sec_js, sec_sfx = _build_beat_html_js(
            beat=beat,
            plan=plan,
            start_s=s_start,
            end_s=s_end,
            fps=fps,
            w=w,
            h=h,
            shot_rel=primary_shot,
            crops=crops,
            demo_frames=demo_frames,
            is_last=is_last,
        )
        sections_html.append(sec_html)
        scripts_js.append(sec_js)
        all_sfx_events.extend(sec_sfx)

    total_dur_r = round(float(total_duration_s), 3)
    css = _format_css(plan.format_style, w, h, plan.accent_hex, plan.secondary_hex)

    index_html = f"""<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width={w}, height={h}, initial-scale=1.0" />
  <title>{_esc(plan.title)}</title>
  <link rel="stylesheet" href="./runtime/fonts.css" />
  <style>{css}</style>
</head>
<body>
  <div id="main" data-composition-id="main" data-start="0" data-duration="{total_dur_r}" data-width="{w}" data-height="{h}">
    {''.join(sections_html)}
    <div id="subtitle-layer" data-ui="1"><div id="subtitle-box"></div></div>
  </div>
  <script src="./runtime/vendor/gsap.min.js"></script>
  <script src="./runtime/motion.js"></script>
  <script src="./runtime/disney_choreography.js"></script>
  <script>
    (function() {{
      var M = Motion.film({{ fps: {fps}, duration: {total_dur_r}, width: {w}, height: {h}, clock: 'smooth' }});
      var D = window.Disney;
      window.__customRenderers = [];

      {chr(10).join(scripts_js)}

      var SUB_CHUNKS = {json.dumps(sub_chunks, ensure_ascii=False)};
      var LIGHT_RANGES = {json.dumps(light_ranges)};
      var subBox = document.getElementById('subtitle-box');
      var lastSubKey = '';

      function isLightTime(t) {{
        for (var i = 0; i < LIGHT_RANGES.length; i++) {{
          if (t >= LIGHT_RANGES[i][0] && t < LIGHT_RANGES[i][1]) return true;
        }}
        return false;
      }}

      function updateSubs(t) {{
        var lm = isLightTime(t);
        if (lm) subBox.classList.add('light-mode');
        else subBox.classList.remove('light-mode');
        var active = null;
        for (var i = 0; i < SUB_CHUNKS.length; i++) {{
          var c = SUB_CHUNKS[i];
          if (t >= c.s && t <= c.e) {{ active = c; break; }}
        }}
        if (!active) {{
          if (lastSubKey !== 'NONE') {{ subBox.innerHTML = ''; subBox.style.visibility = 'hidden'; lastSubKey = 'NONE'; }}
          return;
        }}
        var activeIdx = -1;
        for (var j = 0; j < active.words.length; j++) {{
          if (t >= active.words[j].s) activeIdx = j;
        }}
        var key = active.s + ':' + activeIdx + ':' + (lm ? 'L' : 'D');
        if (key === lastSubKey) return;
        lastSubKey = key;
        subBox.style.visibility = 'visible';
        var parts = [];
        for (var k = 0; k < active.words.length; k++) {{
          var cls = (k === activeIdx) ? 'sw sw-active' : 'sw';
          var wtxt = String(active.words[k].w).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
          parts.push('<span class="' + cls + '">' + wtxt + '</span>');
        }}
        subBox.innerHTML = parts.join(' ');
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
        "Studio format v4.1 built: style=%s app=%s scenes=%d real_media=%d crops=%s dur=%.2fs",
        plan.format_style,
        plan.app_key,
        len(sections_html),
        used_real_count,
        list(crops.keys()),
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
        theme_name=plan.format_style,
        sfx_events=all_sfx_events,
    )
