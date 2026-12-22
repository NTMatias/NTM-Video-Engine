from pathlib import Path

from core.config import load_config
from core.models import VideoFormat
from core.truth_base import find_forbidden_claims, load_truth_base
from engines.audio.mixer import AudioMixer
from engines.ideas.generator import generate_and_select_idea
from engines.rendering.renderer import VALID_XFADE_TRANSITIONS, resolve_xfade_transition
from engines.research.verifier import build_research_brief
from engines.scripts.generator import generate_storyboard
from engines.visuals.themes import list_theme_names


def test_six_distinct_visual_themes():
    names = list_theme_names()
    assert set(names) == {
        "cyber_emerald",
        "studio_crimson",
        "electric_cobalt",
        "sunset_amber",
        "arctic_minimal",
        "neon_violet",
    }


def test_xfade_transition_resolution():
    assert resolve_xfade_transition("smoothup") == "slideup"
    assert resolve_xfade_transition("circlecrop") == "circlecrop"
    assert resolve_xfade_transition("nonexistent_transition") == "fade"
    assert len(VALID_XFADE_TRANSITIONS) >= 8


def test_all_three_music_moods_exist():
    cfg = load_config()
    mixer = AudioMixer(cfg)
    paths = mixer.ensure_all_music_moods()
    assert set(paths.keys()) >= {"minimal_tech", "upbeat_synth", "clean_lofi"}
    for p in paths.values():
        assert Path(p).is_file() and Path(p).stat().st_size > 100_000


def test_subtle_storytelling_and_no_app_in_hook():
    cfg = load_config()
    truth = load_truth_base(cfg)
    for app_key, app_name in [("safetune", "safetune"), ("streamlite", "streamlite"), ("clipcut", "clipcut")]:
        idea, _ = generate_and_select_idea(cfg, truth, [], app_filter=app_key, record_history=False)
        brief = build_research_brief(idea, truth, [])
        sb = generate_storyboard(cfg, idea, brief, truth, video_format=VideoFormat.VERTICAL)
        assert app_name not in sb.scenes[0].narration.lower(), f"Hook should not spoil app name for {app_key}"
        for s in sb.scenes:
            assert find_forbidden_claims(s.narration) == []
