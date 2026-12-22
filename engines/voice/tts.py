from __future__ import annotations

import logging
import math
import os
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Any

import numpy as np
from scipy.signal import resample_poly

from core.cache import sha256_json
from core.config import EngineConfig
from core.models import Storyboard, VoiceClip

try:
    from piper_tts import PiperVoice, SynthesisConfig  # type: ignore[import-untyped]
except ImportError:
    try:
        from piper import PiperVoice, SynthesisConfig  # type: ignore[import-untyped]
    except ImportError:
        PiperVoice = None  # type: ignore[assignment]
        SynthesisConfig = None  # type: ignore[assignment]

CACHE_FORMAT_VERSION = "v1_48k_mono_pcm16_trim_m1.5db"
DEFAULT_SAMPLE_RATE = 48000
DEFAULT_LEAD_IN_S = 0.15
DEFAULT_TAIL_OUT_S = 0.55
DEFAULT_TRIM_MARGIN_S = 0.04
DEFAULT_TARGET_PEAK_DBFS = -1.5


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


def _trim_silence(
    samples: np.ndarray,
    sample_rate: int,
    rms_threshold: float = 0.008,
    margin_s: float = DEFAULT_TRIM_MARGIN_S,
) -> np.ndarray:
    """Trim leading/trailing silence using a soft RMS threshold, preserving consonant margin."""
    if samples.size == 0:
        return samples

    frame_len = max(1, int(sample_rate * 0.01))  # 10 ms windows
    n_frames = samples.size // frame_len
    if n_frames == 0:
        return samples

    framed = samples[: n_frames * frame_len].reshape(n_frames, frame_len)
    rms = np.sqrt(np.mean(framed * framed, axis=1))
    peak_rms = float(np.max(rms)) if rms.size else 0.0
    if peak_rms <= 1e-6:
        return samples

    # Adaptive floor so very soft voices aren't trimmed aggressively.
    eff_threshold = min(rms_threshold, max(0.002, peak_rms * 0.06))
    active = np.nonzero(rms >= eff_threshold)[0]
    if active.size == 0:
        return samples

    margin_samples = int(round(margin_s * sample_rate))
    start_idx = max(0, int(active[0]) * frame_len - margin_samples)
    end_idx = min(samples.size, (int(active[-1]) + 1) * frame_len + margin_samples)
    return samples[start_idx:end_idx]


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
    gain = target_linear / peak
    # Avoid excessive gain boosting on near-empty clips.
    gain = min(gain, 12.0)
    return np.clip(samples * gain, -1.0, 1.0).astype(np.float32)


def _soft_fade_edges(samples: np.ndarray, sample_rate: int, fade_ms: float = 8.0) -> np.ndarray:
    fade_len = min(int(sample_rate * fade_ms / 1000.0), samples.size // 4)
    if fade_len <= 1:
        return samples
    out = samples.copy()
    ramp = np.linspace(0.0, 1.0, fade_len, dtype=np.float32)
    out[:fade_len] *= ramp
    out[-fade_len:] *= ramp[::-1]
    return out


class VoiceEngine:
    """Offline Spanish TTS engine (Piper primary, optional Kokoro, Windows SAPI fallback)."""

    def __init__(self, cfg: EngineConfig, logger: logging.Logger | None = None) -> None:
        self.cfg = cfg
        self.logger = logger or logging.getLogger("ntm_engine.voice")
        self.voice_cfg: dict[str, Any] = cfg.raw.get("voice", {})
        self.sample_rate = int(self.voice_cfg.get("sample_rate", DEFAULT_SAMPLE_RATE))
        self.length_scale = float(self.voice_cfg.get("length_scale", 0.94))
        self.inter_scene_pause_s = float(self.voice_cfg.get("inter_scene_pause_s", 0.16))
        self.preferred_engine = str(self.voice_cfg.get("preferred_engine", "piper")).lower()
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

    def _cache_key(self, text: str, engine: str) -> str:
        if engine == "piper":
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
                "model": model_id,
                "length_scale": round(self.length_scale, 4),
                "sample_rate": self.sample_rate,
                "text": " ".join(text.split()),
            }
        )

    def _postprocess_to_wav(self, samples: np.ndarray, src_sr: int, out_wav: Path) -> float:
        trimmed = _trim_silence(samples, src_sr, margin_s=DEFAULT_TRIM_MARGIN_S)
        resampled = _resample_audio(trimmed, src_sr, self.sample_rate)
        normalized = _normalize_peak(resampled, target_dbfs=DEFAULT_TARGET_PEAK_DBFS)
        smoothed = _soft_fade_edges(normalized, self.sample_rate, fade_ms=8.0)
        _write_float32_mono_wav(out_wav, smoothed, self.sample_rate)
        return smoothed.size / float(self.sample_rate)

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
            return self._postprocess_to_wav(samples, sr, out_wav)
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
        return self._postprocess_to_wav(arr, int(sr), out_wav)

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

            # Convert to 48 kHz mono via ffmpeg if available, else read + resample in numpy/scipy.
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
                    return self._postprocess_to_wav(samples, sr, out_wav)

            samples, sr = _read_wav_as_float32_mono(raw_wav_path)
            return self._postprocess_to_wav(samples, sr, out_wav)
        finally:
            txt_path.unlink(missing_ok=True)
            raw_wav_path.unlink(missing_ok=True)

    def _engine_order(self) -> list[str]:
        if self.preferred_engine == "kokoro":
            return ["kokoro", "piper", "sapi"]
        if self.preferred_engine == "sapi":
            return ["sapi", "piper"]
        return ["piper", "kokoro", "sapi"]

    def synthesize_text(self, text: str) -> tuple[Path, float, str, bool]:
        """Synthesize a single text string with SHA-256 WAV caching.

        Returns (cache_wav_path, duration_s, engine_used, cached).
        """
        cleaned = " ".join(text.strip().split())
        if not cleaned:
            raise ValueError("Cannot synthesize empty narration text.")

        errors: list[str] = []
        for engine in self._engine_order():
            if engine == "kokoro":
                try:
                    import kokoro_onnx  # noqa: F401
                except ImportError:
                    continue
                mp, vp = self._find_kokoro_assets()
                if not mp or not vp:
                    continue

            digest = self._cache_key(cleaned, engine)
            cache_wav = self.cache_dir / f"{digest}.wav"
            if _is_valid_pcm16_mono_wav(cache_wav, self.sample_rate):
                dur = get_wav_duration_s(cache_wav)
                return cache_wav, dur, engine, True

            try:
                tmp_wav = self.cache_dir / f"{digest}.tmp.wav"
                if engine == "piper":
                    self._synthesize_with_piper(cleaned, tmp_wav)
                elif engine == "kokoro":
                    self._synthesize_with_kokoro(cleaned, tmp_wav)
                else:
                    self._synthesize_with_sapi(cleaned, tmp_wav)

                if not _is_valid_pcm16_mono_wav(tmp_wav, self.sample_rate):
                    tmp_wav.unlink(missing_ok=True)
                    raise RuntimeError(f"Generated WAV failed validation for engine={engine}")

                tmp_wav.replace(cache_wav)
                dur = get_wav_duration_s(cache_wav)
                self.logger.info("TTS [%s] synthesized %.2fs (%s)", engine, dur, cache_wav.name[:12])
                return cache_wav, dur, engine, False
            except Exception as exc:
                self.logger.warning("TTS engine '%s' failed: %s", engine, exc)
                errors.append(f"{engine}: {exc}")

        raise RuntimeError(f"All TTS engines failed. Details: {' | '.join(errors)}")

    def synthesize_storyboard(
        self,
        storyboard: Storyboard,
        project_dir: Path,
    ) -> tuple[list[VoiceClip], Path, float]:
        """Synthesize every scene in a storyboard and assemble narration_master.wav."""
        audio_dir = project_dir / "audio"
        audio_dir.mkdir(parents=True, exist_ok=True)

        lead_in_s = float(self.voice_cfg.get("lead_in_s", DEFAULT_LEAD_IN_S))
        tail_out_s = float(self.voice_cfg.get("tail_out_s", DEFAULT_TAIL_OUT_S))
        pause_s = self.inter_scene_pause_s

        clips: list[VoiceClip] = []
        segments: list[np.ndarray] = [np.zeros(int(round(lead_in_s * self.sample_rate)), dtype=np.float32)]
        cursor_samples = segments[0].size

        ordered_scenes = sorted(storyboard.scenes, key=lambda s: s.index)
        for i, scene in enumerate(ordered_scenes):
            cache_wav, _, engine_used, cached = self.synthesize_text(scene.narration)
            scene_wav = audio_dir / f"scene_{scene.index:02d}_{scene.scene_id}.wav"
            shutil.copy2(cache_wav, scene_wav)

            samples, sr = _read_wav_as_float32_mono(scene_wav)
            if sr != self.sample_rate:
                samples = _resample_audio(samples, sr, self.sample_rate)
                _write_float32_mono_wav(scene_wav, samples, self.sample_rate)

            duration_s = samples.size / float(self.sample_rate)
            start_s = cursor_samples / float(self.sample_rate)
            end_s = (cursor_samples + samples.size) / float(self.sample_rate)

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
            "Narration master ready: %.2fs (%d scenes, pause=%.2fs, lead=%.2fs, tail=%.2fs)",
            total_duration_s,
            len(clips),
            pause_s,
            lead_in_s,
            tail_out_s,
        )
        return clips, narration_master, round(total_duration_s, 4)
