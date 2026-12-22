from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Sequence

from core.models import TransitionType, VisualAsset

logger = logging.getLogger("ntm_engine.rendering")

VALID_XFADE_TRANSITIONS = {
    "fade",
    "slideleft",
    "slideright",
    "slideup",
    "wipeleft",
    "wiperight",
    "circlecrop",
    "dissolve",
}

TRANSITION_ALIASES = {
    "smoothup": "slideup",
}


def resolve_xfade_transition(raw_transition: str | None) -> str:
    """Normalize transition name to a verified FFmpeg xfade transition."""
    t = (raw_transition or "fade").strip().lower()
    t = TRANSITION_ALIASES.get(t, t)
    return t if t in VALID_XFADE_TRANSITIONS else "fade"


def probe_media_duration(path: str | Path) -> float:
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe failed on {path}: {res.stderr.strip()}")
    raw = res.stdout.strip()
    try:
        return max(0.0, float(raw))
    except ValueError as exc:
        raise RuntimeError(f"Invalid duration from ffprobe on {path}: {raw!r}") from exc


def probe_encoder(encoder: str) -> bool:
    """Real 1-frame FFmpeg probe to verify GPU encoder works on this machine."""
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi",
        "-i", "color=black:s=256x256:d=0.1",
        "-frames:v", "1",
        "-c:v", encoder,
    ]
    if encoder == "h264_qsv":
        cmd += ["-pix_fmt", "nv12"]
    else:
        cmd += ["-pix_fmt", "yuv420p"]
    cmd += ["-f", "null", "-"]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        return res.returncode == 0
    except Exception as exc:
        logger.debug("Encoder probe %s error: %s", encoder, exc)
        return False


def probe_best_h264_encoder(prefer_hardware: bool = True) -> str:
    """Probe h264_qsv, h264_amf, h264_nvenc; fallback to libx264."""
    if prefer_hardware:
        for enc in ("h264_qsv", "h264_amf", "h264_nvenc"):
            if probe_encoder(enc):
                logger.info("Hardware encoder probe OK: %s", enc)
                return enc
            logger.debug("Hardware encoder unavailable: %s", enc)
    return "libx264"


def escape_ass_path(ass_path: str | Path) -> str:
    """Escape a Windows path for FFmpeg libass filter (e.g. C:/dir/sub.ass -> C\\:/dir/sub.ass)."""
    p = str(Path(ass_path).resolve()).replace("\\", "/")
    p = p.replace(":", r"\:")
    p = p.replace("'", r"\'")
    return p


def _encoder_args(encoder: str, x264_preset: str = "fast", x264_crf: int = 20) -> list[str]:
    if encoder == "h264_qsv":
        return [
            "-c:v", "h264_qsv",
            "-preset", "medium",
            "-global_quality", str(max(18, min(28, x264_crf + 2))),
            "-pix_fmt", "nv12",
        ]
    if encoder == "h264_amf":
        return [
            "-c:v", "h264_amf",
            "-quality", "balanced",
            "-pix_fmt", "yuv420p",
        ]
    if encoder == "h264_nvenc":
        return [
            "-c:v", "h264_nvenc",
            "-preset", "p4",
            "-cq", str(x264_crf + 2),
            "-pix_fmt", "yuv420p",
        ]
    return [
        "-c:v", "libx264",
        "-preset", x264_preset,
        "-crf", str(x264_crf),
        "-profile:v", "high",
        "-pix_fmt", "yuv420p",
    ]


def _build_filter_complex(
    clip_durs: list[float],
    transitions: list[str],
    transition_duration_s: float,
    fps: int,
    ass_path: str | Path | None,
    target_duration_s: float,
    output_pix_fmt: str,
) -> tuple[str, str]:
    n = len(clip_durs)
    parts: list[str] = []

    # Normalize all inputs to identical fps, timebase and pixel format before xfade
    for i in range(n):
        parts.append(
            f"[{i}:v]fps={fps},setpts=PTS-STARTPTS,settb=AVTB,format=yuv420p[v{i}]"
        )

    if n == 1:
        cur_label = "v0"
        composed_dur = clip_durs[0]
    else:
        cur_label = "v0"
        composed_dur = clip_durs[0]
        for i in range(1, n):
            raw_t = transitions[i - 1] if (i - 1) < len(transitions) else "fade"
            trans = resolve_xfade_transition(raw_t)
            t_dur = min(
                max(0.05, transition_duration_s),
                max(0.05, composed_dur * 0.38),
                max(0.05, clip_durs[i] * 0.38),
            )
            offset = max(0.0, composed_dur - t_dur)
            out_label = f"xf{i}"
            parts.append(
                f"[{cur_label}][v{i}]xfade=transition={trans}:duration={t_dur:.3f}:offset={offset:.3f}[{out_label}]"
            )
            cur_label = out_label
            composed_dur = offset + clip_durs[i]

    # Clone last frame slightly if audio is longer than video composition (avoids black gaps)
    pad_needed = target_duration_s - composed_dur
    if pad_needed > 0.02:
        parts.append(f"[{cur_label}]tpad=stop_mode=clone:stop_duration={pad_needed + 0.1:.3f}[vpad]")
        cur_label = "vpad"

    # Burn ASS subtitles if provided
    if ass_path is not None and Path(ass_path).is_file():
        escaped = escape_ass_path(ass_path)
        parts.append(f"[{cur_label}]ass='{escaped}'[vsub]")
        cur_label = "vsub"

    # Ensure output pixel format for encoder (nv12 for QSV, yuv420p for libx264)
    parts.append(f"[{cur_label}]format={output_pix_fmt}[vout]")
    return ";".join(parts), "vout"


def _run_render_attempt(
    visual_paths: list[str],
    clip_durs: list[float],
    audio_mix_path: str,
    output_mp4_path: Path,
    transitions: list[str],
    transition_duration_s: float,
    fps: int,
    ass_path: str | Path | None,
    target_duration_s: float,
    encoder: str,
    audio_bitrate: str,
    x264_preset: str,
    x264_crf: int,
) -> None:
    output_pix_fmt = "nv12" if encoder == "h264_qsv" else "yuv420p"
    filter_complex, out_label = _build_filter_complex(
        clip_durs=clip_durs,
        transitions=transitions,
        transition_duration_s=transition_duration_s,
        fps=fps,
        ass_path=ass_path,
        target_duration_s=target_duration_s,
        output_pix_fmt=output_pix_fmt,
    )

    tmp_out = output_mp4_path.with_suffix(".render_tmp.mp4")
    cmd: list[str] = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    for vp in visual_paths:
        cmd += ["-i", str(vp)]
    audio_idx = len(visual_paths)
    cmd += ["-i", str(audio_mix_path)]

    cmd += [
        "-filter_complex", filter_complex,
        "-map", f"[{out_label}]",
        "-map", f"{audio_idx}:a:0",
    ]
    cmd += _encoder_args(encoder, x264_preset=x264_preset, x264_crf=x264_crf)
    cmd += [
        "-c:a", "aac",
        "-b:a", audio_bitrate,
        "-ar", "48000",
        "-ac", "2",
        "-t", f"{target_duration_s:.3f}",
        "-movflags", "+faststart",
        str(tmp_out),
    ]

    logger.info(
        "Rendering final MP4 (%s, %d clips, %.2fs) -> %s",
        encoder, len(visual_paths), target_duration_s, output_mp4_path.name,
    )
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        if tmp_out.exists():
            tmp_out.unlink(missing_ok=True)
        raise RuntimeError(f"FFmpeg render failed with {encoder} (code {res.returncode}): {res.stderr.strip()}")
    tmp_out.replace(output_mp4_path)


def render_final_video(
    visual_assets: Sequence[VisualAsset],
    audio_mix_path: str | Path,
    output_mp4_path: str | Path,
    ass_path: str | Path | None = None,
    transitions: Sequence[TransitionType | str] | None = None,
    transition_duration_s: float = 0.35,
    fps: int = 30,
    prefer_hardware: bool = True,
    force_x264: bool = False,
    audio_bitrate: str = "192k",
    x264_preset: str = "fast",
    x264_crf: int = 20,
    target_duration_s: float | None = None,
) -> tuple[str, str]:
    """Compose scene clips with xfade, burn ASS subtitles, mix master audio, and export final MP4.

    Returns (output_mp4_path, encoder_used).
    """
    if not visual_assets:
        raise ValueError("render_final_video requires at least one VisualAsset")

    visual_paths = [str(va.video_path) for va in visual_assets]
    clip_durs = [probe_media_duration(vp) for vp in visual_paths]

    audio_str = str(Path(audio_mix_path).resolve())
    audio_dur = probe_media_duration(audio_str)
    final_dur = float(target_duration_s) if (target_duration_s and target_duration_s > 0) else audio_dur
    if final_dur <= 0.1:
        raise RuntimeError(f"Invalid target duration: {final_dur:.3f}s")

    out_path = Path(output_mp4_path).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    trans_list = list(transitions) if transitions is not None else ["fade"] * max(0, len(visual_paths) - 1)

    encoder = "libx264" if force_x264 else probe_best_h264_encoder(prefer_hardware=prefer_hardware)

    try:
        _run_render_attempt(
            visual_paths=visual_paths,
            clip_durs=clip_durs,
            audio_mix_path=audio_str,
            output_mp4_path=out_path,
            transitions=trans_list,
            transition_duration_s=transition_duration_s,
            fps=fps,
            ass_path=ass_path,
            target_duration_s=final_dur,
            encoder=encoder,
            audio_bitrate=audio_bitrate,
            x264_preset=x264_preset,
            x264_crf=x264_crf,
        )
        return str(out_path), encoder
    except Exception as exc:
        if encoder != "libx264":
            logger.warning("Hardware encoder %s failed (%s); falling back to libx264", encoder, exc)
            _run_render_attempt(
                visual_paths=visual_paths,
                clip_durs=clip_durs,
                audio_mix_path=audio_str,
                output_mp4_path=out_path,
                transitions=trans_list,
                transition_duration_s=transition_duration_s,
                fps=fps,
                ass_path=ass_path,
                target_duration_s=final_dur,
                encoder="libx264",
                audio_bitrate=audio_bitrate,
                x264_preset=x264_preset,
                x264_crf=x264_crf,
            )
            return str(out_path), "libx264"
        raise
