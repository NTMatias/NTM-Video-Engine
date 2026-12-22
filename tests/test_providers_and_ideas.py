from core.config import load_config
from core.models import VideoFormat
from core.truth_base import find_forbidden_claims, load_truth_base
from engines.ideas.generator import generate_and_select_idea
from engines.research.verifier import build_research_brief
from engines.scripts.generator import generate_storyboard
from providers.manager import ProviderManager


def test_provider_manager_always_has_local_fallback():
    cfg = load_config()
    pm = ProviderManager(cfg)
    status = pm.status()
    assert status["local"] is True


def test_ideas_and_storyboards_for_all_apps():
    cfg = load_config()
    truth = load_truth_base(cfg)
    for app_filter in ("safetune", "streamlite", "clipcut", "ecosystem"):
        selected, candidates = generate_and_select_idea(
            cfg, truth, [], app_filter=app_filter,
            video_format=VideoFormat.VERTICAL, record_history=False,
        )
        assert len(candidates) >= 6
        brief = build_research_brief(selected, truth, [])
        assert len(brief.facts) >= 3
        sb = generate_storyboard(cfg, selected, brief, truth, video_format=VideoFormat.VERTICAL)
        assert 6 <= len(sb.scenes) <= 7
        for i in range(1, len(sb.scenes)):
            assert sb.scenes[i].visual_type != sb.scenes[i - 1].visual_type
        for s in sb.scenes:
            assert find_forbidden_claims(s.narration) == []
