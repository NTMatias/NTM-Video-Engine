from __future__ import annotations

import json
import logging
import re
import subprocess
from pathlib import Path
from typing import Any

from core.models import QCCheckResult, QCReport, Storyboard, VideoFormat
from core.truth_base import find_forbidden_claims

logger = logging.getLogger("ntm_engine.qc")


def _parse_fps(rate_str: str) -> float:
    if not rate_str or rate_str == "0/0":
        return 0.0
    if "/" in rate_str:
        num, den = rate_str.split("/", 1)
        try:
            d = float(den)
            return float(num) / d if d > 0 else 0.0
        except ValueError:
            return 0.0
    try:
        return float(rate_str)
    except ValueError:
        return 0.0


def probe_media_info(video_path: str | Path) -> dict[str, Any]:
    cmd = [
        "ffprobe", "-v", "error",
        "-print_format", "json",
        "-show_format", "-show_streams",
        str(video_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe failed on {video_path}: {res.stderr.strip()}")
    return json.loads(res.stdout)


def _detect_black_segments(video_path: Path) -> list[tuple[float, float, float]]:
    cmd = [
        "ffmpeg", "-hide_banner", "-nostats",
        "-i", str(video_path),
        "-vf", "blackdetect=d=0.9:pix_th=0.10",
        "-an", "-f", "null", "-",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    hits: list[tuple[float, float, float]] = []
    for m in re.finditer(
        r"black_start:([\d.]+)\s+black_end:([\d.]+)\s+black_duration:([\d.]+)",
        res.stderr,
    ):
        hits.append((float(m.group(1)), float(m.group(2)), float(m.group(3))))
    return hits


def _analyze_audio(video_path: Path) -> tuple[float | None, float | None, list[float]]:
    cmd = [
        "ffmpeg", "-hide_banner", "-nostats",
        "-i", str(video_path),
        "-af", "silencedetect=noise=-45dB:d=2.8,volumedetect",
        "-vn", "-f", "null", "-",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    mean_m = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", res.stderr)
    max_m = re.search(r"max_volume:\s*([-\d.]+)\s*dB", res.stderr)
    mean_db = float(mean_m.group(1)) if mean_m else None
    max_db = float(max_m.group(1)) if max_m else None
    silences = [float(x) for x in re.findall(r"silence_duration:\s*([\d.]+)", res.stderr)]
    return mean_db, max_db, silences


def _strip_ass_tags(text: str) -> str:
    cleaned = re.sub(r"\{[^}]*\}", " ", text)
    cleaned = cleaned.replace(r"\N", " ").replace(r"\n", " ")
    return " ".join(cleaned.split())


def _extract_subtitle_text(path: Path) -> str:
    if not path.is_file():
        return ""
    raw = path.read_text(encoding="utf-8", errors="ignore")
    if path.suffix.lower() == ".ass":
        lines = []
        for ln in raw.splitlines():
            if ln.startswith("Dialogue:"):
                parts = ln.split(",", 9)
                if len(parts) == 10:
                    lines.append(_strip_ass_tags(parts[9]))
        return "\n".join(lines)
    # SRT fallback
    cleaned_lines = [
        ln for ln in raw.splitlines()
        if ln.strip() and not ln.strip().isdigit() and "-->" not in ln
    ]
    return "\n".join(cleaned_lines)


def _check_subtitle_bounds(
    ass_path: Path | None,
    width: int | None,
    height: int | None,
) -> QCCheckResult:
    if ass_path is None or not ass_path.is_file():
        return QCCheckResult(
            name="subtitle_bounds",
            passed=True,
            detail="Sin archivo ASS para verificar (omitido).",
            severity="warning",
        )
    try:
        from engines.subtitles import generator as sub_gen  # type: ignore
    except ImportError:
        return QCCheckResult(
            name="subtitle_bounds",
            passed=True,
            detail="engines.subtitles.generator no disponible aún (omitido).",
            severity="warning",
        )

    fn = getattr(sub_gen, "validate_ass_bounds", None)
    if not callable(fn):
        return QCCheckResult(
            name="subtitle_bounds",
            passed=True,
            detail="validate_ass_bounds no encontrado en engines.subtitles.generator (omitido).",
            severity="warning",
        )

    w = width or 1080
    h = height or 1920
    result = fn(ass_path, w, h)

    if isinstance(result, tuple) and len(result) >= 2:
        ok = bool(result[0])
        issues = result[1]
        if isinstance(issues, list):
            detail = "Límites de subtítulos válidos." if ok else "; ".join(map(str, issues[:4]))
        else:
            detail = str(issues)
    elif isinstance(result, bool):
        ok, detail = result, ("Límites de subtítulos válidos." if result else "Subtítulos exceden límites seguros.")
    elif isinstance(result, list):
        ok = len(result) == 0
        detail = "Límites de subtítulos válidos." if ok else f"Problemas de límites: {'; '.join(map(str, result[:3]))}"
    else:
        ok = bool(result)
        detail = str(result)

    return QCCheckResult(
        name="subtitle_bounds",
        passed=ok,
        detail=detail,
        severity="error",
        repair_action=None if ok else "re_wrap_subtitles",
    )


def _check_motionmaxxing_lint(lint_report_path: Path | None) -> QCCheckResult:
    if lint_report_path is None or not lint_report_path.is_file():
        return QCCheckResult(
            name="motionmaxxing_lint",
            passed=True,
            detail="Sin lint_report.json (omitido).",
            severity="warning",
        )
    try:
        data = json.loads(lint_report_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return QCCheckResult(
            name="motionmaxxing_lint",
            passed=False,
            detail=f"No se pudo leer lint_report.json: {exc}",
            severity="error",
        )
    gate = str(data.get("gate", "")).upper()
    fails = data.get("fails") or []
    warns = data.get("warns") or data.get("warnings") or []
    if gate == "PASS" and len(fails) == 0:
        return QCCheckResult(
            name="motionmaxxing_lint",
            passed=True,
            detail=f"Gate G5 PASS (0 FAIL, {len(warns)} WARN).",
            severity="error",
        )
    return QCCheckResult(
        name="motionmaxxing_lint",
        passed=False,
        detail=f"Gate G5 FAIL ({len(fails)} FAIL, {len(warns)} WARN): {str(fails[:3])[:220]}",
        severity="error",
    )


def _check_motionmaxxing_look(
    video_path: Path,
    project_dir: Path | None,
    events_json_path: Path | None,
    expected_audio_dur_s: float | None,
) -> QCCheckResult:
    if project_dir is None:
        return QCCheckResult(
            name="motionmaxxing_look",
            passed=True,
            detail="Sin project_dir para look.py (omitido).",
            severity="warning",
        )
    look_py = Path(__file__).resolve().parents[2] / "skills" / "motionmaxxing" / "scripts" / "look.py"
    if not look_py.is_file():
        return QCCheckResult(
            name="motionmaxxing_look",
            passed=True,
            detail="look.py no encontrado (omitido).",
            severity="warning",
        )
    look_out = project_dir / "look"
    look_out.mkdir(parents=True, exist_ok=True)
    cmd = [
        "python", str(look_py), str(video_path),
        "--out", str(look_out),
        "--frames", "16",
        "--hold-warn", "1.4",
        "--expect-audio",
    ]
    if expected_audio_dur_s is not None and expected_audio_dur_s > 0:
        cmd += ["--expect", f"{expected_audio_dur_s:.2f}", "--expect-tol", "1.0"]
    if events_json_path is not None and events_json_path.is_file():
        cmd += ["--events", str(events_json_path)]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except Exception as exc:
        return QCCheckResult(
            name="motionmaxxing_look",
            passed=False,
            detail=f"look.py falló al ejecutarse: {exc}",
            severity="error",
        )
    gates_file = look_out / "gates.json"
    if not gates_file.is_file():
        return QCCheckResult(
            name="motionmaxxing_look",
            passed=False,
            detail=f"look.py no generó gates.json (rc={res.returncode}): {(res.stderr or res.stdout)[-240:]}",
            severity="error",
        )
    gdata = json.loads(gates_file.read_text(encoding="utf-8"))
    gates = gdata.get("gates") or []
    failed = [f"{g.get('id')}: {g.get('detail')}" for g in gates if str(g.get("status", "")).upper() == "FAIL"]
    passed_cnt = sum(1 for g in gates if str(g.get("status", "")).upper() == "PASS")
    motion_val = gdata.get("motion_mean_luma_diff")
    ok = len(failed) == 0
    detail = (
        f"Gates {passed_cnt}/{len(gates)} PASS (motion={motion_val}/255, sheet={look_out / 'sheet.jpg'})."
        if ok
        else f"Gates FAIL: {' | '.join(failed[:3])}"
    )
    return QCCheckResult(
        name="motionmaxxing_look",
        passed=ok,
        detail=detail,
        severity="error",
    )


def validate_video(
    video_path: str | Path,
    expected_format: VideoFormat | None = None,
    expected_width: int | None = None,
    expected_height: int | None = None,
    expected_audio_dur_s: float | None = None,
    ass_path: str | Path | None = None,
    srt_path: str | Path | None = None,
    storyboard: Storyboard | None = None,
    min_duration_s: float = 10.0,
    lint_report_path: str | Path | None = None,
    events_json_path: str | Path | None = None,
    project_dir: str | Path | None = None,
) -> QCReport:
    """Run automated FFprobe/FFmpeg quality control checks and return a QCReport."""
    path = Path(video_path)
    checks: list[QCCheckResult] = []
    repair_actions: list[str] = []

    target_w = expected_width if expected_width is not None else (expected_format.width if expected_format else None)
    target_h = expected_height if expected_height is not None else (expected_format.height if expected_format else None)

    def _add(chk: QCCheckResult) -> None:
        checks.append(chk)
        if not chk.passed and chk.repair_action and chk.repair_action not in repair_actions:
            repair_actions.append(chk.repair_action)

    # 1. file_exists_and_nonempty (> 100 KB)
    size_bytes = path.stat().st_size if path.is_file() else 0
    exists_ok = path.is_file() and size_bytes > 100 * 1024
    _add(
        QCCheckResult(
            name="file_exists_and_nonempty",
            passed=exists_ok,
            detail=f"Existe={path.is_file()}, tamaño={size_bytes / 1024:.1f} KB (mínimo > 100 KB).",
            severity="error",
            repair_action=None if exists_ok else "re_render_visuals",
        )
    )

    if not path.is_file() or size_bytes == 0:
        return QCReport(
            video_path=str(path),
            passed=False,
            checks=checks,
            repair_actions=repair_actions,
            file_size_bytes=size_bytes,
        )

    info = probe_media_info(path)
    streams = info.get("streams", [])
    fmt_info = info.get("format", {})

    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    # 2. streams_and_codecs
    v_codec = v_stream.get("codec_name", "") if v_stream else ""
    a_codec = a_stream.get("codec_name", "") if a_stream else ""
    codecs_ok = v_codec == "h264" and a_codec == "aac"
    _add(
        QCCheckResult(
            name="streams_and_codecs",
            passed=codecs_ok,
            detail=f"video={v_codec or 'none'}, audio={a_codec or 'none'} (esperado h264 + aac).",
            severity="error",
            repair_action=None if codecs_ok else "fallback_x264",
        )
    )

    # 3. resolution_and_fps
    width = int(v_stream.get("width", 0)) if v_stream else 0
    height = int(v_stream.get("height", 0)) if v_stream else 0
    fps = _parse_fps(v_stream.get("r_frame_rate", "0/0")) if v_stream else 0.0
    if fps <= 0.0 and v_stream:
        fps = _parse_fps(v_stream.get("avg_frame_rate", "0/0"))
    res_match = (target_w is None or width == target_w) and (target_h is None or height == target_h)
    res_ok = res_match and width > 0 and height > 0 and fps >= 24.0
    exp_txt = f"{target_w}x{target_h}" if (target_w and target_h) else "cualquiera"
    _add(
        QCCheckResult(
            name="resolution_and_fps",
            passed=res_ok,
            detail=f"{width}x{height} @ {fps:.2f} fps (esperado {exp_txt}, >= 24 fps).",
            severity="error",
            repair_action=None if res_ok else "re_render_visuals",
        )
    )

    # 4. duration_coherence
    v_dur = float(v_stream.get("duration") or fmt_info.get("duration") or 0.0) if v_stream else 0.0
    a_dur = float(expected_audio_dur_s) if expected_audio_dur_s is not None else float(
        (a_stream.get("duration") if a_stream else None) or fmt_info.get("duration") or 0.0
    )
    diff = abs(v_dur - a_dur)
    dur_ok = v_dur >= min_duration_s and diff <= 1.8
    _add(
        QCCheckResult(
            name="duration_coherence",
            passed=dur_ok,
            detail=f"video={v_dur:.2f}s, audio={a_dur:.2f}s, diff={diff:.2f}s (mín={min_duration_s:.1f}s, max diff=1.8s).",
            severity="error",
            repair_action=None if dur_ok else "re_render_visuals",
        )
    )

    # 5. no_accidental_black_segments
    blacks = _detect_black_segments(path)
    bad_blacks = [b for b in blacks if b[2] > 1.0]
    black_ok = len(bad_blacks) == 0
    black_detail = (
        "Sin segmentos negros accidentales > 1.0s."
        if black_ok
        else f"Detectados {len(bad_blacks)} segmentos negros > 1.0s: "
        + ", ".join(f"{s:.2f}-{e:.2f}s ({d:.2f}s)" for s, e, d in bad_blacks[:3])
    )
    _add(
        QCCheckResult(
            name="no_accidental_black_segments",
            passed=black_ok,
            detail=black_detail,
            severity="error",
            repair_action=None if black_ok else "re_render_visuals",
        )
    )

    # 6. audio_presence_and_levels
    if a_stream is None:
        _add(
            QCCheckResult(
                name="audio_presence_and_levels",
                passed=False,
                detail="No hay pista de audio en el archivo.",
                severity="error",
                repair_action="re_mix_audio",
            )
        )
    else:
        mean_db, max_db, silences = _analyze_audio(path)
        level_ok = mean_db is not None and (-32.0 < mean_db < -6.0)
        long_silence = [s for s in silences if s >= 2.8]
        audio_ok = level_ok and len(long_silence) == 0
        _add(
            QCCheckResult(
                name="audio_presence_and_levels",
                passed=audio_ok,
                detail=(
                    f"mean={mean_db:.1f} dB, max={max_db if max_db is not None else 'N/A'} dB, "
                    f"silencios>=2.8s={len(long_silence)} (rango -32 < mean < -6 dB)."
                    if mean_db is not None
                    else "No se pudo medir volumen con volumedetect."
                ),
                severity="error",
                repair_action=None if audio_ok else "re_mix_audio",
            )
        )

    # 7. subtitle_bounds
    _add(_check_subtitle_bounds(Path(ass_path) if ass_path else None, width or target_w, height or target_h))

    # 8. fact_grounding
    text_chunks: list[str] = []
    if storyboard is not None:
        text_chunks.append(storyboard.title)
        text_chunks.append(storyboard.description)
        for sc in storyboard.scenes:
            text_chunks.append(sc.narration)
            text_chunks.append(sc.on_screen_title)
            text_chunks.extend(sc.on_screen_bullets)
    if ass_path:
        text_chunks.append(_extract_subtitle_text(Path(ass_path)))
    if srt_path:
        text_chunks.append(_extract_subtitle_text(Path(srt_path)))

    forbidden = find_forbidden_claims("\n".join(text_chunks))
    facts_ok = len(forbidden) == 0
    _add(
        QCCheckResult(
            name="fact_grounding",
            passed=facts_ok,
            detail=(
                "Sin afirmaciones exageradas o prohibidas."
                if facts_ok
                else f"Frases prohibidas detectadas: {', '.join(forbidden)}"
            ),
            severity="error",
            repair_action=None,
        )
    )

    # 9 & 10. Optional MotionMaxxing gates (G5 DOM lint + G0/G2/G3 look.py contact sheet)
    if lint_report_path is not None:
        _add(_check_motionmaxxing_lint(Path(lint_report_path)))
    if project_dir is not None:
        _add(
            _check_motionmaxxing_look(
                path,
                Path(project_dir),
                Path(events_json_path) if events_json_path else None,
                expected_audio_dur_s,
            )
        )

    overall_passed = all(c.passed for c in checks if c.severity == "error")
    report = QCReport(
        video_path=str(path),
        passed=overall_passed,
        checks=checks,
        repair_actions=repair_actions,
        duration_s=round(v_dur, 3),
        width=width,
        height=height,
        file_size_bytes=size_bytes,
    )
    logger.info("QC %s for %s (%d/%d checks passed)", "PASS" if overall_passed else "FAIL", path.name,
                sum(1 for c in checks if c.passed), len(checks))
    return report
