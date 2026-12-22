from pathlib import Path

from core.config import load_config
from core.logger import redact_secrets
from core.models import IdeaScoreBreakdown, VideoFormat
from core.truth_base import find_forbidden_claims, load_truth_base


def test_video_formats_dimensions():
    assert (VideoFormat.VERTICAL.width, VideoFormat.VERTICAL.height) == (1080, 1920)
    assert (VideoFormat.HORIZONTAL.width, VideoFormat.HORIZONTAL.height) == (1920, 1080)
    assert (VideoFormat.SQUARE.width, VideoFormat.SQUARE.height) == (1080, 1080)


def test_truth_base_loads_real_apps():
    cfg = load_config()
    truth = load_truth_base(cfg)
    assert set(truth.keys()) == {"safetune", "streamlite", "clipcut"}
    assert truth["safetune"].metrics["tweaks"] == 38
    assert truth["safetune"].metrics["winget_apps"] == 12
    assert truth["streamlite"].version.startswith("0.")
    assert truth["clipcut"].version.startswith("0.")


def test_forbidden_claims_detection():
    assert find_forbidden_claims("SafeTune te da +200% FPS mágicos") != []
    assert find_forbidden_claims("SafeTune aplica 38 tweaks reversibles en HKCU.") == []


def test_secret_redaction():
    sample = "Error con key AIzaSyD1234567890abcdefghijklm y GEMINI_API_KEY=secret123456"
    redacted = redact_secrets(sample)
    assert "AIzaSyD" not in redacted
    assert "secret123456" not in redacted


def test_score_breakdown_penalty():
    base = IdeaScoreBreakdown(
        interest=9, originality=8, utility=9, demo_ease=8,
        retention=9, audience_fit=9, resource_availability=8, verifiability=10,
    )
    penalized = base.model_copy(update={"repetition_penalty": 3.0})
    assert penalized.total < base.total
    assert penalized.total >= 0.0
