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
    rays = []
    for i in range(6):
        ang = i * 60
        rays.append(
            f'<div class="sf-ray" style="background:{color};transform:rotate({ang}deg) translateY(-38px);"></div>'
        )
    return f'<div id="{bid}" class="sf-burst" aria-hidden="true">{"".join(rays)}</div>'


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
    # FORMAT A: pulso_editorial (SafeTune)
    # ==================================================================
    if k == "split_pain_vs_speed":
        html_body = f"""
        <div class="pe-split-wrap" id="wrap-{idx}">
          {sparks}
          <div class="pe-card-pain" id="pe-pain-{idx}" data-ui="1">
            <div class="pe-alert-tag">⚠ Windows saturado</div>
            <div class="pe-pain-title">Lento y lleno de anuncios</div>
            <div class="pe-bar-track"><div class="pe-bar-red" id="pe-bar-{idx}"></div></div>
          </div>
          <div class="pe-clean-title" id="pe-clean-{idx}">¿Y miedo a <span class="c-emerald">romper</span> tu PC?</div>
        </div>
        """
        js += [
            f"D.squashLand(M, '#pe-pain-{idx}', {f0}, {{ dropY: -50, enterFrames: 7 }});",
            f"M.kf('#pe-bar-{idx}', 'scaleX', [[{f0 + 4}, 0.20, 'cruise'], [{f0 + 28}, 0.95, 'whip']]);",
            f"M.kf('#pe-pain-{idx}', 'x', [[{f0 + 26}, 0, 'cruise'], [{f0 + 28}, -14, 'cruise'], [{f0 + 30}, 14, 'cruise'], [{f0 + 32}, 0, 'softLand']]);",
            f"D.oversizeArrival(M, '#pe-clean-{idx}', {f0 + 14}, 1.52, {{ frames: 8, ease: 'crashIn' }});",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 8, 0.45, 0.11);",
        ]

    elif k == "app_full_hero":
        badges = "".join(f'<div class="pe-chip" data-ui="1">{_esc(b)}</div>' for b in beat.badges[:3])
        html_body = f"""
        <div class="sf-stage" id="wrap-{idx}">
          {sparks}
          <div class="pe-hero-head" id="pe-hh-{idx}"><span class="c-emerald">{_esc(beat.headline)}</span></div>
          <div class="pe-hero-sub" id="pe-hs-{idx}">{_esc(beat.subtext)}</div>
          <div class="pe-app-shell sf-sheen-host" id="pe-app-{idx}" data-ui="captured" style="width:{app_w}px;">
            <img class="sf-app-img" src="{shot_rel or ''}" alt="SafeTune" />
            <div class="sf-sheen" id="pe-shn-{idx}" aria-hidden="true"></div>
          </div>
          <div class="pe-chip-row" id="pe-chips-{idx}">{badges}</div>
        </div>
        """
        js += [
            f"D.oversizeArrival(M, '#pe-hh-{idx}', {f0}, 1.62, {{ frames: 8, ease: 'crashIn' }});",
            f"D.squashLand(M, '#pe-app-{idx}', {f0 + 4}, {{ dropY: 80, enterFrames: 8 }});",
            f"M.kf('#pe-app-{idx}', 'scale', [[{f0 + 12}, 1.0, 'cruise'], [{f1}, 1.06, 'cruise']]);",
            _sheen_js(f"#pe-shn-{idx}", f0 + 8, f1),
            f"D.overlapGroup(M, '#pe-chips-{idx} .pe-chip', {f0 + 14}, 4, {{ fromY: 44, fromScale: 0.88 }});",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.10);",
        ]

    elif k == "light_flash_macro_zoom":
        # Crisp Pillow crop of SafeTune's 5 profiles — ZERO clipped text!
        c1 = f0 + max(18, int(dur_f * 0.38))
        c2 = f0 + max(34, int(dur_f * 0.70))
        html_body = f"""
        <div class="sf-stage pe-light-scene" id="wrap-{idx}">
          {sparks}
          <div class="pe-flash-word" id="pe-fw-{idx}">{_esc(beat.headline)}</div>
          <div class="pe-flash-sub" id="pe-fs-{idx}">{_esc(beat.subtext)}</div>
          <div class="sf-crop-card pe-crop-card sf-sheen-host" id="pe-mf-{idx}" data-ui="captured" style="width:{app_w}px;">
            <img class="sf-crop-img" src="{crop_src}" alt="SafeTune perfiles reales" />
            <div class="sf-focus-ring" id="pe-fr1-{idx}" style="left:51%;top:17%;width:48%;height:26%;border-color:{accent};"></div>
            <div class="sf-focus-ring" id="pe-fr2-{idx}" style="left:2%;top:71%;width:48%;height:26%;border-color:{accent};"></div>
            <div class="sf-ripple" id="pe-rip1-{idx}" style="border-color:{accent};"></div>
            <div class="sf-ripple" id="pe-rip2-{idx}" style="border-color:{accent};"></div>
            <div class="sf-sheen" id="pe-msh-{idx}" aria-hidden="true"></div>
            {_svg_cursor(f"pe-cur-{idx}", accent)}
          </div>
          <div class="sf-pill-row" id="pe-pr-{idx}">
            <div class="pe-tag-pill" data-ui="1">PC Modesta</div>
            <div class="pe-tag-pill" data-ui="1">Simular primero</div>
          </div>
        </div>
        """
        js += [
            f"D.oversizeArrival(M, '#pe-fw-{idx}', {f0}, 1.85, {{ frames: 8, ease: 'crashIn' }});",
            f"D.squashLand(M, '#pe-mf-{idx}', {f0 + 4}, {{ dropY: 70, enterFrames: 8 }});",
            _sheen_js(f"#pe-msh-{idx}", f0 + 10, f1),
            f"D.oversizeArrival(M, '#pe-fr1-{idx}', {c1}, 1.28, {{ frames: 7, hideAt: {c2 - 2} }});",
            f"D.arcCursorToEl(M, '#pe-cur-{idx}', {{ x: 180, y: 540 }}, '#pe-fr1-{idx}', {f0 + 10}, 14, {c1}, {{ rippleEl: '#pe-rip1-{idx}', rippleSize: 120, pressTarget: false }});",
            f"D.oversizeArrival(M, '#pe-fr2-{idx}', {c2}, 1.28, {{ frames: 7 }});",
            f"D.arcCursorToEl(M, '#pe-cur-{idx}', {{ x: 760, y: 240 }}, '#pe-fr2-{idx}', {c1 + 10}, 14, {c2}, {{ rippleEl: '#pe-rip2-{idx}', rippleSize: 120, hideAt: {f1}, pressTarget: false }});",
            f"D.overlapGroup(M, '#pe-pr-{idx} .pe-tag-pill', {f0 + 16}, 6, {{ fromY: 36 }});",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.10);",
        ]

    elif k == "app_pan_showcase":
        chips = "".join(f'<div class="pe-tag-pill" data-ui="1">{_esc(b)}</div>' for b in beat.badges[:3])
        c1 = f0 + max(18, int(dur_f * 0.42))
        html_body = f"""
        <div class="sf-stage" id="wrap-{idx}">
          {sparks}
          <div class="pe-mid-head" id="pe-mh-{idx}">{_esc(beat.headline)}</div>
          <div class="sf-crop-card pe-crop-dark sf-sheen-host" id="pe-pf-{idx}" data-ui="captured" style="width:{app_w}px;">
            <img class="sf-crop-img" src="{crop_src}" alt="SafeTune botones claros" />
            <div class="sf-focus-ring" id="pe-pfr-{idx}" style="left:2%;top:44%;width:48%;height:26%;border-color:{accent};"></div>
            <div class="sf-ripple" id="pe-prip-{idx}" style="border-color:{accent};"></div>
            <div class="sf-sheen" id="pe-psh-{idx}" aria-hidden="true"></div>
            {_svg_cursor(f"pe-pcur-{idx}", accent)}
          </div>
          <div class="pe-tag-row" id="pe-tr-{idx}">{chips}</div>
        </div>
        """
        js += [
            f"D.oversizeArrival(M, '#pe-mh-{idx}', {f0}, 1.48, {{ frames: 8 }});",
            f"D.squashLand(M, '#pe-pf-{idx}', {f0 + 3}, {{ dropY: -50, enterFrames: 8 }});",
            f"M.kf('#pe-pf-{idx}', 'scale', [[{f0}, 0.98, 'cruise'], [{f1}, 1.05, 'cruise']]);",
            _sheen_js(f"#pe-psh-{idx}", f0 + 8, f1),
            f"D.oversizeArrival(M, '#pe-pfr-{idx}', {c1}, 1.25, {{ frames: 7 }});",
            f"D.arcCursorToEl(M, '#pe-pcur-{idx}', {{ x: 820, y: 180 }}, '#pe-pfr-{idx}', {f0 + 12}, 16, {c1}, {{ rippleEl: '#pe-prip-{idx}', rippleSize: 120, hideAt: {f1}, pressTarget: false }});",
            f"D.overlapGroup(M, '#pe-tr-{idx} .pe-tag-pill', {f0 + 14}, 5, {{ fromY: 36 }});",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.10);",
        ]

    elif k == "rollback_shield_payoff":
        html_body = f"""
        <div class="sf-stage pe-light-scene" id="wrap-{idx}">
          {sparks}
          <div class="pe-mid-head pe-ink-dark" id="pe-rh-{idx}">{_esc(beat.headline)}</div>
          <div class="pe-shield-box" id="pe-sh-{idx}" data-ui="1">
            {_svg_shield(accent, 148)}
            <div class="pe-undo-row" id="pe-ur-{idx}">{_svg_undo("#111827", 50)}<span>{_esc(beat.subtext)}</span></div>
          </div>
          <div class="pe-proof-row" id="pe-pr-{idx}">
            <div class="pe-proof-chip" data-ui="1">✓ Copia automática</div>
            <div class="pe-proof-chip" data-ui="1">✓ 1 clic para volver</div>
          </div>
        </div>
        """
        js += [
            f"D.oversizeArrival(M, '#pe-rh-{idx}', {f0}, 1.5, {{ frames: 8 }});",
            f"D.squashLand(M, '#pe-sh-{idx}', {f0 + 4}, {{ dropY: -80, enterFrames: 8 }});",
            f"D.squashPress(M, '#pe-sh-{idx}', {f0 + 24}, {{ scaleX: 1.09, scaleY: 0.90, yDip: 8 }});",
            f"D.overlapGroup(M, '#pe-pr-{idx} .pe-proof-chip', {f0 + 14}, 5, {{ fromY: 38 }});",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 8, 0.4, 0.11);",
        ]

    elif k == "editorial_cta":
        click_f = max(f0 + 14, f1 - 22)
        html_body = f"""
        <div class="sf-stage" id="wrap-{idx}">
          {sparks}
          <div class="pe-cta-q" id="pe-cq-{idx}">{_esc(beat.headline)}</div>
          <div class="pe-cta-pill" id="pe-cpill-{idx}" data-ui="1">
            <span class="pe-dot-live" aria-hidden="true"></span>
            <span>{_esc(beat.badges[0] if beat.badges else plan.github_url)}</span>
          </div>
          <div class="pe-cta-note" id="pe-cn-{idx}">{_esc(beat.subtext)}</div>
          {_svg_cursor(f"pe-ctacur-{idx}", accent)}
        </div>
        """
        js += [
            f"D.oversizeArrival(M, '#pe-cq-{idx}', {f0}, 1.55, {{ frames: 8, ease: 'crashIn' }});",
            f"D.squashLand(M, '#pe-cpill-{idx}', {f0 + 6}, {{ dropY: 50, enterFrames: 8 }});",
            f"D.anticipateLaunch(M, '#pe-cn-{idx}', {f0 + 12}, 0, 34, {{ mode: 'enter', launchFrames: 8 }});",
            f"D.arcCursorToEl(M, '#pe-ctacur-{idx}', {{ x: {int(w * 0.86)}, y: {int(h * 0.72)} }}, '#pe-cpill-{idx}', {max(f0 + 8, click_f - 16)}, 15, {click_f}, {{ hideAt: {f1} }});",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.4, 0.11);",
        ]

    # ==================================================================
    # FORMAT B: dolor_a_prueba (StreamLite)
    # ==================================================================
    elif k == "lag_window_pain_sim":
        html_body = f"""
        <div class="sf-stage dp-stage" id="wrap-{idx}">
          {sparks}
          <div class="dp-hook-head" id="dp-hh-{idx}">{_esc(beat.headline)}</div>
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
        </div>
        """
        js += [
            f"D.oversizeArrival(M, '#dp-hh-{idx}', {f0}, 1.56, {{ frames: 8, ease: 'crashIn' }});",
            f"D.squashLand(M, '#dp-win-{idx}', {f0 + 3}, {{ dropY: -60, enterFrames: 7 }});",
            f"M.kf('#dp-spin-{idx}', 'rotation', [[{f0}, 0, 'cruise'], [{f1}, 960, 'cruise']]);",
            f"M.count('#dp-ram-{idx}', {{ from: 22, to: 88, at: {f0 + 6}, frames: {min(36, dur_f - 12)}, round: true, format: v => v + '%' }});",
            f"M.count('#dp-fps-{idx}', {{ from: 60, to: 19, at: {f0 + 6}, frames: {min(36, dur_f - 12)}, round: true, format: v => String(v) }});",
            f"M.kf('#dp-ramfill-{idx}', 'scaleX', [[{f0 + 6}, 0.22, 'cruise'], [{f0 + 40}, 0.90, 'whip']]);",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.11);",
        ]

    elif k == "app_full_hero_badge":
        badges = "".join(f'<div class="dp-badge" data-ui="1">{_esc(b)}</div>' for b in beat.badges[:3])
        html_body = f"""
        <div class="sf-stage dp-stage" id="wrap-{idx}">
          {sparks}
          <div class="dp-brand-head" id="dp-bh-{idx}">{_esc(beat.headline)}</div>
          <div class="dp-hero-sub" id="dp-bs-{idx}">{_esc(beat.subtext)}</div>
          <div class="dp-app-shell sf-sheen-host" id="dp-app-{idx}" data-ui="captured" style="width:{app_w}px;">
            <img class="sf-app-img" src="{shot_rel or ''}" alt="StreamLite" />
            <div class="dp-ram-pill" id="dp-rp-{idx}" data-ui="1">{_esc(beat.callout_label)}</div>
            <div class="sf-sheen" id="dp-shn-{idx}" aria-hidden="true"></div>
          </div>
          <div class="dp-badge-row" id="dp-br-{idx}">{badges}</div>
        </div>
        """
        js += [
            f"D.oversizeArrival(M, '#dp-bh-{idx}', {f0}, 1.62, {{ frames: 8, ease: 'crashIn' }});",
            f"D.squashLand(M, '#dp-app-{idx}', {f0 + 4}, {{ dropY: 70, enterFrames: 8 }});",
            f"M.kf('#dp-app-{idx}', 'scale', [[{f0 + 12}, 1.0, 'cruise'], [{f1}, 1.06, 'cruise']]);",
            _sheen_js(f"#dp-shn-{idx}", f0 + 8, f1),
            f"D.oversizeArrival(M, '#dp-rp-{idx}', {f0 + 12}, 1.85, {{ frames: 7, ease: 'crashIn' }});",
            f"D.overlapGroup(M, '#dp-br-{idx} .dp-badge', {f0 + 15}, 4, {{ fromY: 36 }});",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.10);",
        ]

    elif k == "highway_analogy_vs":
        html_body = f"""
        <div class="sf-stage dp-stage" id="wrap-{idx}">
          {sparks}
          <div class="dp-mid-head" id="dp-ah-{idx}">{_esc(beat.headline)}</div>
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
        </div>
        """
        js += [
            f"D.oversizeArrival(M, '#dp-ah-{idx}', {f0}, 1.5, {{ frames: 8 }});",
            f"D.squashLand(M, '#dp-lb-{idx}', {f0 + 4}, {{ dropY: -48, enterFrames: 7 }});",
            f"D.squashLand(M, '#dp-lg-{idx}', {f0 + 8}, {{ dropY: 48, enterFrames: 7 }});",
            f"M.kf('#dp-run-{idx}', 'x', [[{f0 + 10}, 0, 'cruise'], [{f0 + 36}, {int(w * 0.72)}, 'whip'], [{f0 + 38}, 0, 'cruise'], [{f0 + 68}, {int(w * 0.72)}, 'whip'], [{f0 + 70}, 0, 'cruise'], [{f1}, {int(w * 0.72)}, 'whip']]);",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.11);",
        ]

    elif k == "app_macro_zoom_click":
        c1 = f0 + max(18, int(dur_f * 0.40))
        c2 = f0 + max(32, int(dur_f * 0.72))
        html_body = f"""
        <div class="sf-stage dp-stage" id="wrap-{idx}">
          {sparks}
          <div class="dp-mid-head" id="dp-mh-{idx}">{_esc(beat.headline)}</div>
          <div class="sf-crop-card dp-crop-card sf-sheen-host" id="dp-mf-{idx}" data-ui="captured" style="width:{app_w}px;">
            <img class="sf-crop-img" src="{crop_src}" alt="StreamLite controles reales" />
            <div class="sf-focus-ring" id="dp-fr1-{idx}" style="left:1%;top:10%;width:40%;height:84%;border-color:{sec};"></div>
            <div class="sf-focus-ring" id="dp-fr2-{idx}" style="left:76%;top:22%;width:22%;height:15%;border-color:{accent};"></div>
            <div class="sf-ripple" id="dp-rip1-{idx}" style="border-color:{sec};"></div>
            <div class="sf-ripple" id="dp-rip2-{idx}" style="border-color:{accent};"></div>
            <div class="sf-sheen" id="dp-msh-{idx}" aria-hidden="true"></div>
            {_svg_cursor(f"dp-cur-{idx}", sec)}
          </div>
          <div class="dp-badge-row" id="dp-br2-{idx}">
            <div class="dp-badge" data-ui="1">Audio en vivo</div>
            <div class="dp-badge" data-ui="1">Iniciar Grabación</div>
          </div>
        </div>
        """
        js += [
            f"D.oversizeArrival(M, '#dp-mh-{idx}', {f0}, 1.5, {{ frames: 8 }});",
            f"D.squashLand(M, '#dp-mf-{idx}', {f0 + 4}, {{ dropY: 60, enterFrames: 8 }});",
            _sheen_js(f"#dp-msh-{idx}", f0 + 8, f1),
            f"D.oversizeArrival(M, '#dp-fr1-{idx}', {c1}, 1.25, {{ frames: 7, hideAt: {c2 - 2} }});",
            f"D.arcCursorToEl(M, '#dp-cur-{idx}', {{ x: 800, y: 80 }}, '#dp-fr1-{idx}', {f0 + 10}, 14, {c1}, {{ rippleEl: '#dp-rip1-{idx}', rippleSize: 110, pressTarget: false }});",
            f"D.oversizeArrival(M, '#dp-fr2-{idx}', {c2}, 1.35, {{ frames: 7 }});",
            f"D.arcCursorToEl(M, '#dp-cur-{idx}', {{ x: 240, y: 175 }}, '#dp-fr2-{idx}', {c1 + 8}, 14, {c2}, {{ rippleEl: '#dp-rip2-{idx}', rippleSize: 120, hideAt: {f1}, pressTarget: false }});",
            f"D.overlapGroup(M, '#dp-br2-{idx} .dp-badge', {f0 + 16}, 5, {{ fromY: 36 }});",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.10);",
        ]

    elif k == "app_live_demo_chips":
        chips = "".join(f'<div class="dp-badge" data-ui="1">{_esc(b)}</div>' for b in beat.badges[:3])
        if demo_frames:
            media_inner = "".join(
                f'<img class="demo-seq-img" id="dp-dm-{idx}-{fi}" src="{src}" style="display:{"block" if fi == 0 else "none"};" alt="" />'
                for fi, src in enumerate(demo_frames)
            )
        else:
            media_inner = f'<img class="sf-app-img" src="{shot_rel or ""}" alt="StreamLite demo" />'
        html_body = f"""
        <div class="sf-stage dp-stage" id="wrap-{idx}">
          {sparks}
          <div class="dp-mid-head" id="dp-lh-{idx}">{_esc(beat.headline)}</div>
          <div class="dp-app-shell sf-sheen-host" id="dp-la-{idx}" data-ui="captured" style="width:{app_w}px;">
            {media_inner}
            <div class="sf-sheen" id="dp-lsh-{idx}" aria-hidden="true"></div>
          </div>
          <div class="dp-badge-row" id="dp-lc-{idx}">{chips}</div>
        </div>
        """
        js += [
            f"D.oversizeArrival(M, '#dp-lh-{idx}', {f0}, 1.5, {{ frames: 8 }});",
            f"D.squashLand(M, '#dp-la-{idx}', {f0 + 3}, {{ dropY: -48, enterFrames: 8 }});",
            f"M.kf('#dp-la-{idx}', 'scale', [[{f0}, 0.98, 'cruise'], [{f1}, 1.06, 'cruise']]);",
            _sheen_js(f"#dp-lsh-{idx}", f0 + 8, f1),
            f"D.overlapGroup(M, '#dp-lc-{idx} .dp-badge', {f0 + 12}, 4, {{ fromY: 36 }});",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.10);",
        ]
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
        click_f = max(f0 + 14, f1 - 22)
        html_body = f"""
        <div class="sf-stage dp-stage" id="wrap-{idx}">
          {sparks}
          <div class="dp-cta-q" id="dp-cq-{idx}">{_esc(beat.headline)}</div>
          <div class="dp-cta-btn" id="dp-cb-{idx}" data-ui="1">{_esc(beat.badges[0] if beat.badges else plan.github_url)}</div>
          <div class="dp-cta-sub" id="dp-cs-{idx}">{_esc(beat.subtext)}</div>
          {_svg_cursor(f"dp-cc-{idx}", sec)}
        </div>
        """
        js += [
            f"D.oversizeArrival(M, '#dp-cq-{idx}', {f0}, 1.56, {{ frames: 8, ease: 'crashIn' }});",
            f"D.squashLand(M, '#dp-cb-{idx}', {f0 + 6}, {{ dropY: 48, enterFrames: 8 }});",
            f"D.anticipateLaunch(M, '#dp-cs-{idx}', {f0 + 12}, 0, 30, {{ mode: 'enter', launchFrames: 8 }});",
            f"D.arcCursorToEl(M, '#dp-cc-{idx}', {{ x: {int(w * 0.85)}, y: {int(h * 0.72)} }}, '#dp-cb-{idx}', {max(f0 + 8, click_f - 16)}, 15, {click_f}, {{ hideAt: {f1} }});",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.4, 0.11);",
        ]

    # ==================================================================
    # FORMAT C: joya_interactiva (ClipCut) — surgical Pillow crops + 2 clicks!
    # ==================================================================
    elif k == "chat_error_pain_hook":
        html_body = f"""
        <div class="sf-stage ji-stage" id="wrap-{idx}">
          {sparks}
          <div class="ji-hook-head" id="ji-hh-{idx}">{_esc(beat.headline)}</div>
          <div class="ji-chat-card" id="ji-cc-{idx}" data-ui="1" style="width:{int(w * 0.89)}px;">
            <div class="ji-file-row">
              <div class="ji-file-ico">MP4</div>
              <div class="ji-file-meta">
                <div class="ji-file-name">clip_final.mp4</div>
                <div class="ji-file-sz">48.2 MB</div>
              </div>
            </div>
            <div class="ji-err-banner" id="ji-eb-{idx}">✕ Demasiado pesado · Límite 10 MB</div>
          </div>
        </div>
        """
        js += [
            f"D.oversizeArrival(M, '#ji-hh-{idx}', {f0}, 1.6, {{ frames: 8, ease: 'crashIn' }});",
            f"D.squashLand(M, '#ji-cc-{idx}', {f0 + 3}, {{ dropY: -65, enterFrames: 7 }});",
            f"D.oversizeArrival(M, '#ji-eb-{idx}', {f0 + 13}, 1.55, {{ frames: 6, ease: 'crashIn' }});",
            f"D.cameraPunch(M, '#wrap-{idx}', {f0 + 14}, 14);",
            f"M.kf('#ji-cc-{idx}', 'x', [[{f0 + 16}, 0, 'cruise'], [{f0 + 18}, -22, 'cruise'], [{f0 + 20}, 22, 'cruise'], [{f0 + 22}, -14, 'cruise'], [{f0 + 24}, 10, 'cruise'], [{f0 + 26}, 0, 'softLand']]);",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 8, 0.4, 0.11);",
        ]
        _sfx("slam", f0 + 1, 0.0)
        _sfx("pop", f0 + 4, -2.0)
        _sfx("slam", f0 + 14, 1.0)

    elif k == "app_full_hero_stamps":
        stamps = "".join(f'<div class="ji-stamp-chip" data-ui="1">{_esc(b)}</div>' for b in beat.badges[:3])
        html_body = f"""
        <div class="sf-stage ji-stage" id="wrap-{idx}">
          {sparks}
          <div class="ji-brand-head" id="ji-bh-{idx}">{_esc(beat.headline)}</div>
          <div class="ji-sub-head" id="ji-sh-{idx}">{_esc(beat.subtext)}</div>
          <div class="ji-app-shell sf-sheen-host" id="ji-app-{idx}" data-ui="captured" style="width:{app_w}px;">
            <img class="sf-app-img" src="{shot_rel or ''}" alt="ClipCut" />
            <div class="sf-sheen" id="ji-shn-{idx}" aria-hidden="true"></div>
          </div>
          <div class="ji-stamp-row" id="ji-sr-{idx}">{stamps}</div>
        </div>
        """
        js += [
            f"D.oversizeArrival(M, '#ji-bh-{idx}', {f0}, 1.65, {{ frames: 8, ease: 'crashIn' }});",
            f"D.squashLand(M, '#ji-app-{idx}', {f0 + 4}, {{ dropY: 75, enterFrames: 8 }});",
            f"M.kf('#ji-app-{idx}', 'scale', [[{f0 + 12}, 1.0, 'cruise'], [{f1}, 1.06, 'cruise']]);",
            _sheen_js(f"#ji-shn-{idx}", f0 + 8, f1),
            f"D.overlapGroup(M, '#ji-sr-{idx} .ji-stamp-chip', {f0 + 14}, 4, {{ fromY: 42, tiltDeg: 3.0 }});",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.10);",
        ]
        _sfx("slam", f0 + 1, -1.0)
        _sfx("pop", f0 + 14, -2.0)
        _sfx("pop", f0 + 18, -2.0)
        _sfx("ding", f0 + 22, -1.0)

    elif k == "app_macro_click_stamp":
        # EXACT grid-measured Pillow crop of PRESET DE EXPORTACIÓN:
        #   Discord <10 MB  -> left:50% top:12% width:45% height:18%
        #   WhatsApp <25 MB -> left:4%  top:34% width:44% height:18%
        c1 = f0 + max(18, int(dur_f * 0.36))
        c2 = f0 + max(34, int(dur_f * 0.62))
        stamp_f = c2 + 8
        html_body = f"""
        <div class="sf-stage ji-stage" id="wrap-{idx}">
          {sparks}
          <div class="ji-mid-head" id="ji-mh-{idx}">{_esc(beat.headline)}</div>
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
        </div>
        """
        js += [
            f"D.oversizeArrival(M, '#ji-mh-{idx}', {f0}, 1.52, {{ frames: 8, ease: 'crashIn' }});",
            f"D.squashLand(M, '#ji-mf-{idx}', {f0 + 3}, {{ dropY: 55, enterFrames: 7 }});",
            _sheen_js(f"#ji-msh-{idx}", f0 + 8, f1),
            f"D.oversizeArrival(M, '#ji-fr1-{idx}', {c1}, 1.32, {{ frames: 6, hideAt: {c2 - 2} }});",
            f"D.arcCursorToEl(M, '#ji-cur-{idx}', {{ x: 180, y: 520 }}, '#ji-fr1-{idx}', {f0 + 9}, 13, {c1}, {{ rippleEl: '#ji-rip1-{idx}', rippleEl2: '#ji-rip1b-{idx}', burstEl: '#ji-br1-{idx}', rippleSize: 120, pressTarget: false }});",
            f"D.oversizeArrival(M, '#ji-fr2-{idx}', {c2}, 1.32, {{ frames: 6 }});",
            f"D.arcCursorToEl(M, '#ji-cur-{idx}', {{ x: 700, y: 150 }}, '#ji-fr2-{idx}', {c1 + 7}, 13, {c2}, {{ rippleEl: '#ji-rip2-{idx}', rippleEl2: '#ji-rip2b-{idx}', burstEl: '#ji-br2-{idx}', rippleSize: 120, hideAt: {f1}, pressTarget: false }});",
            f"D.squashLand(M, '#ji-cbar-{idx}', {c1 + 2}, {{ dropY: 36, enterFrames: 7 }});",
            f"M.kf('#ji-cfill-{idx}', 'scaleX', [[{c1 + 4}, 0.08, 'cruise'], [{stamp_f}, 1.0, 'whip']]);",
            f"M.count('#ji-cval-{idx}', {{ from: 48, to: 9, at: {c1 + 4}, frames: {max(12, stamp_f - (c1 + 4))}, round: true, format: v => v + '.5 MB' }});",
            f"D.oversizeArrival(M, '#ji-st-{idx}', {stamp_f}, 2.2, {{ frames: 8, fromRotation: -12, ease: 'crashIn' }});",
            f"D.cameraPunch(M, '#wrap-{idx}', {stamp_f + 2}, 12);",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.11);",
        ]
        _sfx("pop", f0 + 3, -2.0)
        _sfx("click", c1, 1.5)
        _sfx("ding", c1 + 2, -2.0)
        _sfx("click", c2, 1.5)
        _sfx("ding", c2 + 2, -2.0)
        _sfx("slam", stamp_f + 1, 1.0)
        _sfx("chime", stamp_f + 3, -1.0)

    elif k == "app_macro_reels_trick":
        # EXACT grid-measured Pillow crop of TRANSFORMACIÓN Y AUDIO PRO:
        #   9:16 -> left:35% top:10% width:10% height:8%
        #   2x   -> left:51% top:20% width:8%  height:8%
        c1 = f0 + max(18, int(dur_f * 0.38))
        c2 = f0 + max(36, int(dur_f * 0.68))
        chips = "".join(f'<div class="ji-trick-pill" data-ui="1">{_esc(b)}</div>' for b in beat.badges[:2])
        html_body = f"""
        <div class="sf-stage ji-stage" id="wrap-{idx}">
          {sparks}
          <div class="ji-mid-head" id="ji-rh-{idx}">{_esc(beat.headline)}</div>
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
        </div>
        """
        js += [
            f"D.oversizeArrival(M, '#ji-rh-{idx}', {f0}, 1.52, {{ frames: 8, ease: 'crashIn' }});",
            f"D.squashLand(M, '#ji-rf-{idx}', {f0 + 3}, {{ dropY: -50, enterFrames: 8 }});",
            _sheen_js(f"#ji-rsh-{idx}", f0 + 8, f1),
            f"D.oversizeArrival(M, '#ji-rfr1-{idx}', {c1}, 1.35, {{ frames: 6, hideAt: {c2 - 2} }});",
            f"D.arcCursorToEl(M, '#ji-rcur-{idx}', {{ x: 180, y: 500 }}, '#ji-rfr1-{idx}', {f0 + 10}, 14, {c1}, {{ rippleEl: '#ji-rrip1-{idx}', rippleEl2: '#ji-rrip1b-{idx}', burstEl: '#ji-rbr1-{idx}', rippleSize: 110, pressTarget: false }});",
            f"D.oversizeArrival(M, '#ji-rfr2-{idx}', {c2}, 1.35, {{ frames: 6 }});",
            f"D.arcCursorToEl(M, '#ji-rcur-{idx}', {{ x: 400, y: 110 }}, '#ji-rfr2-{idx}', {c1 + 8}, 12, {c2}, {{ rippleEl: '#ji-rrip2-{idx}', rippleEl2: '#ji-rrip2b-{idx}', burstEl: '#ji-rbr2-{idx}', rippleSize: 110, hideAt: {f1}, pressTarget: false }});",
            f"D.overlapGroup(M, '#ji-tr-{idx} .ji-trick-pill', {f0 + 14}, 6, {{ fromY: 36, tiltDeg: 2.2 }});",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.10);",
        ]
        _sfx("pop", f0 + 3, -2.0)
        _sfx("click", c1, 1.5)
        _sfx("ding", c1 + 2, -2.0)
        _sfx("click", c2, 1.5)
        _sfx("ding", c2 + 2, -2.0)
        _sfx("pop", f0 + 15, -2.5)
        _sfx("pop", f0 + 21, -2.5)

    elif k == "ojo_honest_caveat":
        items = "".join(
            f'<div class="ji-ojo-item" data-ui="1"><span class="ji-ojo-dot" style="background:{"#FACC15" if i < 2 else "#22C55E"};"></span><span>{_esc(b)}</span></div>'
            for i, b in enumerate(beat.badges[:3])
        )
        html_body = f"""
        <div class="sf-stage ji-stage" id="wrap-{idx}">
          {sparks}
          <div class="ji-ojo-head" id="ji-oh-{idx}">{_svg_warn("#FACC15", 80)}<span>{_esc(beat.headline)}</span></div>
          <div class="ji-ojo-card" id="ji-oc-{idx}" data-ui="1" style="width:{int(w * 0.88)}px;">{items}</div>
        </div>
        """
        js += [
            f"D.oversizeArrival(M, '#ji-oh-{idx}', {f0}, 1.65, {{ frames: 8, ease: 'crashIn' }});",
            f"D.squashLand(M, '#ji-oc-{idx}', {f0 + 4}, {{ dropY: 55, enterFrames: 8 }});",
            f"D.overlapGroup(M, '#ji-oc-{idx} .ji-ojo-item', {f0 + 10}, 6, {{ fromX: -60, fromY: 0 }});",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.35, 0.11);",
        ]
        _sfx("slam", f0 + 1, -1.0)
        _sfx("pop", f0 + 10, -2.0)
        _sfx("pop", f0 + 16, -2.0)
        _sfx("pop", f0 + 22, -2.0)

    else:  # joya_cta
        click_f = max(f0 + 14, f1 - 22)
        html_body = f"""
        <div class="sf-stage ji-stage" id="wrap-{idx}">
          {sparks}
          <div class="ji-cta-q" id="ji-cq-{idx}">{_esc(beat.headline)}</div>
          <div class="ji-cta-pill" id="ji-cp-{idx}" data-ui="1">
            {_svg_check(sec, 46)}
            <span>{_esc(beat.badges[0] if beat.badges else plan.github_url)}</span>
          </div>
          <div class="ji-cta-sub" id="ji-cs-{idx}">{_esc(beat.subtext)}</div>
          <div class="sf-ripple" id="ji-crip-{idx}" style="border-color:{sec};"></div>
          <div class="sf-ripple" id="ji-crip2-{idx}" style="border-color:#FFFFFF;"></div>
          {_spark_burst_html(f"ji-cbr-{idx}", sec)}
          {_svg_cursor(f"ji-cc-{idx}", accent)}
        </div>
        """
        js += [
            f"D.oversizeArrival(M, '#ji-cq-{idx}', {f0}, 1.56, {{ frames: 8, ease: 'crashIn' }});",
            f"D.squashLand(M, '#ji-cp-{idx}', {f0 + 6}, {{ dropY: 48, enterFrames: 8 }});",
            f"D.anticipateLaunch(M, '#ji-cs-{idx}', {f0 + 12}, 0, 32, {{ mode: 'enter', launchFrames: 8 }});",
            f"D.arcCursorToEl(M, '#ji-cc-{idx}', {{ x: {int(w * 0.85)}, y: {int(h * 0.72)} }}, '#ji-cp-{idx}', {max(f0 + 8, click_f - 16)}, 15, {click_f}, {{ rippleEl: '#ji-crip-{idx}', rippleEl2: '#ji-crip2-{idx}', burstEl: '#ji-cbr-{idx}', rippleSize: 160, hideAt: {f1} }});",
            f"D.cameraPunch(M, '#wrap-{idx}', {click_f + 2}, 9);",
            f"D.livingDrift(M, '#wrap-{idx}', {f0}, {f1}, 4, 7, 0.4, 0.11);",
        ]
        _sfx("slam", f0 + 1, -1.0)
        _sfx("pop", f0 + 7, -1.5)
        _sfx("click", click_f, 2.0)
        _sfx("chime", click_f + 2, 0.0)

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
    .sf-burst {{ position:absolute; width:0; height:0; pointer-events:none; z-index:38; }}
    .sf-ray {{ position:absolute; left:-5px; top:-14px; width:10px; height:28px; border-radius:999px; }}
    .sf-sheen-host {{ position:relative; overflow:hidden; }}
    .sf-sheen {{ position:absolute; top:-40%; left:0; width:260px; height:180%; background:linear-gradient(105deg, transparent 0%, rgba(255,255,255,0.22) 50%, transparent 100%); pointer-events:none; z-index:15; transform:skewX(-18deg); }}
    .sf-crop-card {{ position:relative; border-radius:26px; border:4.5px solid #38BDF8; background:#0F1117; overflow:hidden; box-shadow:0 28px 64px rgba(0,0,0,0.45); z-index:5; }}
    .sf-focus-ring {{ position:absolute; border:5px solid {accent}; border-radius:14px; box-shadow:0 0 28px rgba(56,189,248,0.65); pointer-events:none; z-index:20; }}
    .sf-cursor {{ position:absolute; left:0; top:0; z-index:45; pointer-events:none; filter:drop-shadow(0 10px 18px rgba(0,0,0,0.5)); }}
    .sf-ripple {{ position:absolute; border-radius:50%; border:6px solid {accent}; pointer-events:none; z-index:35; }}
    .sf-pill-row {{ display:flex; flex-wrap:wrap; gap:16px; justify-content:center; z-index:5; }}

    /* ---- Formato A: pulso_editorial ---- */
    .pe-split-wrap {{ position:absolute; inset:0; display:flex; flex-direction:column; justify-content:center; align-items:center; background:linear-gradient(170deg, #F8F7F2 0%, #EFECE1 41%, #091310 41.2%, #0B1914 100%); padding:120px 56px 460px 56px; gap:110px; }}
    .pe-card-pain {{ background:#FFFFFF; color:#111827; border:4px solid #111827; border-radius:28px; padding:34px 40px; width:880px; box-shadow:0 22px 44px rgba(17,24,39,0.16); display:flex; flex-direction:column; gap:18px; z-index:5; }}
    .pe-alert-tag {{ font-size:30px; font-weight:900; color:#F43F5E; }}
    .pe-pain-title {{ font-size:52px; font-weight:900; line-height:1.05; letter-spacing:-0.03em; }}
    .pe-bar-track {{ width:100%; height:26px; background:#E5E7EB; border-radius:999px; overflow:hidden; border:2.5px solid #111827; }}
    .pe-bar-red {{ width:100%; height:100%; background:#F43F5E; transform-origin:left center; }}
    .pe-clean-title {{ font-size:66px; font-weight:900; color:#FFFFFF; text-align:center; line-height:1.04; letter-spacing:-0.03em; z-index:5; }}
    .c-emerald {{ color:#10B981; }}
    .pe-hero-head {{ font-size:94px; font-weight:900; letter-spacing:-0.04em; line-height:0.95; z-index:5; }}
    .pe-hero-sub {{ font-size:36px; font-weight:700; color:#A7F3D0; z-index:5; }}
    .pe-mid-head {{ font-size:62px; font-weight:900; letter-spacing:-0.03em; text-align:center; line-height:1.04; color:#FFFFFF; z-index:5; }}
    .pe-ink-dark {{ color:#111827; }}
    .pe-flash-word {{ font-size:108px; font-weight:900; letter-spacing:-0.045em; color:#111827; line-height:0.92; text-align:center; z-index:5; }}
    .pe-flash-sub {{ font-size:38px; font-weight:800; color:#10B981; text-align:center; z-index:5; }}
    .pe-app-shell {{ border-radius:24px; border:3.5px solid #10B981; padding:10px; background:#0F1412; box-shadow:0 28px 64px rgba(16,185,129,0.22); z-index:5; }}
    .pe-crop-card {{ border-color:#111827; }}
    .pe-crop-dark {{ border-color:#10B981; }}
    .pe-chip-row, .pe-tag-row, .pe-proof-row {{ display:flex; flex-wrap:wrap; gap:16px; justify-content:center; z-index:5; }}
    .pe-chip {{ background:#111E19; border:2.5px solid #10B981; color:#ECFDF5; font-size:30px; font-weight:800; padding:12px 26px; border-radius:999px; }}
    .pe-tag-pill {{ background:#10B981; color:#06130E; font-size:30px; font-weight:900; padding:12px 28px; border-radius:16px; }}
    .pe-shield-box {{ background:#FFFFFF; color:#111827; border:4.5px solid #111827; border-radius:36px; padding:54px 74px; display:flex; flex-direction:column; align-items:center; gap:28px; box-shadow:0 24px 52px rgba(17,24,39,0.18); z-index:5; }}
    .pe-undo-row {{ display:flex; align-items:center; gap:18px; font-size:44px; font-weight:900; color:#111827; }}
    .pe-proof-chip {{ background:#111827; color:#FFFFFF; font-size:32px; font-weight:800; padding:16px 32px; border-radius:999px; }}
    .pe-cta-q {{ font-size:68px; font-weight:900; text-align:center; line-height:1.05; letter-spacing:-0.03em; max-width:92%; z-index:5; }}
    .pe-cta-pill {{ display:flex; align-items:center; gap:18px; background:#10B981; color:#06130E; font-size:34px; font-weight:900; padding:24px 44px; border-radius:999px; box-shadow:0 18px 40px rgba(16,185,129,0.34); z-index:5; }}
    .pe-dot-live {{ width:16px; height:16px; border-radius:50%; background:#06130E; }}
    .pe-cta-note {{ font-size:36px; font-weight:700; color:#A7F3D0; z-index:5; }}

    /* ---- Formato B: dolor_a_prueba ---- */
    .dp-stage {{ background:radial-gradient(circle at 50% 25%, rgba(255,77,46,0.20) 0%, #08090E 65%); }}
    .dp-hook-head {{ font-size:74px; font-weight:900; text-align:center; line-height:1.0; letter-spacing:-0.03em; color:#FFFFFF; z-index:5; }}
    .dp-mid-head {{ font-size:64px; font-weight:900; text-align:center; line-height:1.02; color:#FFFFFF; z-index:5; }}
    .dp-brand-head {{ font-size:96px; font-weight:900; letter-spacing:-0.04em; color:#FF9F1C; line-height:0.95; z-index:5; }}
    .dp-hero-sub {{ font-size:38px; font-weight:800; color:#FDE68A; z-index:5; }}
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
    .dp-cta-q {{ font-size:74px; font-weight:900; text-align:center; color:#FFFFFF; line-height:1.02; z-index:5; }}
    .dp-cta-btn {{ background:#FF4D2E; color:#FFFFFF; font-size:34px; font-weight:900; padding:26px 46px; border-radius:18px; box-shadow:0 20px 44px rgba(255,77,46,0.38); z-index:5; }}
    .dp-cta-sub {{ font-size:34px; font-weight:700; color:#FDE68A; z-index:5; }}

    /* ---- Formato C: joya_interactiva ---- */
    .ji-stage {{ background:radial-gradient(circle at 50% 24%, rgba(56,189,248,0.22) 0%, #0C101C 68%); }}
    .ji-hook-head {{ font-size:72px; font-weight:900; text-align:center; line-height:1.02; color:#FFFFFF; max-width:92%; z-index:5; }}
    .ji-brand-head {{ font-size:98px; font-weight:900; letter-spacing:-0.04em; color:#38BDF8; line-height:0.95; z-index:5; }}
    .ji-sub-head {{ font-size:38px; font-weight:700; color:#BAE6FD; z-index:5; }}
    .ji-mid-head {{ font-size:66px; font-weight:900; text-align:center; line-height:1.04; color:#FFFFFF; max-width:94%; z-index:5; }}
    .ji-chat-card {{ background:#151B2E; border:3.5px solid #334155; border-radius:30px; padding:38px; display:flex; flex-direction:column; gap:28px; box-shadow:0 26px 60px rgba(0,0,0,0.45); z-index:5; }}
    .ji-file-row {{ display:flex; align-items:center; gap:26px; background:#0E1322; border-radius:22px; padding:26px; border:2px solid #26304A; }}
    .ji-file-ico {{ width:96px; height:96px; border-radius:20px; background:#38BDF8; color:#090D16; font-size:30px; font-weight:900; display:flex; align-items:center; justify-content:center; }}
    .ji-file-name {{ font-size:40px; font-weight:900; color:#FFFFFF; }}
    .ji-file-sz {{ font-size:34px; font-weight:800; color:#F87171; }}
    .ji-err-banner {{ background:#7F1D1D; border:3px solid #EF4444; color:#FEE2E2; font-size:32px; font-weight:900; padding:22px 26px; border-radius:20px; text-align:center; }}
    .ji-app-shell {{ border-radius:24px; border:3.5px solid #38BDF8; padding:10px; background:#101627; box-shadow:0 28px 64px rgba(56,189,248,0.25); z-index:5; }}
    .ji-crop-card {{ border-color:#38BDF8; }}
    .ji-stamp-row, .ji-trick-row {{ display:flex; flex-wrap:wrap; gap:18px; justify-content:center; z-index:5; }}
    .ji-stamp-chip {{ background:#22C55E; color:#06130E; font-size:30px; font-weight:900; padding:12px 28px; border-radius:14px; border:3px solid #0B0D12; box-shadow:0 12px 24px rgba(0,0,0,0.35); }}
    .ji-compress-bar {{ background:#111827; border:3px solid #38BDF8; border-radius:22px; padding:18px 26px; display:flex; flex-direction:column; gap:12px; z-index:10; }}
    .ji-cb-top {{ display:flex; justify-content:space-between; font-size:30px; font-weight:900; color:#F87171; }}
    .ji-cb-ok {{ color:#22C55E; font-variant-numeric:tabular-nums; }}
    .ji-cb-track {{ width:100%; height:22px; background:#1F2937; border-radius:999px; overflow:hidden; }}
    .ji-cb-fill {{ width:100%; height:100%; background:linear-gradient(90deg, #38BDF8, #22C55E); transform-origin:left center; }}
    .ji-listo-stamp {{ display:flex; align-items:center; gap:14px; background:#22C55E; color:#06130E; border:4px solid #0B0D12; border-radius:20px; padding:14px 32px; font-size:40px; font-weight:900; box-shadow:0 18px 40px rgba(0,0,0,0.45); transform:rotate(-2.5deg); z-index:25; }}
    .ji-trick-pill {{ background:#182138; border:2.5px solid #38BDF8; color:#E0F2FE; font-size:32px; font-weight:800; padding:14px 30px; border-radius:999px; }}
    .ji-ojo-head {{ display:flex; align-items:center; gap:20px; font-size:80px; font-weight:900; color:#FACC15; z-index:5; }}
    .ji-ojo-card {{ background:#151B2E; border:4px solid #FACC15; border-radius:30px; padding:42px; display:flex; flex-direction:column; gap:28px; box-shadow:0 24px 56px rgba(250,204,21,0.18); z-index:5; }}
    .ji-ojo-item {{ display:flex; align-items:center; gap:22px; font-size:40px; font-weight:800; color:#F8FAFC; }}
    .ji-ojo-dot {{ width:24px; height:24px; border-radius:50%; flex-shrink:0; }}
    .ji-cta-q {{ font-size:66px; font-weight:900; text-align:center; color:#FFFFFF; line-height:1.05; max-width:92%; z-index:5; }}
    .ji-cta-pill {{ display:flex; align-items:center; gap:18px; background:#38BDF8; color:#090D16; font-size:34px; font-weight:900; padding:24px 44px; border-radius:999px; box-shadow:0 18px 40px rgba(56,189,248,0.34); z-index:5; }}
    .ji-cta-sub {{ font-size:36px; font-weight:700; color:#BAE6FD; z-index:5; }}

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
