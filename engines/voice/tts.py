from __future__ import annotations

import asyncio
import base64
import json
import logging
import math
import os
import shutil
import subprocess
import tempfile
import threading
import time
import wave
from pathlib import Path
from typing import Any

import numpy as np
import requests
from scipy.signal import resample_poly

from core.cache import QuotaLedger, sha256_json
from core.config import EngineConfig
from core.models import Storyboard, VoiceClip

try:
    import edge_tts  # type: ignore[import-untyped]
except ImportError:
    edge_tts = None  # type: ignore[assignment]

try:
    from google import genai as google_genai  # type: ignore[import-untyped]
    from google.genai import types as google_genai_types  # type: ignore[import-untyped]
except ImportError:
    google_genai = None  # type: ignore[assignment]
    google_genai_types = None  # type: ignore[assignment]

try:
    from piper_tts import PiperVoice, SynthesisConfig  # type: ignore[import-untyped]
except ImportError:
    try:
        from piper import PiperVoice, SynthesisConfig  # type: ignore[import-untyped]
    except ImportError:
        PiperVoice = None  # type: ignore[assignment]
        SynthesisConfig = None  # type: ignore[assignment]

CACHE_FORMAT_VERSION = "v2.2_48k_mono_pcm16_studioeq_expressive"
DEFAULT_SAMPLE_RATE = 48000
DEFAULT_LEAD_IN_S = 0.15
DEFAULT_TAIL_OUT_S = 0.55
DEFAULT_TRIM_MARGIN_S = 0.05
DEFAULT_LONG_SILENCE_S = 0.08
DEFAULT_TARGET_PEAK_DBFS = -1.5
DEFAULT_EDGE_VOICE = "en-US-AndrewMultilingualNeural"
DEFAULT_EDGE_PITCH = "+0Hz"
DEFAULT_EDGE_RATE = "+2%"
DEFAULT_ELEVENLABS_VOICE = "pNInz6obpgDQGcFmaJgB"
DEFAULT_ELEVENLABS_MODEL = "eleven_multilingual_v2"
DEFAULT_GEMINI_TTS_MODEL = "gemini-2.5-flash-preview-tts"
DEFAULT_GEMINI_TTS_VOICE = "Puck"
STUDIO_EQ_FILTER = (
    "highpass=f=75,"
    "equalizer=f=180:width_type=o:width=1.2:g=2.4,"
    "equalizer=f=3200:width_type=o:width=1.3:g=1.4,"
    "acompressor=threshold=-18dB:ratio=2.2:attack=12:release=120"
)
EDGE_TTS_MAX_ATTEMPTS = 4
EDGE_TTS_BACKOFF_S = 1.4


def _read_wav_as_float32_mono(wav_path: Path) -> tuple[np.ndarray, int]:
    """Read a PCM WAV file and return (mono float32 in [-1, 1], sample_rate)."""
    with wave.open(str(wav_path), "rb") as wf:
        n_channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        sample_rate = wf.getframerate()
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)

    if n_frames == 0:
        return np.zeros(0, dtype=np.float32), sample_rate

    if sampwidth == 1:
        data = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif sampwidth == 2:
        data = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    elif sampwidth == 3:
        raw_u8 = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
        signed = (
            raw_u8[:, 0].astype(np.int32)
            | (raw_u8[:, 1].astype(np.int32) << 8)
            | (raw_u8[:, 2].astype(np.int32) << 16)
        )
        signed = np.where(signed & 0x800000, signed - 0x1000000, signed)
        data = signed.astype(np.float32) / 8388608.0
    elif sampwidth == 4:
        data = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
    else:
        raise ValueError(f"Unsupported WAV sample width: {sampwidth}")

    if n_channels > 1:
        data = data.reshape(-1, n_channels).mean(axis=1)

    return np.clip(data, -1.0, 1.0).astype(np.float32), sample_rate


def _write_float32_mono_wav(wav_path: Path, samples: np.ndarray, sample_rate: int) -> None:
    """Write mono float32 audio in [-1, 1] as 16-bit PCM WAV."""
    wav_path.parent.mkdir(parents=True, exist_ok=True)
    clipped = np.clip(samples, -1.0, 1.0)
    pcm16 = np.round(clipped * 32767.0).astype(np.int16)
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16.tobytes())


def _is_valid_pcm16_mono_wav(wav_path: Path, sample_rate: int) -> bool:
    if not wav_path.is_file() or wav_path.stat().st_size <= 44:
        return False
    try:
        with wave.open(str(wav_path), "rb") as wf:
            return (
                wf.getnchannels() == 1
                and wf.getsampwidth() == 2
                and wf.getframerate() == sample_rate
                and wf.getnframes() > 0
            )
    except Exception:
        return False


def get_wav_duration_s(wav_path: Path) -> float:
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        frames = wf.getnframes()
        return frames / float(sr) if sr > 0 else 0.0


def _trim_silence_with_offset(
    samples: np.ndarray,
    sample_rate: int,
    rms_threshold: float = 0.004,
    margin_s: float = DEFAULT_TRIM_MARGIN_S,
    min_silence_to_trim_s: float = DEFAULT_LONG_SILENCE_S,
) -> tuple[np.ndarray, float]:
    """Very soft edge silence trimmer.

    Only trims leading/trailing silence longer than `min_silence_to_trim_s` (0.08 s),
    preserving natural comma pauses and initial/final consonants with a generous margin.
    Returns (trimmed_samples, trim_start_s).
    """
    if samples.size == 0 or sample_rate <= 0:
        return samples, 0.0

    frame_len = max(1, int(sample_rate * 0.01))  # 10 ms windows
    n_frames = samples.size // frame_len
    if n_frames == 0:
        return samples, 0.0

    framed = samples[: n_frames * frame_len].reshape(n_frames, frame_len)
    rms = np.sqrt(np.mean(framed * framed, axis=1))
    peak_rms = float(np.max(rms)) if rms.size else 0.0
    if peak_rms <= 1e-6:
        return samples, 0.0

    eff_threshold = min(rms_threshold, max(0.001, peak_rms * 0.03))
    active = np.nonzero(rms >= eff_threshold)[0]
    if active.size == 0:
        return samples, 0.0

    lead_silence_samples = int(active[0]) * frame_len
    active_end_sample = min(samples.size, (int(active[-1]) + 1) * frame_len)
    trail_silence_samples = samples.size - active_end_sample

    min_trim_samples = int(round(min_silence_to_trim_s * sample_rate))
    margin_samples = int(round(margin_s * sample_rate))

    if lead_silence_samples > min_trim_samples:
        start_idx = max(0, lead_silence_samples - margin_samples)
    else:
        start_idx = 0

    if trail_silence_samples > min_trim_samples:
        end_idx = min(samples.size, active_end_sample + margin_samples)
    else:
        end_idx = samples.size

    if end_idx <= start_idx:
        return samples, 0.0

    return samples[start_idx:end_idx], start_idx / float(sample_rate)


def _resample_audio(samples: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    if src_sr == dst_sr or samples.size == 0:
        return samples.astype(np.float32)
    divisor = math.gcd(src_sr, dst_sr)
    up = dst_sr // divisor
    down = src_sr // divisor
    out = resample_poly(samples.astype(np.float64), up, down)
    return np.clip(out, -1.0, 1.0).astype(np.float32)


def _normalize_peak(samples: np.ndarray, target_dbfs: float = DEFAULT_TARGET_PEAK_DBFS) -> np.ndarray:
    if samples.size == 0:
        return samples
    peak = float(np.max(np.abs(samples)))
    if peak < 1e-5:
        return samples
    target_linear = 10.0 ** (target_dbfs / 20.0)
    gain = min(target_linear / peak, 12.0)
    return np.clip(samples * gain, -1.0, 1.0).astype(np.float32)


def _soft_fade_edges(samples: np.ndarray, sample_rate: int, fade_ms: float = 6.0) -> np.ndarray:
    fade_len = min(int(sample_rate * fade_ms / 1000.0), samples.size // 4)
    if fade_len <= 1:
        return samples
    out = samples.copy()
    ramp = np.linspace(0.0, 1.0, fade_len, dtype=np.float32)
    out[:fade_len] *= ramp
    out[-fade_len:] *= ramp[::-1]
    return out


def _run_async(coro: Any) -> Any:
    """Run an async coroutine safely even if an event loop is already running."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    result: dict[str, Any] = {}
    error: list[BaseException] = []

    def _runner() -> None:
        try:
            result["value"] = asyncio.run(coro)
        except BaseException as exc:
            error.append(exc)

    thread = threading.Thread(target=_runner, daemon=True)
    thread.start()
    thread.join()
    if error:
        raise error[0]
    return result.get("value")


def _adjust_word_timings(
    word_timings: list[dict[str, float | str]],
    trim_start_s: float,
    duration_s: float,
) -> list[dict[str, float | str]]:
    adjusted: list[dict[str, float | str]] = []
    for item in word_timings:
        txt = str(item.get("text", "")).strip()
        if not txt:
            continue
        raw_start = float(item.get("start_s", 0.0)) - trim_start_s
        raw_end = float(item.get("end_s", raw_start + 0.05)) - trim_start_s
        start_s = max(0.0, min(duration_s, raw_start))
        end_s = max(start_s + 0.01, min(duration_s, raw_end))
        adjusted.append(
            {
                "text": txt,
                "start_s": round(start_s, 4),
                "end_s": round(end_s, 4),
            }
        )
    return adjusted


def _parse_elevenlabs_alignment(alignment: dict[str, Any] | None) -> list[dict[str, float | str]]:
    """Convert ElevenLabs character-level alignment into word-level timings."""
    if not isinstance(alignment, dict):
        return []
    chars = alignment.get("characters") or []
    starts = alignment.get("character_start_times_seconds") or []
    ends = alignment.get("character_end_times_seconds") or []
    n = min(len(chars), len(starts), len(ends))
    if n == 0:
        return []

    words: list[dict[str, float | str]] = []
    cur_chars: list[str] = []
    cur_start: float | None = None
    cur_end: float = 0.0

    for i in range(n):
        ch = str(chars[i])
        st = float(starts[i])
        en = float(ends[i])
        if ch.isspace():
            if cur_chars and cur_start is not None:
                token = "".join(cur_chars).strip()
                if token:
                    words.append({"text": token, "start_s": round(cur_start, 4), "end_s": round(cur_end, 4)})
                cur_chars = []
                cur_start = None
        else:
            if cur_start is None:
                cur_start = st
            cur_chars.append(ch)
            cur_end = max(cur_end, en)

    if cur_chars and cur_start is not None:
        token = "".join(cur_chars).strip()
        if token:
            words.append({"text": token, "start_s": round(cur_start, 4), "end_s": round(cur_end, 4)})
    return words


def _convert_media_to_48k_wav(
    src_path: Path,
    dst_wav: Path,
    sample_rate: int,
    *,
    studio_eq: bool = True,
    raw_pcm_rate: int | None = None,
) -> None:
    """Decode encoded audio or raw PCM16LE into 48 kHz mono PCM16 WAV with optional studio mic EQ."""
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    if raw_pcm_rate is not None:
        cmd.extend(["-f", "s16le", "-ar", str(raw_pcm_rate), "-ac", "1"])
    cmd.extend(["-i", str(src_path)])
    if studio_eq:
        cmd.extend(["-af", STUDIO_EQ_FILTER])
    cmd.extend(["-ar", str(sample_rate), "-ac", "1", "-c:a", "pcm_s16le", str(dst_wav)])
    ff = subprocess.run(cmd, capture_output=True, text=True, timeout=45, check=False)
    if ff.returncode != 0 or not dst_wav.is_file():
        raise RuntimeError(f"FFmpeg audio conversion failed ({ff.returncode}): {ff.stderr.strip()}")


class VoiceEngine:
    """Ultra-human online TTS engine (ElevenLabs / Gemini TTS / Fish Audio / Edge Multilingual V2 + offline fallbacks)."""

    def __init__(self, cfg: EngineConfig, logger: logging.Logger | None = None) -> None:
        self.cfg = cfg
        self.logger = logger or logging.getLogger("ntm_engine.voice")
        self.voice_cfg: dict[str, Any] = cfg.raw.get("voice", {})
        self.sample_rate = int(self.voice_cfg.get("sample_rate", DEFAULT_SAMPLE_RATE))
        self.length_scale = float(self.voice_cfg.get("length_scale", 0.94))
        self.inter_scene_pause_s = float(self.voice_cfg.get("inter_scene_pause_s", 0.16))
        self.preferred_engine = str(self.voice_cfg.get("preferred_engine", "auto")).lower()
        self.default_persona = str(self.voice_cfg.get("default_persona", DEFAULT_EDGE_VOICE))
        self.default_pitch = str(self.voice_cfg.get("default_pitch", DEFAULT_EDGE_PITCH))
        self.default_rate = str(self.voice_cfg.get("default_rate", DEFAULT_EDGE_RATE))
        self.studio_eq = bool(self.voice_cfg.get("studio_eq", True))
        self.quota = QuotaLedger(cfg.cache_dir)
        self.cache_dir = cfg.cache_dir / "voice"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._piper_voice: Any | None = None
        self._kokoro_instance: Any | None = None

    def _load_piper(self) -> Any:
        if self._piper_voice is not None:
            return self._piper_voice
        if PiperVoice is None:
            raise RuntimeError("piper-tts is not installed.")
        model_path = self.cfg.piper_model_path
        if not model_path.is_file():
            raise FileNotFoundError(f"Piper voice model not found: {model_path}")
        self.logger.info("Loading Piper voice model: %s", model_path.name)
        self._piper_voice = PiperVoice.load(str(model_path))
        return self._piper_voice

    def _find_kokoro_assets(self) -> tuple[Path | None, Path | None]:
        model_cfg = self.voice_cfg.get("kokoro_model")
        voices_cfg = self.voice_cfg.get("kokoro_voices")
        model_path: Path | None = None
        voices_path: Path | None = None

        if model_cfg:
            p = Path(str(model_cfg))
            model_path = p if p.is_absolute() else (self.cfg.root / p)
        else:
            matches = sorted(self.cfg.voices_dir.glob("*kokoro*.onnx"))
            if matches:
                model_path = matches[0]

        if voices_cfg:
            p = Path(str(voices_cfg))
            voices_path = p if p.is_absolute() else (self.cfg.root / p)
        else:
            matches = sorted(self.cfg.voices_dir.glob("voices*.bin"))
            if matches:
                voices_path = matches[0]

        if model_path and not model_path.is_file():
            model_path = None
        if voices_path and not voices_path.is_file():
            voices_path = None
        return model_path, voices_path

    def _load_kokoro(self) -> Any:
        if self._kokoro_instance is not None:
            return self._kokoro_instance
        from kokoro_onnx import Kokoro  # type: ignore[import-not-found]

        model_path, voices_path = self._find_kokoro_assets()
        if not model_path or not voices_path:
            raise FileNotFoundError("Kokoro ONNX model or voices.bin not found in assets/voices/.")
        self.logger.info("Loading Kokoro voice model: %s", model_path.name)
        self._kokoro_instance = Kokoro(str(model_path), str(voices_path))
        return self._kokoro_instance

    def _cache_key(self, text: str, engine: str, voice: str, pitch: str, rate: str) -> str:
        if engine == "edge_tts":
            model_id = voice
        elif engine == "elevenlabs":
            model_id = f"{self.cfg.elevenlabs_voice_id}:{self.voice_cfg.get('elevenlabs_model', DEFAULT_ELEVENLABS_MODEL)}"
        elif engine == "gemini_tts":
            model_id = f"{self._resolve_gemini_voice(voice)}:{self.voice_cfg.get('gemini_tts_model', DEFAULT_GEMINI_TTS_MODEL)}"
        elif engine == "fish_audio":
            model_id = str(self.voice_cfg.get("fish_audio_reference_id", "") or "default")
        elif engine == "piper":
            model_id = self.cfg.piper_model_path.name
        elif engine == "kokoro":
            mp, _ = self._find_kokoro_assets()
            model_id = mp.name if mp else "kokoro"
        else:
            model_id = "windows_sapi"

        return sha256_json(
            {
                "v": CACHE_FORMAT_VERSION,
                "engine": engine,
                "voice": model_id,
                "pitch": "+0Hz" if engine == "edge_tts" else "",
                "rate": rate if engine == "edge_tts" else str(round(self.length_scale, 4)),
                "studio_eq": self.studio_eq,
                "sample_rate": self.sample_rate,
                "text": " ".join(text.split()),
            }
        )

    def _resolve_gemini_voice(self, requested_voice: str) -> str:
        pool = self.voice_cfg.get("gemini_tts_voices") or [DEFAULT_GEMINI_TTS_VOICE]
        if requested_voice in pool:
            return requested_voice
        return str(pool[0])

    def _synthesize_with_elevenlabs(
        self,
        text: str,
        out_wav: Path,
    ) -> tuple[float, list[dict[str, float | str]]]:
        api_key = self.cfg.elevenlabs_api_key
        if not api_key:
            raise RuntimeError("ELEVENLABS_API_KEY is not configured.")
        rpd = int(self.voice_cfg.get("elevenlabs_rpd_limit", 40))
        if not self.quota.can_call("elevenlabs", rpm_limit=15, rpd_limit=rpd):
            raise RuntimeError("ElevenLabs daily/minute quota limit reached.")

        voice_id = self.cfg.elevenlabs_voice_id or DEFAULT_ELEVENLABS_VOICE
        model_id = str(self.voice_cfg.get("elevenlabs_model", DEFAULT_ELEVENLABS_MODEL))
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/with-timestamps"
        payload = {
            "text": text,
            "model_id": model_id,
            "voice_settings": {
                "stability": 0.26,
                "similarity_boost": 0.80,
                "style": 0.68,
                "speed": 1.12,
                "use_speaker_boost": True,
            },
        }
        resp = requests.post(
            url,
            headers={
                "xi-api-key": api_key,
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=30,
        )
        self.quota.record("elevenlabs")
        if resp.status_code != 200:
            raise RuntimeError(f"ElevenLabs API HTTP {resp.status_code}: {resp.text[:220]}")

        body = resp.json()
        audio_b64 = body.get("audio_base64")
        if not audio_b64:
            raise RuntimeError("ElevenLabs response missing audio_base64.")
        mp3_bytes = base64.b64decode(audio_b64)
        raw_words = _parse_elevenlabs_alignment(body.get("normalized_alignment") or body.get("alignment"))

        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as mp3_tmp:
            mp3_tmp.write(mp3_bytes)
            mp3_path = Path(mp3_tmp.name)
        raw_wav_path = mp3_path.with_suffix(".48k.wav")
        try:
            _convert_media_to_48k_wav(mp3_path, raw_wav_path, self.sample_rate, studio_eq=self.studio_eq)
            samples, sr = _read_wav_as_float32_mono(raw_wav_path)
            duration_s, trim_start_s = self._postprocess_to_wav(samples, sr, out_wav, soft_trim=True)
            adjusted_words = _adjust_word_timings(raw_words, trim_start_s, duration_s)
            return duration_s, adjusted_words
        finally:
            mp3_path.unlink(missing_ok=True)
            raw_wav_path.unlink(missing_ok=True)

    def _synthesize_with_gemini_tts(
        self,
        text: str,
        requested_voice: str,
        out_wav: Path,
    ) -> tuple[float, list[dict[str, float | str]]]:
        api_key = self.cfg.gemini_api_key
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY is not configured.")
        if google_genai is None or google_genai_types is None:
            raise RuntimeError("google-genai package is not installed.")
        rpd = int(self.voice_cfg.get("gemini_tts_rpd_limit", 15))
        if not self.quota.can_call("gemini_tts", rpm_limit=4, rpd_limit=rpd):
            raise RuntimeError("Gemini TTS quota limit reached.")

        model_name = str(self.voice_cfg.get("gemini_tts_model", DEFAULT_GEMINI_TTS_MODEL))
        voice_name = self._resolve_gemini_voice(requested_voice)
        director_prompt = (
            "Lee el siguiente texto en español latino con tono natural, cercano, humano y dinámico "
            "(como un creador de tecnología en YouTube Shorts/TikTok), respetando pausas y signos. "
            "No leas instrucciones, solo el texto:\n\n"
            f"{text}"
        )

        client = google_genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model=model_name,
            contents=director_prompt,
            config=google_genai_types.GenerateContentConfig(
                response_modalities=["AUDIO"],
                speech_config=google_genai_types.SpeechConfig(
                    voice_config=google_genai_types.VoiceConfig(
                        prebuilt_voice_config=google_genai_types.PrebuiltVoiceConfig(voice_name=voice_name)
                    )
                ),
            ),
        )
        self.quota.record("gemini_tts")

        audio_bytes: bytes | None = None
        mime_type = ""
        for part in response.candidates[0].content.parts:
            inline = getattr(part, "inline_data", None)
            if inline and getattr(inline, "data", None):
                audio_bytes = bytes(inline.data)
                mime_type = str(getattr(inline, "mime_type", "") or "").lower()
                break
        if not audio_bytes:
            raise RuntimeError("Gemini TTS returned no inline audio data.")

        is_pcm = "l16" in mime_type or "pcm" in mime_type or (not audio_bytes.startswith(b"RIFF") and not audio_bytes.startswith(b"ID3"))
        suffix = ".pcm" if is_pcm else ".wav"
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp_in:
            tmp_in.write(audio_bytes)
            src_path = Path(tmp_in.name)
        raw_wav_path = src_path.with_suffix(".48k.wav")
        try:
            _convert_media_to_48k_wav(
                src_path,
                raw_wav_path,
                self.sample_rate,
                studio_eq=self.studio_eq,
                raw_pcm_rate=24000 if is_pcm else None,
            )
            samples, sr = _read_wav_as_float32_mono(raw_wav_path)
            duration_s, _ = self._postprocess_to_wav(samples, sr, out_wav, soft_trim=True)
            return duration_s, []
        finally:
            src_path.unlink(missing_ok=True)
            raw_wav_path.unlink(missing_ok=True)

    def _synthesize_with_fish_audio(
        self,
        text: str,
        out_wav: Path,
    ) -> tuple[float, list[dict[str, float | str]]]:
        api_key = self.cfg.fish_audio_api_key
        if not api_key:
            raise RuntimeError("FISH_AUDIO_API_KEY is not configured.")
        rpd = int(self.voice_cfg.get("fish_audio_rpd_limit", 40))
        if not self.quota.can_call("fish_audio", rpm_limit=15, rpd_limit=rpd):
            raise RuntimeError("Fish Audio quota limit reached.")

        payload: dict[str, Any] = {
            "text": text,
            "format": "mp3",
            "normalize": True,
        }
        ref_id = str(self.voice_cfg.get("fish_audio_reference_id", "") or "").strip()
        if ref_id:
            payload["reference_id"] = ref_id

        resp = requests.post(
            "https://api.fish.audio/v1/tts",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=30,
        )
        self.quota.record("fish_audio")
        if resp.status_code != 200 or not resp.content:
            raise RuntimeError(f"Fish Audio API HTTP {resp.status_code}")

        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as mp3_tmp:
            mp3_tmp.write(resp.content)
            mp3_path = Path(mp3_tmp.name)
        raw_wav_path = mp3_path.with_suffix(".48k.wav")
        try:
            _convert_media_to_48k_wav(mp3_path, raw_wav_path, self.sample_rate, studio_eq=self.studio_eq)
            samples, sr = _read_wav_as_float32_mono(raw_wav_path)
            duration_s, _ = self._postprocess_to_wav(samples, sr, out_wav, soft_trim=True)
            return duration_s, []
        finally:
            mp3_path.unlink(missing_ok=True)
            raw_wav_path.unlink(missing_ok=True)

    def _postprocess_to_wav(
        self,
        samples: np.ndarray,
        src_sr: int,
        out_wav: Path,
        *,
        soft_trim: bool = True,
    ) -> tuple[float, float]:
        if soft_trim:
            trimmed, trim_start_s = _trim_silence_with_offset(
                samples,
                src_sr,
                margin_s=DEFAULT_TRIM_MARGIN_S,
                min_silence_to_trim_s=DEFAULT_LONG_SILENCE_S,
            )
        else:
            trimmed, trim_start_s = samples, 0.0
        resampled = _resample_audio(trimmed, src_sr, self.sample_rate)
        normalized = _normalize_peak(resampled, target_dbfs=DEFAULT_TARGET_PEAK_DBFS)
        smoothed = _soft_fade_edges(normalized, self.sample_rate, fade_ms=6.0)
        _write_float32_mono_wav(out_wav, smoothed, self.sample_rate)
        return smoothed.size / float(self.sample_rate), trim_start_s

    async def _edge_tts_stream(
        self,
        text: str,
        voice: str,
        pitch: str,
        rate: str,
    ) -> tuple[bytes, list[dict[str, float | str]]]:
        communicate = edge_tts.Communicate(
            text=text,
            voice=voice,
            rate=rate,
            pitch=pitch,
            boundary="WordBoundary",
        )
        audio_chunks = bytearray()
        words: list[dict[str, float | str]] = []
        async for chunk in communicate.stream():
            ctype = chunk.get("type")
            if ctype == "audio":
                data = chunk.get("data")
                if data:
                    audio_chunks.extend(data)
            elif ctype == "WordBoundary":
                offset = float(chunk.get("offset", 0.0))
                duration = float(chunk.get("duration", 0.0))
                words.append(
                    {
                        "text": str(chunk.get("text", "")),
                        "start_s": offset / 1e7,
                        "end_s": (offset + duration) / 1e7,
                    }
                )
        return bytes(audio_chunks), words

    def _synthesize_with_edge_tts(
        self,
        text: str,
        voice: str,
        pitch: str,
        rate: str,
        out_wav: Path,
    ) -> tuple[float, list[dict[str, float | str]]]:
        if edge_tts is None:
            raise RuntimeError("edge-tts is not installed.")
        if not shutil.which("ffmpeg"):
            raise RuntimeError("ffmpeg is required to decode edge-tts MP3 output.")

        last_exc: Exception | None = None
        mp3_bytes = b""
        raw_words: list[dict[str, float | str]] = []

        # CRITICAL: force +0Hz on edge_tts so the neural vocoder is NEVER digitally pitch-warped
        safe_pitch = "+0Hz"
        for attempt in range(1, EDGE_TTS_MAX_ATTEMPTS + 1):
            try:
                mp3_bytes, raw_words = _run_async(self._edge_tts_stream(text, voice, safe_pitch, rate))
                if not mp3_bytes:
                    raise RuntimeError("edge-tts returned empty audio stream.")
                break
            except Exception as exc:
                last_exc = exc
                if attempt < EDGE_TTS_MAX_ATTEMPTS:
                    wait_s = EDGE_TTS_BACKOFF_S * attempt
                    self.logger.warning(
                        "edge-tts attempt %d/%d failed (%s); retrying in %.1fs...",
                        attempt,
                        EDGE_TTS_MAX_ATTEMPTS,
                        exc,
                        wait_s,
                    )
                    time.sleep(wait_s)
        else:
            # Try one alternate Microsoft Multilingual V2 voice before falling back to Piper offline
            alt_voice = (
                "en-US-BrianMultilingualNeural"
                if voice != "en-US-BrianMultilingualNeural"
                else "en-US-AndrewMultilingualNeural"
            )
            self.logger.warning(
                "edge-tts '%s' failed after %d attempts (%s); trying alternate voice '%s'...",
                voice,
                EDGE_TTS_MAX_ATTEMPTS,
                last_exc,
                alt_voice,
            )
            try:
                mp3_bytes, raw_words = _run_async(self._edge_tts_stream(text, alt_voice, safe_pitch, rate))
                if not mp3_bytes:
                    raise RuntimeError("alternate edge-tts returned empty audio stream.")
            except Exception as alt_exc:
                raise RuntimeError(
                    f"edge-tts failed after {EDGE_TTS_MAX_ATTEMPTS} attempts + alt '{alt_voice}': {last_exc} | {alt_exc}"
                ) from alt_exc

        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as mp3_tmp:
            mp3_tmp.write(mp3_bytes)
            mp3_path = Path(mp3_tmp.name)
        raw_wav_path = mp3_path.with_suffix(".48k.wav")

        try:
            _convert_media_to_48k_wav(mp3_path, raw_wav_path, self.sample_rate, studio_eq=self.studio_eq)

            samples, sr = _read_wav_as_float32_mono(raw_wav_path)
            if samples.size == 0:
                raise RuntimeError("Decoded edge-tts WAV is empty.")

            duration_s, trim_start_s = self._postprocess_to_wav(samples, sr, out_wav, soft_trim=True)
            adjusted_words = _adjust_word_timings(raw_words, trim_start_s, duration_s)
            return duration_s, adjusted_words
        finally:
            mp3_path.unlink(missing_ok=True)
            raw_wav_path.unlink(missing_ok=True)

    def _synthesize_with_piper(self, text: str, out_wav: Path) -> float:
        voice = self._load_piper()
        syn_config = SynthesisConfig(length_scale=self.length_scale) if SynthesisConfig is not None else None
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            with wave.open(str(tmp_path), "wb") as wf:
                voice.synthesize_wav(text, wf, syn_config=syn_config, set_wav_format=True)
            samples, sr = _read_wav_as_float32_mono(tmp_path)
            if samples.size == 0:
                raise RuntimeError("Piper generated empty audio.")
            dur, _ = self._postprocess_to_wav(samples, sr, out_wav, soft_trim=True)
            return dur
        finally:
            tmp_path.unlink(missing_ok=True)

    def _synthesize_with_kokoro(self, text: str, out_wav: Path) -> float:
        kokoro = self._load_kokoro()
        voice_name = str(self.voice_cfg.get("kokoro_voice", "ef_dora"))
        lang = str(self.voice_cfg.get("kokoro_lang", "es"))
        speed = round(1.0 / max(0.5, self.length_scale), 3)
        samples, sr = kokoro.create(text, voice=voice_name, speed=speed, lang=lang)
        arr = np.asarray(samples, dtype=np.float32)
        if arr.ndim > 1:
            arr = arr.mean(axis=1)
        if arr.size == 0:
            raise RuntimeError("Kokoro generated empty audio.")
        dur, _ = self._postprocess_to_wav(arr, int(sr), out_wav, soft_trim=True)
        return dur

    def _synthesize_with_sapi(self, text: str, out_wav: Path) -> float:
        if os.name != "nt":
            raise RuntimeError("Windows SAPI fallback is only available on Windows.")

        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".txt", delete=False) as txt_tmp:
            txt_tmp.write(text)
            txt_path = Path(txt_tmp.name)
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as wav_tmp:
            raw_wav_path = Path(wav_tmp.name)

        ps_script = (
            "Add-Type -AssemblyName System.Speech; "
            "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$esVoice = $synth.GetInstalledVoices() | Where-Object { "
            "$_.Enabled -and $_.VoiceInfo.Culture.Name -like 'es-*' } | Select-Object -First 1; "
            "if ($esVoice) { $synth.SelectVoice($esVoice.VoiceInfo.Name) }; "
            f"$synth.Rate = {max(-10, min(10, int(round((1.0 - self.length_scale) * 10))))}; "
            f"$text = [System.IO.File]::ReadAllText('{str(txt_path).replace(chr(39), chr(39)*2)}', [System.Text.Encoding]::UTF8); "
            f"$synth.SetOutputToWaveFile('{str(raw_wav_path).replace(chr(39), chr(39)*2)}'); "
            "$synth.Speak($text); "
            "$synth.Dispose();"
        )

        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            if proc.returncode != 0:
                raise RuntimeError(f"SAPI PowerShell failed ({proc.returncode}): {proc.stderr.strip()}")
            if not raw_wav_path.is_file() or raw_wav_path.stat().st_size <= 44:
                raise RuntimeError("SAPI produced empty WAV output.")

            converted_path = raw_wav_path.with_suffix(".48k.wav")
            if shutil.which("ffmpeg"):
                ff = subprocess.run(
                    [
                        "ffmpeg",
                        "-y",
                        "-i",
                        str(raw_wav_path),
                        "-ar",
                        str(self.sample_rate),
                        "-ac",
                        "1",
                        "-c:a",
                        "pcm_s16le",
                        str(converted_path),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                if ff.returncode == 0 and converted_path.is_file():
                    samples, sr = _read_wav_as_float32_mono(converted_path)
                    converted_path.unlink(missing_ok=True)
                    dur, _ = self._postprocess_to_wav(samples, sr, out_wav, soft_trim=True)
                    return dur

            samples, sr = _read_wav_as_float32_mono(raw_wav_path)
            dur, _ = self._postprocess_to_wav(samples, sr, out_wav, soft_trim=True)
            return dur
        finally:
            txt_path.unlink(missing_ok=True)
            raw_wav_path.unlink(missing_ok=True)

    def _engine_order(self) -> list[str]:
        base_auto = ["elevenlabs", "gemini_tts", "fish_audio", "edge_tts", "piper", "kokoro", "windows_sapi"]
        pref = self.preferred_engine
        if pref == "auto":
            return base_auto
        if pref in {"elevenlabs", "gemini_tts", "fish_audio", "edge_tts", "piper", "kokoro"}:
            return [pref] + [e for e in base_auto if e != pref]
        if pref in {"sapi", "windows_sapi"}:
            return ["windows_sapi", "edge_tts", "piper"]
        return base_auto

    def available_engines(self) -> dict[str, bool]:
        return {
            "elevenlabs": bool(self.cfg.elevenlabs_api_key),
            "gemini_tts": bool(self.cfg.gemini_api_key and google_genai is not None),
            "fish_audio": bool(self.cfg.fish_audio_api_key),
            "edge_tts": edge_tts is not None,
            "piper": bool(PiperVoice is not None and self.cfg.piper_model_path.is_file()),
            "windows_sapi": os.name == "nt",
        }

    def _load_cached_words(self, words_path: Path) -> list[dict[str, float | str]]:
        if not words_path.is_file():
            return []
        try:
            data = json.loads(words_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
        except Exception:
            pass
        return []

    def synthesize_text_with_timings(
        self,
        text: str,
        *,
        voice: str | None = None,
        pitch: str | None = None,
        rate: str | None = None,
    ) -> tuple[Path, float, str, bool, list[dict[str, float | str]]]:
        """Synthesize text with SHA-256 WAV + word-timing JSON caching.

        Returns (cache_wav_path, duration_s, engine_used, cached, relative_word_timings).
        """
        cleaned = " ".join(text.strip().split())
        if not cleaned:
            raise ValueError("Cannot synthesize empty narration text.")

        eff_voice = (voice or self.default_persona).strip() or DEFAULT_EDGE_VOICE
        eff_pitch = (pitch or self.default_pitch).strip() or DEFAULT_EDGE_PITCH
        eff_rate = (rate or self.default_rate).strip() or DEFAULT_EDGE_RATE

        errors: list[str] = []
        for engine in self._engine_order():
            if engine == "elevenlabs" and not self.cfg.elevenlabs_api_key:
                continue
            if engine == "gemini_tts" and (not self.cfg.gemini_api_key or google_genai is None):
                continue
            if engine == "fish_audio" and not self.cfg.fish_audio_api_key:
                continue
            if engine == "edge_tts" and edge_tts is None:
                errors.append("edge_tts: package not installed")
                continue
            if engine == "kokoro":
                try:
                    import kokoro_onnx  # noqa: F401
                except ImportError:
                    continue
                mp, vp = self._find_kokoro_assets()
                if not mp or not vp:
                    continue

            eff_pitch = "+0Hz" if engine == "edge_tts" else eff_pitch
            digest = self._cache_key(cleaned, engine, eff_voice, eff_pitch, eff_rate)
            cache_wav = self.cache_dir / f"{digest}.wav"
            cache_words = self.cache_dir / f"{digest}.words.json"

            if _is_valid_pcm16_mono_wav(cache_wav, self.sample_rate):
                if engine not in {"edge_tts", "elevenlabs"} or cache_words.is_file():
                    dur = get_wav_duration_s(cache_wav)
                    word_timings = self._load_cached_words(cache_words)
                    return cache_wav, dur, engine, True, word_timings

            try:
                tmp_wav = self.cache_dir / f"{digest}.tmp.wav"
                word_timings: list[dict[str, float | str]] = []
                if engine == "elevenlabs":
                    _, word_timings = self._synthesize_with_elevenlabs(cleaned, tmp_wav)
                elif engine == "gemini_tts":
                    _, word_timings = self._synthesize_with_gemini_tts(cleaned, eff_voice, tmp_wav)
                elif engine == "fish_audio":
                    _, word_timings = self._synthesize_with_fish_audio(cleaned, tmp_wav)
                elif engine == "edge_tts":
                    _, word_timings = self._synthesize_with_edge_tts(
                        cleaned, eff_voice, "+0Hz", eff_rate, tmp_wav
                    )
                elif engine == "piper":
                    self._synthesize_with_piper(cleaned, tmp_wav)
                elif engine == "kokoro":
                    self._synthesize_with_kokoro(cleaned, tmp_wav)
                else:
                    self._synthesize_with_sapi(cleaned, tmp_wav)

                if not _is_valid_pcm16_mono_wav(tmp_wav, self.sample_rate):
                    tmp_wav.unlink(missing_ok=True)
                    raise RuntimeError(f"Generated WAV failed validation for engine={engine}")

                tmp_wav.replace(cache_wav)
                cache_words.write_text(
                    json.dumps(word_timings, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                dur = get_wav_duration_s(cache_wav)
                self.logger.info(
                    "TTS [%s/%s %s %s] synthesized %.2fs, %d words (%s)",
                    engine,
                    eff_voice if engine == "edge_tts" else engine,
                    eff_pitch if engine == "edge_tts" else "",
                    eff_rate if engine == "edge_tts" else "",
                    dur,
                    len(word_timings),
                    cache_wav.name[:12],
                )
                return cache_wav, dur, engine, False, word_timings
            except Exception as exc:
                self.logger.warning("TTS engine '%s' failed: %s", engine, exc)
                errors.append(f"{engine}: {exc}")

        raise RuntimeError(f"All TTS engines failed. Details: {' | '.join(errors)}")

    def synthesize_text(
        self,
        text: str,
        *,
        voice: str | None = None,
        pitch: str | None = None,
        rate: str | None = None,
    ) -> tuple[Path, float, str, bool]:
        """Backward-compatible wrapper returning (cache_wav_path, duration_s, engine_used, cached)."""
        cache_wav, dur, engine_used, cached, _ = self.synthesize_text_with_timings(
            text, voice=voice, pitch=pitch, rate=rate
        )
        return cache_wav, dur, engine_used, cached

    def synthesize_storyboard(
        self,
        storyboard: Storyboard,
        project_dir: Path,
    ) -> tuple[list[VoiceClip], Path, float]:
        """Synthesize every scene in a storyboard and assemble narration_master.wav.

        Each VoiceClip.word_timings stores **global** timestamps (already offset by clip.start_s).
        """
        audio_dir = project_dir / "audio"
        audio_dir.mkdir(parents=True, exist_ok=True)

        lead_in_s = float(self.voice_cfg.get("lead_in_s", DEFAULT_LEAD_IN_S))
        tail_out_s = float(self.voice_cfg.get("tail_out_s", DEFAULT_TAIL_OUT_S))
        pause_s = self.inter_scene_pause_s
        persona = (storyboard.voice_persona or self.default_persona).strip() or DEFAULT_EDGE_VOICE

        clips: list[VoiceClip] = []
        segments: list[np.ndarray] = [np.zeros(int(round(lead_in_s * self.sample_rate)), dtype=np.float32)]
        cursor_samples = segments[0].size

        ordered_scenes = sorted(storyboard.scenes, key=lambda s: s.index)
        for i, scene in enumerate(ordered_scenes):
            cache_wav, _, engine_used, cached, rel_words = self.synthesize_text_with_timings(
                scene.narration,
                voice=persona,
                pitch=scene.voice_pitch,
                rate=scene.voice_rate,
            )
            scene_wav = audio_dir / f"scene_{scene.index:02d}_{scene.scene_id}.wav"
            shutil.copy2(cache_wav, scene_wav)

            samples, sr = _read_wav_as_float32_mono(scene_wav)
            if sr != self.sample_rate:
                samples = _resample_audio(samples, sr, self.sample_rate)
                _write_float32_mono_wav(scene_wav, samples, self.sample_rate)

            duration_s = samples.size / float(self.sample_rate)
            start_s = cursor_samples / float(self.sample_rate)
            end_s = (cursor_samples + samples.size) / float(self.sample_rate)

            global_words: list[dict[str, float | str]] = [
                {
                    "text": str(w["text"]),
                    "start_s": round(start_s + float(w["start_s"]), 4),
                    "end_s": round(start_s + float(w["end_s"]), 4),
                }
                for w in rel_words
            ]

            clips.append(
                VoiceClip(
                    scene_index=scene.index,
                    scene_id=scene.scene_id,
                    wav_path=str(scene_wav),
                    duration_s=round(duration_s, 4),
                    start_s=round(start_s, 4),
                    end_s=round(end_s, 4),
                    engine_used=engine_used,
                    cached=cached,
                    word_timings=global_words,
                )
            )
            segments.append(samples)
            cursor_samples += samples.size

            if i < len(ordered_scenes) - 1 and pause_s > 0:
                pause_samples = np.zeros(int(round(pause_s * self.sample_rate)), dtype=np.float32)
                segments.append(pause_samples)
                cursor_samples += pause_samples.size

        if tail_out_s > 0:
            tail_samples = np.zeros(int(round(tail_out_s * self.sample_rate)), dtype=np.float32)
            segments.append(tail_samples)
            cursor_samples += tail_samples.size

        master = np.concatenate(segments) if segments else np.zeros(self.sample_rate, dtype=np.float32)
        narration_master = audio_dir / "narration_master.wav"
        _write_float32_mono_wav(narration_master, master, self.sample_rate)

        total_duration_s = get_wav_duration_s(narration_master)
        self.logger.info(
            "Narration master ready: %.2fs (%d scenes, voice=%s, pause=%.2fs, lead=%.2fs, tail=%.2fs)",
            total_duration_s,
            len(clips),
            persona,
            pause_s,
            lead_in_s,
            tail_out_s,
        )
        return clips, narration_master, round(total_duration_s, 4)


def audition_voices(
    cfg: EngineConfig,
    out_dir: Path | None = None,
    sample_text: str = (
        "¡Oye! ¿Alguna vez se te congeló una app en Windows 11, y ni el Administrador de Tareas abría? "
        "Con este truco oculto, la cierras en un segundo."
    ),
) -> list[dict[str, Any]]:
    """Generate short WAV audition samples of all available high-quality online voices."""
    target_dir = out_dir or (cfg.output_dir / "voice_samples")
    target_dir.mkdir(parents=True, exist_ok=True)
    ve = VoiceEngine(cfg)
    avail = ve.available_engines()
    results: list[dict[str, Any]] = []

    jobs: list[tuple[str, str, str]] = []
    if avail.get("elevenlabs"):
        jobs.append(("elevenlabs", cfg.elevenlabs_voice_id, "elevenlabs_multilingual_v2"))
    if avail.get("gemini_tts"):
        jobs.append(("gemini_tts", "Puck", "gemini_tts_puck"))
    if avail.get("fish_audio"):
        jobs.append(("fish_audio", "default", "fish_audio_default"))
    if avail.get("edge_tts"):
        for short, vid in [
            ("edge_andrew_v2", "en-US-AndrewMultilingualNeural"),
            ("edge_brian_v2", "en-US-BrianMultilingualNeural"),
            ("edge_ava_v2", "en-US-AvaMultilingualNeural"),
            ("edge_emma_v2", "en-US-EmmaMultilingualNeural"),
        ]:
            jobs.append(("edge_tts", vid, short))

    for engine, voice_id, label in jobs:
        try:
            ve_tmp = VoiceEngine(cfg)
            ve_tmp.preferred_engine = engine
            cache_wav, dur, used, cached, words = ve_tmp.synthesize_text_with_timings(
                sample_text,
                voice=voice_id,
                pitch="+0Hz",
                rate="+2%",
            )
            dst = target_dir / f"{label}.wav"
            shutil.copy2(cache_wav, dst)
            results.append(
                {
                    "label": label,
                    "engine": used,
                    "voice": voice_id,
                    "path": str(dst),
                    "duration_s": round(dur, 2),
                    "words": len(words),
                    "cached": cached,
                }
            )
        except Exception as exc:
            results.append({"label": label, "engine": engine, "voice": voice_id, "error": str(exc)})
    return results
