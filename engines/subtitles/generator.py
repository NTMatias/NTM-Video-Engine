from __future__ import annotations

import colorsys
import re
from pathlib import Path

from core.models import Storyboard, SubtitleTrack, VideoFormat, VoiceClip

try:
    from PIL import ImageFont  # type: ignore[import-untyped]
except ImportError:
    ImageFont = None  # type: ignore[assignment]

_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")
_ASS_TAG_RE = re.compile(r"\{[^}]*\}")
_ASS_TIME_RE = re.compile(r"^(\d+):(\d{2}):(\d{2})\.(\d{2})$")
_VOWEL_GROUP_RE = re.compile(r"[aeiouáéíóúüAEIOUÁÉÍÓÚÜ]+")

FONT_NAME = "Segoe UI"
MARGIN_LR = 70
OUTLINE_PX = 5
SHADOW_PX = 2
FALLBACK_ACCENT_HEX = "#22C55E"
ALT_FALLBACK_ACCENT_HEX = "#38BDF8"


def _parse_hex_rgb(hex_color: str) -> tuple[int, int, int] | None:
    m = _HEX_RE.match((hex_color or "").strip())
    if not m:
        return None
    h = m.group(1)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _is_too_white(rgb: tuple[int, int, int]) -> bool:
    r, g, b = [c / 255.0 for c in rgb]
    luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b
    _, sat, _ = colorsys.rgb_to_hsv(r, g, b)
    return luminance > 0.78 and sat < 0.28


def hex_to_ass_bgr(hex_color: str, fallback_hex: str = FALLBACK_ACCENT_HEX) -> str:
    """Convert #RRGGBB to ASS &H00BBGGRR, enforcing contrast against white text."""
    rgb = _parse_hex_rgb(hex_color)
    if rgb is None or _is_too_white(rgb):
        fb_rgb = _parse_hex_rgb(fallback_hex)
        if fb_rgb is None or _is_too_white(fb_rgb):
            fb_rgb = _parse_hex_rgb(ALT_FALLBACK_ACCENT_HEX) or (56, 189, 248)
        rgb = fb_rgb
    r, g, b = rgb
    return f"&H00{b:02X}{g:02X}{r:02X}"


def _font_size_for_format(fmt: VideoFormat) -> int:
    return {
        VideoFormat.VERTICAL: 72,
        VideoFormat.HORIZONTAL: 54,
        VideoFormat.SQUARE: 60,
    }[fmt]


def _chunk_bounds_for_format(fmt: VideoFormat) -> tuple[int, int]:
    return {
        VideoFormat.VERTICAL: (2, 4),
        VideoFormat.HORIZONTAL: (4, 6),
        VideoFormat.SQUARE: (3, 5),
    }[fmt]


def _split_words_into_chunks(
    words: list[str],
    min_words: int,
    max_words: int,
    font_size: int | None = None,
    max_width_px: float | None = None,
) -> list[list[str]]:
    """Split words into balanced rhythmic chunks respecting word count and pixel width."""
    if not words:
        return []

    def _fits(cand: list[str]) -> bool:
        if font_size is None or max_width_px is None or len(cand) <= 1:
            return True
        return _measure_text_px(" ".join(cand), font_size) <= max_width_px

    n = len(words)
    if n <= max_words and _fits(words):
        return [words]

    target = (min_words + max_words) // 2
    chunks: list[list[str]] = []
    idx = 0
    while idx < n:
        remaining = n - idx
        if remaining <= max_words and _fits(words[idx:]):
            chunks.append(words[idx:])
            break
        # Prefer natural punctuation breaks inside [min_words, max_words] that fit safe width.
        best_end = min(n, idx + target)
        for k in range(idx + min_words, min(n, idx + max_words) + 1):
            if words[k - 1].endswith((".", "!", "?", ";", ":", ",")) and _fits(words[idx:k]):
                best_end = k
                break
        # Avoid leaving a trailing short orphan chunk when it fits.
        if 0 < (n - best_end) < min_words:
            if (best_end - idx) > min_words:
                best_end -= 1
            elif remaining <= max_words and _fits(words[idx:]):
                best_end = n
        # Shrink chunk until it fits inside the safe pixel width (down to 1 word).
        while best_end - idx > 1 and not _fits(words[idx:best_end]):
            best_end -= 1
        chunks.append(words[idx:best_end])
        idx = best_end

    # Rebalance last chunk if shorter than min_words and previous can lend a word within bounds.
    if len(chunks) >= 2 and len(chunks[-1]) < min_words and len(chunks[-2]) > min_words:
        cand_last = [chunks[-2][-1], *chunks[-1]]
        if _fits(cand_last):
            chunks[-1].insert(0, chunks[-2].pop())

    return chunks


def _estimate_word_weight(word: str) -> float:
    clean = re.sub(r"[^\wáéíóúüñÁÉÍÓÚÜÑ]", "", word)
    syllables = max(1, len(_VOWEL_GROUP_RE.findall(clean)))
    char_factor = max(1, len(clean)) * 0.14
    pause_bonus = 0.0
    if word.endswith((".", "!", "?")):
        pause_bonus = 0.85
    elif word.endswith((";", ":")):
        pause_bonus = 0.55
    elif word.endswith(","):
        pause_bonus = 0.35
    return max(0.6, syllables * 0.85 + char_factor + pause_bonus)


def _format_ass_time_cs(centiseconds: int) -> str:
    cs = max(0, int(centiseconds))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, c = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def _format_srt_time(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000.0)))
    h, rem = divmod(ms_total, 3600000)
    m, rem = divmod(rem, 60000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _escape_ass_text(text: str) -> str:
    return text.replace("{", "(").replace("}", ")").replace("\n", " ")


def _allocate_centiseconds(weights: list[float], total_cs: int) -> list[int]:
    """Distribute integer centiseconds proportionally with exact sum = total_cs."""
    if not weights:
        return []
    count = len(weights)
    if total_cs <= count:
        return [1] * total_cs + [0] * (count - total_cs)

    total_w = sum(weights) or float(count)
    raw = [(w / total_w) * total_cs for w in weights]
    floored = [max(1, int(x)) for x in raw]
    diff = total_cs - sum(floored)

    # Adjust by fractional remainder so exact total matches with no drift.
    order = sorted(range(count), key=lambda i: raw[i] - int(raw[i]), reverse=(diff > 0))
    step = 1 if diff > 0 else -1
    idx = 0
    while diff != 0 and count > 0:
        i = order[idx % count]
        if step < 0 and floored[i] <= 1:
            idx += 1
            continue
        floored[i] += step
        diff -= step
        idx += 1
    return floored


def _build_ass_header(width: int, height: int, font_size: int, margin_v: int) -> str:
    return "\n".join(
        [
            "[Script Info]",
            "; Generated by NTM Autonomous Video Engine",
            "ScriptType: v4.00+",
            f"PlayResX: {width}",
            f"PlayResY: {height}",
            "WrapStyle: 0",
            "ScaledBorderAndShadow: yes",
            "YCbCr Matrix: TV.709",
            "",
            "[V4+ Styles]",
            (
                "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
                "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
                "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
                "Alignment, MarginL, MarginR, MarginV, Encoding"
            ),
            (
                f"Style: Default,{FONT_NAME},{font_size},&H00FFFFFF,&H0022C55E,"
                f"&H00121212,&H96000000,-1,0,0,0,100,100,0,0,1,{OUTLINE_PX},{SHADOW_PX},"
                f"2,{MARGIN_LR},{MARGIN_LR},{margin_v},1"
            ),
            "",
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        ]
    )


def generate_subtitles(
    storyboard: Storyboard,
    voice_clips: list[VoiceClip],
    project_dir: Path,
    total_duration_s: float | None = None,
) -> SubtitleTrack:
    """Generate word-highlighted ASS and chunk-level SRT synced to real VoiceClip times."""
    subs_dir = project_dir / "subtitles"
    subs_dir.mkdir(parents=True, exist_ok=True)
    ass_path = subs_dir / "subtitles.ass"
    srt_path = subs_dir / "subtitles.srt"

    fmt = storyboard.format
    width = fmt.width
    height = fmt.height
    font_size = _font_size_for_format(fmt)
    min_words, max_words = _chunk_bounds_for_format(fmt)
    margin_v = fmt.margin_v

    clip_by_index = {c.scene_index: c for c in voice_clips}
    clip_by_id = {c.scene_id: c for c in voice_clips}

    ass_lines: list[str] = [_build_ass_header(width, height, font_size, margin_v)]
    srt_blocks: list[str] = []
    srt_counter = 1
    chunk_count = 0
    last_end_cs = 0

    for scene in sorted(storyboard.scenes, key=lambda s: s.index):
        clip = clip_by_index.get(scene.index) or clip_by_id.get(scene.scene_id)
        if clip is None:
            continue

        words = [w for w in scene.narration.strip().split() if w]
        if not words:
            continue

        start_cs = max(last_end_cs, int(round(clip.start_s * 100.0)))
        end_cs = max(start_cs + len(words), int(round(clip.end_s * 100.0)))
        scene_total_cs = end_cs - start_cs

        # Choose vibrant accessible highlight color in ASS BGR order.
        accent_ass = hex_to_ass_bgr(
            scene.accent_color,
            fallback_hex=FALLBACK_ACCENT_HEX,
        )

        safe_width_px = max(100.0, (width - 2 * MARGIN_LR) * 0.96)
        chunks = _split_words_into_chunks(
            words,
            min_words=min_words,
            max_words=max_words,
            font_size=font_size,
            max_width_px=safe_width_px,
        )
        chunk_weights = [sum(_estimate_word_weight(w) for w in ch) for ch in chunks]
        chunk_durs_cs = _allocate_centiseconds(chunk_weights, scene_total_cs)

        cursor_cs = start_cs
        for chunk, ch_dur_cs in zip(chunks, chunk_durs_cs):
            if ch_dur_cs <= 0:
                continue
            chunk_count += 1
            ch_start_cs = cursor_cs
            ch_end_cs = cursor_cs + ch_dur_cs
            cursor_cs = ch_end_cs

            # SRT cue for the whole rhythmic chunk
            plain_chunk = " ".join(chunk)
            srt_blocks.append(
                f"{srt_counter}\n"
                f"{_format_srt_time(ch_start_cs / 100.0)} --> {_format_srt_time(ch_end_cs / 100.0)}\n"
                f"{plain_chunk}\n"
            )
            srt_counter += 1

            # ASS word-level active highlight events within this chunk
            word_weights = [_estimate_word_weight(w) for w in chunk]
            word_durs_cs = _allocate_centiseconds(word_weights, ch_dur_cs)
            w_cursor_cs = ch_start_cs

            for active_idx, w_dur_cs in enumerate(word_durs_cs):
                if w_dur_cs <= 0:
                    continue
                ev_start_cs = w_cursor_cs
                ev_end_cs = w_cursor_cs + w_dur_cs
                w_cursor_cs = ev_end_cs

                rendered_words: list[str] = []
                for j, raw_w in enumerate(chunk):
                    safe_w = _escape_ass_text(raw_w)
                    if j == active_idx:
                        rendered_words.append(f"{{\\c{accent_ass}&}}{safe_w}{{\\c&H00FFFFFF&}}")
                    else:
                        rendered_words.append(safe_w)

                text = " ".join(rendered_words)
                ass_lines.append(
                    f"Dialogue: 0,{_format_ass_time_cs(ev_start_cs)},{_format_ass_time_cs(ev_end_cs)},"
                    f"Default,,0,0,0,,{text}"
                )

        last_end_cs = max(last_end_cs, cursor_cs)

    ass_path.write_text("\n".join(ass_lines) + "\n", encoding="utf-8")
    srt_path.write_text("\n".join(srt_blocks), encoding="utf-8")

    track_dur = float(total_duration_s) if total_duration_s is not None else (last_end_cs / 100.0)
    return SubtitleTrack(
        ass_path=str(ass_path),
        srt_path=str(srt_path),
        chunk_count=chunk_count,
        total_duration_s=round(track_dur, 4),
    )


def _parse_ass_time_to_cs(ts: str) -> int | None:
    m = _ASS_TIME_RE.match(ts.strip())
    if not m:
        return None
    h, mn, s, cs = (int(g) for g in m.groups())
    if mn >= 60 or s >= 60:
        return None
    return ((h * 60 + mn) * 60 + s) * 100 + cs


def _measure_text_px(text: str, font_size: int) -> float:
    if ImageFont is not None:
        for candidate in (
            r"C:\Windows\Fonts\segoeuib.ttf",
            r"C:\Windows\Fonts\segoeui.ttf",
            r"C:\Windows\Fonts\arialbd.ttf",
        ):
            if Path(candidate).is_file():
                try:
                    font = ImageFont.truetype(candidate, font_size)
                    bbox = font.getbbox(text)
                    return float(bbox[2] - bbox[0])
                except Exception:
                    continue
    # Conservative fallback estimate if TTF font cannot be opened
    return len(text) * font_size * 0.56


def validate_ass_bounds(ass_path: Path, width: int, height: int) -> tuple[bool, list[str]]:
    """Validate ASS resolution, non-overlapping timestamps, and safe horizontal line widths."""
    issues: list[str] = []
    if not ass_path.is_file():
        return False, [f"ASS file not found: {ass_path}"]

    content = ass_path.read_text(encoding="utf-8")
    play_res_x: int | None = None
    play_res_y: int | None = None
    font_size = 54
    margin_l = MARGIN_LR
    margin_r = MARGIN_LR
    prev_end_cs: int | None = None
    dialogue_count = 0

    for line_no, raw_line in enumerate(content.splitlines(), start=1):
        line = raw_line.strip()
        if line.startswith("PlayResX:"):
            try:
                play_res_x = int(line.split(":", 1)[1].strip())
            except ValueError:
                issues.append(f"Line {line_no}: invalid PlayResX value '{line}'")
        elif line.startswith("PlayResY:"):
            try:
                play_res_y = int(line.split(":", 1)[1].strip())
            except ValueError:
                issues.append(f"Line {line_no}: invalid PlayResY value '{line}'")
        elif line.startswith("Style:"):
            parts = line.split(":", 1)[1].strip().split(",")
            if len(parts) >= 22:
                try:
                    font_size = int(float(parts[2]))
                    margin_l = int(parts[19])
                    margin_r = int(parts[20])
                except ValueError:
                    issues.append(f"Line {line_no}: invalid Style metrics.")
        elif line.startswith("Dialogue:"):
            dialogue_count += 1
            payload = line.split(":", 1)[1].strip()
            parts = payload.split(",", 9)
            if len(parts) < 10:
                issues.append(f"Line {line_no}: malformed Dialogue line.")
                continue
            start_cs = _parse_ass_time_to_cs(parts[1])
            end_cs = _parse_ass_time_to_cs(parts[2])
            if start_cs is None or end_cs is None:
                issues.append(f"Line {line_no}: invalid timestamp '{parts[1]}' -> '{parts[2]}'")
                continue
            if start_cs < 0 or end_cs <= start_cs:
                issues.append(f"Line {line_no}: non-positive duration ({parts[1]} -> {parts[2]})")
            if prev_end_cs is not None and start_cs < prev_end_cs:
                issues.append(
                    f"Line {line_no}: overlapping timestamp {parts[1]} starts before previous end "
                    f"({_format_ass_time_cs(prev_end_cs)})"
                )
            prev_end_cs = end_cs if prev_end_cs is None else max(prev_end_cs, end_cs)

            safe_width = max(100, width - margin_l - margin_r)
            stripped = _ASS_TAG_RE.sub("", parts[9])
            for visual_line in stripped.replace("\\n", "\n").replace("\\N", "\n").split("\n"):
                px_w = _measure_text_px(visual_line.strip(), font_size)
                if px_w > safe_width:
                    issues.append(
                        f"Line {line_no}: line exceeds safe width ({px_w:.0f}px > {safe_width}px): "
                        f"'{visual_line.strip()}'"
                    )

    if play_res_x != width:
        issues.append(f"PlayResX mismatch: expected {width}, got {play_res_x}")
    if play_res_y != height:
        issues.append(f"PlayResY mismatch: expected {height}, got {play_res_y}")
    if dialogue_count == 0:
        issues.append("ASS file contains zero Dialogue events.")

    return len(issues) == 0, issues
