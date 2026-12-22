from __future__ import annotations

import logging
import subprocess
import wave
from pathlib import Path
from typing import Any

import numpy as np
from scipy.signal import butter, sosfilt

from core.config import EngineConfig
from core.models import AudioMixPlan, Storyboard, VoiceClip

SAMPLE_RATE = 48000


def _write_stereo_pcm16(path: Path, stereo: np.ndarray, sample_rate: int = SAMPLE_RATE) -> None:
    """Write float32 stereo array of shape (N, 2) in [-1, 1] as 16-bit PCM WAV."""
    path.parent.mkdir(parents=True, exist_ok=True)
    clipped = np.clip(stereo, -1.0, 1.0)
    pcm = np.round(clipped * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())


def _read_stereo_float32(path: Path, target_sr: int = SAMPLE_RATE) -> np.ndarray:
    """Read PCM WAV and return float32 stereo array of shape (N, 2)."""
    with wave.open(str(path), "rb") as wf:
        n_channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        sr = wf.getframerate()
        raw = wf.readframes(wf.getnframes())

    if sr != target_sr:
        raise ValueError(f"Expected {target_sr} Hz WAV, got {sr} Hz for {path}")

    if sampwidth == 2:
        data = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    elif sampwidth == 4:
        data = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
    else:
        raise ValueError(f"Unsupported sample width {sampwidth} for {path}")

    if n_channels == 1:
        return np.column_stack([data, data]).astype(np.float32)
    reshaped = data.reshape(-1, n_channels)
    if n_channels >= 2:
        return reshaped[:, :2].astype(np.float32)
    return np.column_stack([reshaped[:, 0], reshaped[:, 0]]).astype(np.float32)


def _is_valid_stereo_wav(path: Path, min_duration_s: float = 0.05) -> bool:
    if not path.is_file() or path.stat().st_size <= 44:
        return False
    try:
        with wave.open(str(path), "rb") as wf:
            dur = wf.getnframes() / float(wf.getframerate()) if wf.getframerate() > 0 else 0.0
            return wf.getnchannels() == 2 and wf.getframerate() == SAMPLE_RATE and dur >= min_duration_s
    except Exception:
        return False


def _midi_to_hz(midi_note: float) -> float:
    return 440.0 * (2.0 ** ((midi_note - 69.0) / 12.0))


def _lowpass(sig: np.ndarray, cutoff_hz: float, order: int = 3, sr: int = SAMPLE_RATE) -> np.ndarray:
    nyq = 0.5 * sr
    norm = min(0.95, max(0.001, cutoff_hz / nyq))
    sos = butter(order, norm, btype="low", output="sos")
    return sosfilt(sos, sig, axis=0)


def _bandpass(sig: np.ndarray, low_hz: float, high_hz: float, order: int = 2, sr: int = SAMPLE_RATE) -> np.ndarray:
    nyq = 0.5 * sr
    lo = max(0.001, min(0.92, low_hz / nyq))
    hi = max(lo + 0.005, min(0.96, high_hz / nyq))
    sos = butter(order, [lo, hi], btype="band", output="sos")
    return sosfilt(sos, sig, axis=0)


def _highpass(sig: np.ndarray, cutoff_hz: float, order: int = 2, sr: int = SAMPLE_RATE) -> np.ndarray:
    nyq = 0.5 * sr
    norm = min(0.95, max(0.001, cutoff_hz / nyq))
    sos = butter(order, norm, btype="high", output="sos")
    return sosfilt(sos, sig, axis=0)


def generate_minimal_tech_music(out_path: Path, sr: int = SAMPLE_RATE) -> Path:
    """Generate a seamless 40s stereo ambient minimal dark-tech loop at 96 BPM.

    Progression: Am7 - Fmaj7 - Cmaj7 - G6 (4 bars each = 16 bars = 40.0 s exact).
    """
    bpm = 96.0
    beat_s = 60.0 / bpm          # 0.625 s
    bar_s = 4.0 * beat_s         # 2.500 s
    bars_per_chord = 4
    chords = [
        # (bass_midi, pad_midis, arp_midis)
        (45, [57, 60, 64, 67], [69, 72, 76, 79, 76, 72]),  # Am7
        (41, [53, 57, 60, 64], [65, 69, 72, 76, 72, 69]),  # Fmaj7
        (48, [55, 60, 64, 71], [67, 72, 76, 79, 76, 72]),  # Cmaj7
        (43, [55, 59, 62, 64], [67, 71, 74, 76, 74, 71]),  # G6
    ]
    total_s = len(chords) * bars_per_chord * bar_s  # 40.0 s exact
    n_samples = int(round(total_s * sr))

    pad = np.zeros((n_samples, 2), dtype=np.float64)
    bass = np.zeros((n_samples, 2), dtype=np.float64)
    arp = np.zeros((n_samples, 2), dtype=np.float64)
    pulse = np.zeros((n_samples, 2), dtype=np.float64)

    chord_len_samples = int(round(bars_per_chord * bar_s * sr))
    t_chord = np.arange(chord_len_samples, dtype=np.float64) / sr

    # Smooth crossfade-friendly envelope per chord segment
    fade_s = 0.85
    fade_n = int(round(fade_s * sr))
    env = np.ones(chord_len_samples, dtype=np.float64)
    env[:fade_n] = 0.5 * (1.0 - np.cos(np.pi * np.linspace(0.0, 1.0, fade_n)))
    env[-fade_n:] = 0.5 * (1.0 + np.cos(np.pi * np.linspace(0.0, 1.0, fade_n)))

    # Subtle rhythmic swell on pad (quarter-bar breath)
    swell = 0.88 + 0.12 * np.sin(2.0 * np.pi * t_chord / (bar_s * 2.0) - np.pi / 2.0)

    # Overlap chords slightly for seamless transitions (wrap around at loop boundary).
    for c_idx, (bass_midi, pad_midis, arp_midis) in enumerate(chords):
        start_s = c_idx * bars_per_chord * bar_s
        start_i = int(round(start_s * sr))

        # Warm detuned ambient pad (sine + soft 2nd harmonic)
        chord_l = np.zeros(chord_len_samples, dtype=np.float64)
        chord_r = np.zeros(chord_len_samples, dtype=np.float64)
        for v_idx, midi in enumerate(pad_midis):
            freq = _midi_to_hz(midi)
            detune = 0.0022 * ((v_idx % 2) * 2 - 1)
            f_l = freq * (1.0 - detune)
            f_r = freq * (1.0 + detune)
            phase = v_idx * 0.7
            w_l = np.sin(2.0 * np.pi * f_l * t_chord + phase) + 0.18 * np.sin(2.0 * np.pi * f_l * 2.0 * t_chord + phase)
            w_r = np.sin(2.0 * np.pi * f_r * t_chord + phase) + 0.18 * np.sin(2.0 * np.pi * f_r * 2.0 * t_chord + phase)
            # Slow stereo drift
            pan = 0.35 + 0.30 * (v_idx / max(1, len(pad_midis) - 1))
            chord_l += w_l * (1.0 - 0.35 * pan)
            chord_r += w_r * (0.65 + 0.35 * pan)

        chord_seg = np.column_stack([chord_l, chord_r]) * (0.055 * (env * swell)[:, None])
        end_i = start_i + chord_len_samples
        pad[start_i:end_i] += chord_seg

        # Warm sub bass (fundamental + gentle octave)
        b_freq = _midi_to_hz(bass_midi)
        b_wave = np.sin(2.0 * np.pi * b_freq * t_chord) + 0.14 * np.sin(2.0 * np.pi * b_freq * 2.0 * t_chord)
        b_seg = b_wave * env * 0.14
        bass[start_i:end_i, 0] += b_seg
        bass[start_i:end_i, 1] += b_seg

        # Subtle stereo arpeggio (eighth-note gentle plucked bell)
        step_s = beat_s * 0.5
        steps = int(round((bars_per_chord * bar_s) / step_s))
        note_dur_s = 0.55
        note_n = int(round(note_dur_s * sr))
        t_note = np.arange(note_n, dtype=np.float64) / sr
        note_env = (1.0 - np.exp(-t_note * 140.0)) * np.exp(-t_note * 7.5)

        for s_idx in range(steps):
            # Leave occasional space for musical breathing
            if s_idx % 8 in (3, 7):
                continue
            n_start = start_i + int(round(s_idx * step_s * sr))
            midi = arp_midis[s_idx % len(arp_midis)]
            freq = _midi_to_hz(midi)
            tone = (
                np.sin(2.0 * np.pi * freq * t_note)
                + 0.16 * np.sin(2.0 * np.pi * freq * 2.0 * t_note) * np.exp(-t_note * 10.0)
            ) * note_env * (0.036 if s_idx % 2 == 0 else 0.024)

            # Ping-pong stereo spread
            pan = 0.25 if s_idx % 2 == 0 else 0.75
            gain_l = np.sqrt(1.0 - pan)
            gain_r = np.sqrt(pan)

            idxs = (n_start + np.arange(note_n)) % n_samples
            arp[idxs, 0] += tone * gain_l
            arp[idxs, 1] += tone * gain_r

    # Soft sub pulse (~96 BPM on every beat, slightly accented on beat 1)
    total_beats = int(round(total_s / beat_s))
    kick_n = int(round(0.28 * sr))
    t_kick = np.arange(kick_n, dtype=np.float64) / sr
    for b_idx in range(total_beats):
        k_start = int(round(b_idx * beat_s * sr))
        is_downbeat = (b_idx % 4 == 0)
        pitch_sweep = 48.0 + (46.0 if is_downbeat else 32.0) * np.exp(-t_kick * 28.0)
        phase = 2.0 * np.pi * np.cumsum(pitch_sweep) / sr
        k_env = (1.0 - np.exp(-t_kick * 220.0)) * np.exp(-t_kick * 13.0)
        k_amp = 0.15 if is_downbeat else 0.085
        kick = np.sin(phase) * k_env * k_amp
        idxs = (k_start + np.arange(kick_n)) % n_samples
        pulse[idxs, 0] += kick
        pulse[idxs, 1] += kick

    # Apply subtle stereo delay echo on arpeggio (dotted eighth feel = 0.46875s)
    delay_n = int(round(beat_s * 0.75 * sr))
    arp_wet = np.zeros_like(arp)
    arp_wet[:, 0] = np.roll(arp[:, 1], delay_n) * 0.36
    arp_wet[:, 1] = np.roll(arp[:, 0], delay_n) * 0.36
    arp = arp + arp_wet

    # Gentle filtering for warm, non-fatiguing minimal tech sound
    pad_f = _lowpass(pad, cutoff_hz=1100.0, order=3, sr=sr)
    bass_f = _lowpass(bass, cutoff_hz=220.0, order=2, sr=sr)
    arp_f = _lowpass(arp, cutoff_hz=2800.0, order=2, sr=sr)
    pulse_f = _lowpass(pulse, cutoff_hz=160.0, order=2, sr=sr)

    mix = pad_f + bass_f + arp_f + pulse_f
    mix = _highpass(mix, cutoff_hz=32.0, order=2, sr=sr)

    # Normalize gently to ~ -3 dBFS peak so mixer volume_db is predictable.
    peak = float(np.max(np.abs(mix)))
    if peak > 1e-6:
        mix = mix * (0.707 / peak)

    _write_stereo_pcm16(out_path, mix.astype(np.float32), sr)
    return out_path


def generate_sfx_whoosh(out_path: Path, sr: int = SAMPLE_RATE) -> Path:
    """Filtered noise frequency sweep (~0.28s)."""
    dur_s = 0.28
    n = int(round(dur_s * sr))
    t = np.arange(n, dtype=np.float64) / sr
    rng = np.random.default_rng(42)

    noise_l = rng.standard_normal(n)
    noise_r = rng.standard_normal(n)
    # Crossfaded multi-band sweep (low -> mid -> high -> mid)
    band_lo = _bandpass(np.column_stack([noise_l, noise_r]), 260.0, 900.0, order=2, sr=sr)
    band_mid = _bandpass(np.column_stack([noise_l, noise_r]), 800.0, 2200.0, order=2, sr=sr)
    band_hi = _bandpass(np.column_stack([noise_l, noise_r]), 1700.0, 4200.0, order=2, sr=sr)

    pos = t / dur_s
    w_lo = np.clip(1.0 - np.abs(pos - 0.15) * 3.0, 0.0, 1.0)
    w_mid = np.clip(1.0 - np.abs(pos - 0.50) * 2.6, 0.0, 1.0)
    w_hi = np.clip(1.0 - np.abs(pos - 0.72) * 3.0, 0.0, 1.0)

    # Slight left-to-right stereo movement
    pan_l = np.sqrt(1.0 - (0.25 + 0.5 * pos))
    pan_r = np.sqrt(0.25 + 0.5 * pos)

    swept = band_lo * w_lo[:, None] + band_mid * w_mid[:, None] * 1.15 + band_hi * w_hi[:, None] * 0.75
    env = np.sin(np.pi * pos) ** 1.6
    out = swept * env[:, None]
    out[:, 0] *= pan_l
    out[:, 1] *= pan_r

    peak = float(np.max(np.abs(out)))
    if peak > 1e-6:
        out *= 0.80 / peak
    _write_stereo_pcm16(out_path, out.astype(np.float32), sr)
    return out_path


def generate_sfx_pop(out_path: Path, sr: int = SAMPLE_RATE) -> Path:
    """Soft crisp tonal blip (~0.10s)."""
    dur_s = 0.10
    n = int(round(dur_s * sr))
    t = np.arange(n, dtype=np.float64) / sr
    freq = 250.0 + 390.0 * np.exp(-t * 58.0)
    phase = 2.0 * np.pi * np.cumsum(freq) / sr
    body = np.sin(phase) + 0.22 * np.sin(2.0 * phase) * np.exp(-t * 60.0)
    env = (1.0 - np.exp(-t * 900.0)) * np.exp(-t * 42.0)
    sig = _lowpass(body * env, cutoff_hz=3200.0, order=2, sr=sr)
    stereo = np.column_stack([sig, sig])
    peak = float(np.max(np.abs(stereo)))
    if peak > 1e-6:
        stereo *= 0.78 / peak
    _write_stereo_pcm16(out_path, stereo.astype(np.float32), sr)
    return out_path


def generate_sfx_riser(out_path: Path, sr: int = SAMPLE_RATE) -> Path:
    """Subtle ascending sweep (~0.55s)."""
    dur_s = 0.55
    n = int(round(dur_s * sr))
    t = np.arange(n, dtype=np.float64) / sr
    pos = t / dur_s

    rng = np.random.default_rng(108)
    noise = np.column_stack([rng.standard_normal(n), rng.standard_normal(n)])
    n_lo = _bandpass(noise, 300.0, 1200.0, order=2, sr=sr)
    n_hi = _bandpass(noise, 1400.0, 4800.0, order=2, sr=sr)
    noise_sweep = n_lo * (1.0 - pos)[:, None] + n_hi * pos[:, None]

    f_sweep = 160.0 * (4.0 ** pos)  # 160 Hz -> 640 Hz
    phase = 2.0 * np.pi * np.cumsum(f_sweep) / sr
    tone = np.sin(phase) + 0.3 * np.sin(phase * 1.5)
    tone_stereo = np.column_stack([tone, np.sin(phase + 0.25) + 0.3 * np.sin(phase * 1.5)])

    # Smooth rise with soft tail fade-out (no click at end)
    attack = np.clip(pos / 0.88, 0.0, 1.0) ** 2.2
    release = np.clip((1.0 - pos) / 0.12, 0.0, 1.0)
    env = attack * np.minimum(1.0, release)

    out = (noise_sweep * 0.45 + tone_stereo * 0.28) * env[:, None]
    out = _lowpass(out, cutoff_hz=5200.0, order=2, sr=sr)
    peak = float(np.max(np.abs(out)))
    if peak > 1e-6:
        out *= 0.72 / peak
    _write_stereo_pcm16(out_path, out.astype(np.float32), sr)
    return out_path


def generate_sfx_chime(out_path: Path, sr: int = SAMPLE_RATE) -> Path:
    """Clean short closing/CTA chord (~0.60s)."""
    dur_s = 0.60
    n = int(round(dur_s * sr))
    notes = [
        (523.25, 0.00, 0.34, 0.38),  # C5
        (659.25, 0.03, 0.30, 0.50),  # E5
        (783.99, 0.06, 0.28, 0.62),  # G5
        (1046.50, 0.09, 0.20, 0.55), # C6
    ]
    out = np.zeros((n, 2), dtype=np.float64)
    for freq, delay_s, amp, pan in notes:
        start_i = int(round(delay_s * sr))
        rem = n - start_i
        if rem <= 0:
            continue
        t = np.arange(rem, dtype=np.float64) / sr
        env = (1.0 - np.exp(-t * 220.0)) * np.exp(-t * 6.0)
        tone = (
            np.sin(2.0 * np.pi * freq * t)
            + 0.20 * np.sin(2.0 * np.pi * freq * 2.0 * t) * np.exp(-t * 9.0)
        ) * env * amp
        out[start_i:, 0] += tone * np.sqrt(1.0 - pan)
        out[start_i:, 1] += tone * np.sqrt(pan)

    # Smooth tail fade-out last 30 ms
    fade_n = min(int(0.03 * sr), n)
    out[-fade_n:] *= np.linspace(1.0, 0.0, fade_n)[:, None]

    peak = float(np.max(np.abs(out)))
    if peak > 1e-6:
        out *= 0.78 / peak
    _write_stereo_pcm16(out_path, out.astype(np.float32), sr)
    return out_path


class AudioMixer:
    """Procedural royalty-free music/SFX generator and FFmpeg ducked master mixer."""

    def __init__(self, cfg: EngineConfig, logger: logging.Logger | None = None) -> None:
        self.cfg = cfg
        self.logger = logger or logging.getLogger("ntm_engine.audio")
        self.audio_cfg: dict[str, Any] = cfg.raw.get("audio", {})
        self.music_volume_db = float(self.audio_cfg.get("music_volume_db", -16.0))
        self.sfx_volume_db = float(self.audio_cfg.get("sfx_volume_db", -10.0))
        self.loudnorm_i = float(self.audio_cfg.get("loudnorm_i", -14.0))
        self.loudnorm_tp = float(self.audio_cfg.get("loudnorm_tp", -1.5))
        self.loudnorm_lra = float(self.audio_cfg.get("loudnorm_lra", 11.0))

    def ensure_audio_assets(self) -> tuple[Path, dict[str, Path]]:
        music_path = self.cfg.audio_assets_dir / "music_minimal_tech.wav"
        sfx_dir = self.cfg.audio_assets_dir / "sfx"
        sfx_dir.mkdir(parents=True, exist_ok=True)

        if not _is_valid_stereo_wav(music_path, min_duration_s=20.0):
            self.logger.info("Generating procedural background music: %s", music_path.name)
            generate_minimal_tech_music(music_path)

        generators = {
            "whoosh": generate_sfx_whoosh,
            "pop": generate_sfx_pop,
            "riser": generate_sfx_riser,
            "chime": generate_sfx_chime,
        }
        sfx_paths: dict[str, Path] = {}
        for name, gen_fn in generators.items():
            p = sfx_dir / f"{name}.wav"
            if not _is_valid_stereo_wav(p, min_duration_s=0.05):
                self.logger.info("Generating procedural SFX: %s", p.name)
                gen_fn(p)
            sfx_paths[name] = p

        return music_path, sfx_paths

    def _build_sfx_track(
        self,
        storyboard: Storyboard,
        voice_clips: list[VoiceClip],
        sfx_paths: dict[str, Path],
        total_duration_s: float,
        out_path: Path,
    ) -> list[dict[str, Any]]:
        n_total = max(1, int(round(total_duration_s * SAMPLE_RATE)))
        buffer = np.zeros((n_total, 2), dtype=np.float32)
        sfx_gain = float(10.0 ** (self.sfx_volume_db / 20.0))

        clip_by_index = {c.scene_index: c for c in voice_clips}
        clip_by_id = {c.scene_id: c for c in voice_clips}
        loaded_sfx: dict[str, np.ndarray] = {}
        sfx_events: list[dict[str, Any]] = []

        for scene in sorted(storyboard.scenes, key=lambda s: s.index):
            sfx_name = scene.sfx
            if sfx_name == "none" or sfx_name not in sfx_paths:
                continue
            clip = clip_by_index.get(scene.index) or clip_by_id.get(scene.scene_id)
            if clip is None:
                continue

            if sfx_name not in loaded_sfx:
                loaded_sfx[sfx_name] = _read_stereo_float32(sfx_paths[sfx_name], target_sr=SAMPLE_RATE)
            sfx_data = loaded_sfx[sfx_name]

            start_s = max(0.0, clip.start_s)
            start_idx = int(round(start_s * SAMPLE_RATE))
            if start_idx >= n_total:
                continue
            end_idx = min(n_total, start_idx + sfx_data.shape[0])
            copy_len = end_idx - start_idx
            if copy_len <= 0:
                continue

            buffer[start_idx:end_idx] += sfx_data[:copy_len] * sfx_gain
            sfx_events.append(
                {
                    "scene_index": scene.index,
                    "scene_id": scene.scene_id,
                    "sfx": sfx_name,
                    "start_s": round(start_s, 4),
                    "duration_s": round(copy_len / float(SAMPLE_RATE), 4),
                    "path": str(sfx_paths[sfx_name]),
                }
            )

        peak = float(np.max(np.abs(buffer)))
        if peak > 0.98:
            buffer *= 0.98 / peak

        _write_stereo_pcm16(out_path, buffer, SAMPLE_RATE)
        return sfx_events

    def mix_master_audio(
        self,
        storyboard: Storyboard,
        voice_clips: list[VoiceClip],
        narration_wav: Path,
        total_duration_s: float,
        project_dir: Path,
    ) -> AudioMixPlan:
        """Mix narration + ducked minimal-tech music + frame-accurate SFX via FFmpeg."""
        audio_dir = project_dir / "audio"
        audio_dir.mkdir(parents=True, exist_ok=True)

        music_path, sfx_paths = self.ensure_audio_assets()
        sfx_track_wav = audio_dir / "sfx_track.wav"
        mixed_wav = audio_dir / "master_mix.wav"

        dur = max(0.5, float(total_duration_s))
        sfx_events = self._build_sfx_track(storyboard, voice_clips, sfx_paths, dur, sfx_track_wav)

        fade_in_d = min(0.6, dur * 0.25)
        fade_out_d = min(1.2, dur * 0.35)
        fade_out_st = max(0.0, dur - fade_out_d)

        filter_complex = (
            f"[0:a]aformat=sample_fmts=fltp:sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
            f"apad=whole_dur={dur:.4f},atrim=0:{dur:.4f},asetpts=PTS-STARTPTS,"
            f"asplit=2[vo_mix][vo_sc];"
            f"[1:a]aformat=sample_fmts=fltp:sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
            f"atrim=0:{dur:.4f},asetpts=PTS-STARTPTS,"
            f"afade=t=in:st=0:d={fade_in_d:.3f},"
            f"afade=t=out:st={fade_out_st:.3f}:d={fade_out_d:.3f},"
            f"volume={self.music_volume_db:.2f}dB[music_lvl];"
            f"[music_lvl][vo_sc]sidechaincompress=threshold=0.025:ratio=6:attack=40:release=320:makeup=1[music_ducked];"
            f"[2:a]aformat=sample_fmts=fltp:sample_rates={SAMPLE_RATE}:channel_layouts=stereo,"
            f"apad=whole_dur={dur:.4f},atrim=0:{dur:.4f},asetpts=PTS-STARTPTS[sfx_bus];"
            f"[vo_mix][music_ducked][sfx_bus]amix=inputs=3:duration=first:normalize=0:dropout_transition=0,"
            f"loudnorm=I={self.loudnorm_i:.1f}:TP={self.loudnorm_tp:.1f}:LRA={self.loudnorm_lra:.1f},"
            f"aresample={SAMPLE_RATE}[out]"
        )

        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(narration_wav),
            "-stream_loop",
            "-1",
            "-i",
            str(music_path),
            "-i",
            str(sfx_track_wav),
            "-filter_complex",
            filter_complex,
            "-map",
            "[out]",
            "-t",
            f"{dur:.4f}",
            "-ar",
            str(SAMPLE_RATE),
            "-ac",
            "2",
            "-c:a",
            "pcm_s16le",
            str(mixed_wav),
        ]

        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg audio mix failed ({proc.returncode}): {proc.stderr.strip()}")

        self.logger.info(
            "Master mix ready: %s (%.2fs, %d SFX events, music=%.1fdB, loudnorm=%.1f LUFS)",
            mixed_wav.name,
            dur,
            len(sfx_events),
            self.music_volume_db,
            self.loudnorm_i,
        )

        return AudioMixPlan(
            narration_wav=str(narration_wav),
            music_wav=str(music_path),
            mixed_wav=str(mixed_wav),
            total_duration_s=round(dur, 4),
            sfx_events=sfx_events,
        )
