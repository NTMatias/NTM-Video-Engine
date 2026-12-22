from pathlib import Path

from core.config import load_config
from core.models import SceneSpec, Storyboard, VideoFormat
from engines.audio.mixer import AudioMixer
from engines.rendering.renderer import escape_ass_path, probe_best_h264_encoder
from engines.subtitles.generator import generate_subtitles, validate_ass_bounds
from engines.voice.tts import VoiceEngine


def test_escape_ass_path_windows():
    escaped = escape_ass_path(Path(r"C:\Users\Test Dir\subtitles.ass"))
    assert escaped == r"C\:/Users/Test Dir/subtitles.ass"


def test_encoder_probe_returns_supported_codec():
    enc = probe_best_h264_encoder(prefer_hardware=True)
    assert enc in {"h264_qsv", "h264_amf", "h264_nvenc", "libx264"}


def test_voice_audio_subtitles_roundtrip(tmp_path: Path):
    cfg = load_config()
    sb = Storyboard(
        idea_id="test_roundtrip",
        title="Prueba de integración",
        description="Test interno",
        hashtags=["#rust"],
        app_key="safetune",
        format=VideoFormat.VERTICAL,
        scenes=[
            SceneSpec(
                index=0, scene_id="s0",
                narration="Prueba rápida de voz local en español latino.",
                estimated_duration_s=3.0, on_screen_title="Prueba Local",
                visual_type="hook_kinetic", sfx="whoosh",
            ),
            SceneSpec(
                index=1, scene_id="s1",
                narration="Subtítulos sincronizados con mezcla profesional de audio.",
                estimated_duration_s=3.5, on_screen_title="Audio Limpio",
                visual_type="metric_highlight", metric_value="38", metric_label="tweaks", sfx="pop",
            ),
            SceneSpec(
                index=2, scene_id="s2",
                narration="Todo funciona sin servicios de pago.",
                estimated_duration_s=2.8, on_screen_title="Open Source",
                visual_type="cta_card", sfx="chime",
            ),
        ],
    )
    ve = VoiceEngine(cfg)
    clips, narration_wav, total_dur = ve.synthesize_storyboard(sb, tmp_path)
    assert len(clips) == 3
    assert narration_wav.is_file()
    assert total_dur > 4.0

    mixer = AudioMixer(cfg)
    plan = mixer.mix_master_audio(sb, clips, narration_wav, total_dur, tmp_path)
    assert Path(plan.mixed_wav).is_file()

    subs = generate_subtitles(sb, clips, tmp_path, total_duration_s=total_dur)
    ok, issues = validate_ass_bounds(Path(subs.ass_path), 1080, 1920)
    assert ok, f"ASS issues: {issues}"
    assert Path(subs.srt_path).is_file()
