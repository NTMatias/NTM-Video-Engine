from __future__ import annotations

from pathlib import Path

from core.config import load_config
from core.models import SceneSpec, Storyboard, VideoFormat, VoiceClip
from core.truth_base import load_truth_base
from engines.visuals.html_renderer import is_hyperframes_available, run_motionmaxxing_lint
from engines.visuals.hyperframes_composer import build_hyperframes_project
from engines.visuals.themes import get_theme, list_theme_names


def _sample_storyboard(theme: str = "paper_studio") -> tuple[Storyboard, list[VoiceClip]]:
    scenes = [
        SceneSpec(
            index=0,
            scene_id="s0_hook",
            narration="Tu PC tarda demasiado en responder cuando abres tres programas.",
            estimated_duration_s=3.6,
            on_screen_title="3 cambios reales",
            on_screen_bullets=["Sin programas pesados"],
            visual_type="hook_kinetic",
            callout_tag="Windows más ágil",
            app_key="safetune",
        ),
        SceneSpec(
            index=1,
            scene_id="s1_cmp",
            narration="En vez de instalar limpiadores dudosos, usa ajustes reversibles.",
            estimated_duration_s=3.8,
            on_screen_title="Menos riesgo",
            on_screen_bullets=["Cambios opacos", "Snapshot JSON"],
            visual_type="comparison_split",
            app_key="safetune",
        ),
        SceneSpec(
            index=2,
            scene_id="s2_show",
            narration="Esta interfaz ligera en Rust te muestra cada ajuste antes de aplicarlo.",
            estimated_duration_s=4.0,
            on_screen_title="Control total",
            on_screen_bullets=["Modo Dry-Run"],
            visual_type="app_showcase",
            app_key="safetune",
        ),
        SceneSpec(
            index=3,
            scene_id="s3_cta",
            narration="Revisa SafeTune gratis en GitHub y pruébalo tú mismo.",
            estimated_duration_s=3.2,
            on_screen_title="Ver en GitHub",
            on_screen_bullets=["SafeTune · Gratis y MIT"],
            visual_type="cta_card",
            app_key="safetune",
        ),
    ]
    sb = Storyboard(
        idea_id="test_v3",
        title="Tres cambios reversibles en Windows",
        description="Prueba de composición HyperFrames v3",
        hashtags=["#Windows", "#Rust"],
        app_key="safetune",
        format=VideoFormat.VERTICAL,
        visual_theme=theme,
        scenes=scenes,
    )
    clips: list[VoiceClip] = []
    cur = 0.2
    for sc in scenes:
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
    return sb, clips


def test_three_skills_vendored_with_licenses():
    cfg = load_config()
    skills = cfg.root / "skills"
    assert (skills / "hyperframes" / "SKILL.md").is_file()
    assert (skills / "hyperframes" / "LICENSE").is_file()
    assert (skills / "motionmaxxing" / "SKILL.md").is_file()
    assert (skills / "motionmaxxing" / "LICENSE").is_file()
    assert (skills / "motionmaxxing" / "runtime" / "motion.js").is_file()
    assert (skills / "motionmaxxing" / "runtime" / "vendor" / "gsap.min.js").is_file()
    assert (skills / "motionmaxxing" / "scripts" / "render.mjs").is_file()
    assert (skills / "motionmaxxing" / "scripts" / "lint.mjs").is_file()
    assert (skills / "motionmaxxing" / "scripts" / "look.py").is_file()
    assert (skills / "animation-principles" / "LICENSE").is_file()
    assert (skills / "animation-principles" / "skills" / "09-by-tool-framework" / "gsap-greensock" / "SKILL.md").is_file()
    principles_dir = skills / "animation-principles" / "skills" / "11-by-principle-focus"
    assert len(list(principles_dir.iterdir())) == 12


def test_paper_studio_theme_and_hyperframes_ready():
    cfg = load_config()
    assert "paper_studio" in list_theme_names()
    th = get_theme("paper_studio")
    assert th.is_light is True
    assert th.accent == "#FF6B1A"
    ok, reason = is_hyperframes_available(cfg)
    assert ok, f"HyperFrames should be available on this PC: {reason}"


def test_build_hyperframes_project_contract_and_lint(tmp_path: Path):
    cfg = load_config()
    truth = load_truth_base(cfg)
    sb, clips = _sample_storyboard(theme="paper_studio")
    total_dur = clips[-1].end_s + 0.55

    proj = build_hyperframes_project(
        storyboard=sb,
        voice_clips=clips,
        cfg=cfg,
        truth_base=truth,
        project_dir=tmp_path,
        total_duration_s=total_dur,
        narration_wav=None,
    )
    assert proj.index_html.is_file()
    html_txt = proj.index_html.read_text(encoding="utf-8")
    assert 'data-composition-id="main"' in html_txt
    assert 'class="clip scene"' in html_txt
    assert "./runtime/vendor/gsap.min.js" in html_txt
    assert "./runtime/motion.js" in html_txt
    assert "./runtime/disney_choreography.js" in html_txt
    assert "window.__seek" in html_txt
    assert (proj.project_dir / "runtime" / "disney_choreography.js").is_file()

    lint_json = tmp_path / "lint_report.json"
    rep = run_motionmaxxing_lint(
        proj.index_html,
        proj.width,
        proj.height,
        proj.duration_s,
        out_json=lint_json,
        cfg=cfg,
    )
    assert lint_json.is_file()
    assert rep.get("gate") == "PASS", f"Expected Gate G5 PASS, got: {rep}"
