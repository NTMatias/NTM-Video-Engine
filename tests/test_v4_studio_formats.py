from __future__ import annotations

from pathlib import Path

import pytest

from core.config import load_config
from core.models import VideoFormat, VoiceClip
from core.truth_base import find_forbidden_claims, load_truth_base
from engines.scripts.showcase_scripts import (
    FORBIDDEN_JARGON_TERMS,
    STUDIO_FORMAT_STYLES,
    build_showcase_plan,
    showcase_plan_to_storyboard,
)
from engines.visuals.html_renderer import run_motionmaxxing_lint
from engines.visuals.studio_formats import build_studio_format_project

_STYLE_APP_PAIRS = [
    ("pulso_editorial", "safetune"),
    ("dolor_a_prueba", "streamlite"),
    ("joya_interactiva", "clipcut"),
]


def _fake_voice_clips(sb) -> tuple[list[VoiceClip], float]:
    clips: list[VoiceClip] = []
    cur = 0.2
    for sc in sb.scenes:
        dur = sc.estimated_duration_s
        words = sc.narration.split()
        step = max(0.15, (dur - 0.2) / max(1, len(words)))
        wts = [
            {"word": w, "start_s": round(cur + i * step, 3), "end_s": round(cur + (i + 1) * step, 3)}
            for i, w in enumerate(words)
        ]
        clips.append(
            VoiceClip(
                scene_index=sc.index,
                scene_id=sc.scene_id,
                wav_path="",
                duration_s=dur,
                start_s=round(cur, 3),
                end_s=round(cur + dur, 3),
                engine_used="test",
                word_timings=wts,
            )
        )
        cur += dur + 0.16
    return clips, cur + 0.55


@pytest.mark.parametrize("style,app_key", _STYLE_APP_PAIRS)
def test_showcase_scripts_have_no_jargon_no_hype_and_real_media(style, app_key):
    cfg = load_config()
    truth = load_truth_base(cfg)
    plan = build_showcase_plan(app_key, style, cfg, truth)

    assert len(plan.beats) == 6
    assert sum(1 for b in plan.beats if b.use_real_app) >= 3, f"{style} must show real app UI in >= 3 beats"
    full_text = "\n".join(b.narration + " " + b.headline + " " + " ".join(b.badges) for b in plan.beats).lower()
    for term in FORBIDDEN_JARGON_TERMS:
        assert term not in full_text, f"Forbidden technical jargon '{term}' found in {style}"
    assert find_forbidden_claims(full_text) == []


@pytest.mark.parametrize("style,app_key", _STYLE_APP_PAIRS)
def test_studio_format_html_passes_motionmaxxing_lint(tmp_path: Path, style, app_key):
    cfg = load_config()
    truth = load_truth_base(cfg)
    plan = build_showcase_plan(app_key, style, cfg, truth)
    sb = showcase_plan_to_storyboard(plan, VideoFormat.VERTICAL)
    clips, total_dur = _fake_voice_clips(sb)

    proj = build_studio_format_project(
        plan=plan,
        storyboard=sb,
        voice_clips=clips,
        cfg=cfg,
        truth_base=truth,
        project_dir=tmp_path / style,
        total_duration_s=total_dur,
        narration_wav=None,
    )
    assert proj.index_html.is_file()
    assert proj.used_authentic_media_count >= 3
    html_txt = proj.index_html.read_text(encoding="utf-8")
    assert 'data-composition-id="main"' in html_txt
    assert "cube-num" not in html_txt  # zero meaningless 1-2-3 cubes!

    rep = run_motionmaxxing_lint(
        proj.index_html,
        proj.width,
        proj.height,
        proj.duration_s,
        out_json=tmp_path / style / "lint_report.json",
        cfg=cfg,
    )
    assert rep.get("gate") == "PASS", f"{style} failed Gate G5: {rep}"


def test_all_three_studio_formats_registered():
    assert set(STUDIO_FORMAT_STYLES) == {
        "pulso_editorial",
        "dolor_a_prueba",
        "joya_interactiva",
        "motor_autonomo",
    }
