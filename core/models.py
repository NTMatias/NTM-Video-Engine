from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class VideoFormat(str, Enum):
    VERTICAL = "vertical"      # 1080x1920 (TikTok, Shorts, Reels)
    HORIZONTAL = "horizontal"  # 1920x1080 (YouTube)
    SQUARE = "square"          # 1080x1080 (Feeds)

    @property
    def width(self) -> int:
        return {
            VideoFormat.VERTICAL: 1080,
            VideoFormat.HORIZONTAL: 1920,
            VideoFormat.SQUARE: 1080,
        }[self]

    @property
    def height(self) -> int:
        return {
            VideoFormat.VERTICAL: 1920,
            VideoFormat.HORIZONTAL: 1080,
            VideoFormat.SQUARE: 1080,
        }[self]

    @property
    def margin_v(self) -> int:
        return {
            VideoFormat.VERTICAL: 280,
            VideoFormat.HORIZONTAL: 90,
            VideoFormat.SQUARE: 130,
        }[self]


VisualType = Literal[
    "hook_kinetic",
    "terminal_demo",
    "feature_grid",
    "comparison_split",
    "metric_highlight",
    "app_showcase",
    "app_demo_video",
    "step_cascade",
    "waveform_callout",
    "frame_crop_demo",
    "cta_card",
]

TransitionType = Literal[
    "fade",
    "slideleft",
    "slideright",
    "slideup",
    "wipeleft",
    "wiperight",
    "circlecrop",
    "dissolve",
    "smoothup",
]
SfxType = Literal["none", "whoosh", "pop", "riser", "chime"]


class TrendItem(BaseModel):
    id: str
    title: str
    source: str
    url: str
    summary: str = ""
    category: str = "tech"
    fetched_at: str = Field(default_factory=utc_now_iso)
    tags: list[str] = Field(default_factory=list)


class IdeaScoreBreakdown(BaseModel):
    interest: float = Field(ge=0.0, le=10.0)
    originality: float = Field(ge=0.0, le=10.0)
    utility: float = Field(ge=0.0, le=10.0)
    demo_ease: float = Field(ge=0.0, le=10.0)
    retention: float = Field(ge=0.0, le=10.0)
    audience_fit: float = Field(ge=0.0, le=10.0)
    resource_availability: float = Field(ge=0.0, le=10.0)
    verifiability: float = Field(ge=0.0, le=10.0)
    repetition_penalty: float = Field(default=0.0, ge=0.0, le=10.0)

    @property
    def total(self) -> float:
        base = (
            self.interest * 1.3
            + self.originality * 1.1
            + self.utility * 1.3
            + self.demo_ease * 0.9
            + self.retention * 1.3
            + self.audience_fit * 1.1
            + self.resource_availability * 0.8
            + self.verifiability * 1.2
        ) / 9.0
        return round(max(0.0, base - self.repetition_penalty), 2)


class IdeaCandidate(BaseModel):
    id: str
    slug: str
    app_key: str  # "safetune" | "streamlite" | "clipcut" | "ecosystem"
    angle: str
    title: str
    hook: str
    core_promise: str
    target_audience: str
    format: VideoFormat = VideoFormat.VERTICAL
    trend_refs: list[str] = Field(default_factory=list)
    score: IdeaScoreBreakdown
    total_score: float = 0.0
    reasoning: str = ""


class ResearchFact(BaseModel):
    statement: str
    source: str
    source_type: Literal["local_repo", "doc", "rss", "github", "reddit"] = "local_repo"
    verified: bool = True


class ResearchBrief(BaseModel):
    idea_id: str
    app_key: str
    summary: str
    facts: list[ResearchFact] = Field(default_factory=list)
    limits_and_disclaimers: list[str] = Field(default_factory=list)
    forbidden_claims: list[str] = Field(default_factory=list)
    primary_sources: list[str] = Field(default_factory=list)
    created_at: str = Field(default_factory=utc_now_iso)


class SceneSpec(BaseModel):
    index: int
    scene_id: str
    narration: str
    estimated_duration_s: float = Field(gt=0.5, le=25.0)
    on_screen_title: str
    on_screen_bullets: list[str] = Field(default_factory=list)
    terminal_lines: list[str] = Field(default_factory=list)
    metric_value: str = ""
    metric_label: str = ""
    visual_type: VisualType
    animation: str = "ease_out_up"
    transition: TransitionType = "fade"
    sfx: SfxType = "none"
    music_energy: float = Field(default=0.4, ge=0.0, le=1.0)
    accent_color: str = "#10B981"
    secondary_color: str = "#22C55E"
    app_key: str = "safetune"
    source_refs: list[str] = Field(default_factory=list)
    voice_pitch: str = "+4Hz"
    voice_rate: str = "+6%"
    callout_tag: str = ""


class Storyboard(BaseModel):
    idea_id: str
    title: str
    description: str
    hashtags: list[str] = Field(default_factory=list)
    app_key: str
    format: VideoFormat
    provider_used: str = "local"
    music_mood: str = "minimal_tech"
    visual_theme: str = "cyber_emerald"
    voice_persona: str = "es-MX-JorgeNeural"
    narrative_archetype: str = "mystery_discovery"
    scenes: list[SceneSpec] = Field(min_length=3)
    cta_url: str = ""
    created_at: str = Field(default_factory=utc_now_iso)

    @property
    def total_estimated_duration_s(self) -> float:
        return round(sum(s.estimated_duration_s for s in self.scenes), 2)


class VoiceClip(BaseModel):
    scene_index: int
    scene_id: str
    wav_path: str
    duration_s: float
    start_s: float = 0.0
    end_s: float = 0.0
    engine_used: str = "edge_tts"
    cached: bool = False
    word_timings: list[dict[str, float | str]] = Field(default_factory=list)


class VisualAsset(BaseModel):
    scene_index: int
    scene_id: str
    video_path: str
    width: int
    height: int
    fps: int
    duration_s: float
    visual_type: VisualType
    used_authentic_screenshot: bool = False
    cached: bool = False


class AudioMixPlan(BaseModel):
    narration_wav: str
    music_wav: str
    mixed_wav: str
    total_duration_s: float
    sfx_events: list[dict[str, Any]] = Field(default_factory=list)


class SubtitleTrack(BaseModel):
    ass_path: str
    srt_path: str
    chunk_count: int
    total_duration_s: float


class QCCheckResult(BaseModel):
    name: str
    passed: bool
    detail: str
    severity: Literal["error", "warning"] = "error"
    repair_action: str | None = None


class QCReport(BaseModel):
    video_path: str
    passed: bool
    checks: list[QCCheckResult] = Field(default_factory=list)
    repair_actions: list[str] = Field(default_factory=list)
    duration_s: float = 0.0
    width: int = 0
    height: int = 0
    file_size_bytes: int = 0
    checked_at: str = Field(default_factory=utc_now_iso)


class ProjectManifest(BaseModel):
    project_id: str
    project_dir: str
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)
    format: VideoFormat = VideoFormat.VERTICAL
    requested_app: str = "auto"
    status: Literal["running", "completed", "failed"] = "running"
    completed_stages: list[str] = Field(default_factory=list)
    selected_idea: IdeaCandidate | None = None
    research_brief: ResearchBrief | None = None
    storyboard: Storyboard | None = None
    voice_clips: list[VoiceClip] = Field(default_factory=list)
    visual_assets: list[VisualAsset] = Field(default_factory=list)
    audio_mix: AudioMixPlan | None = None
    subtitles: SubtitleTrack | None = None
    output_mp4: str | None = None
    metadata_path: str | None = None
    encoder_used: str | None = None
    qc_report: QCReport | None = None
    qc_retries: int = 0
    timings_s: dict[str, float] = Field(default_factory=dict)
    errors: list[str] = Field(default_factory=list)
