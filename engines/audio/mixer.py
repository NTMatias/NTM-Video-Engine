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
VALID_MUSIC_MOODS = ("minimal_tech", "upbeat_synth", "clean_lofi")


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
    """Seamless 40s stereo ambient minimal dark-tech loop at 96 BPM.

    Progression: Am7 - Fmaj7 - Cmaj7 - G6 (4 bars each = 16 bars = 40.0 s exact).
    """
    bpm = 96.0
    beat_s = 60.0 / bpm
    bar_s = 4.0 * beat_s
    bars_per_chord = 4
    chords = [
        (45, [57, 60, 64, 67], [69, 72, 76, 79, 76, 72]),  # Am7
        (41, [53, 57, 60, 64], [65, 69, 72, 76, 72, 69]),  # Fmaj7
        (48, [55, 60, 64, 71], [67, 72, 76, 79, 76, 72]),  # Cmaj7
        (43, [55, 59, 62, 64], [67, 71, 74, 76, 74, 71]),  # G6
    ]
    total_s = len(chords) * bars_per_chord * bar_s
    n_samples = int(round(total_s * sr))

    pad = np.zeros((n_samples, 2), dtype=np.float64)
    bass = np.zeros((n_samples, 2), dtype=np.float64)
    arp = np.zeros((n_samples, 2), dtype=np.float64)
    pulse = np.zeros((n_samples, 2), dtype=np.float64)

    chord_len_samples = int(round(bars_per_chord * bar_s * sr))
    t_chord = np.arange(chord_len_samples, dtype=np.float64) / sr

    fade_n = int(round(0.85 * sr))
    env = np.ones(chord_len_samples, dtype=np.float64)
    env[:fade_n] = 0.5 * (1.0 - np.cos(np.pi * np.linspace(0.0, 1.0, fade_n)))
    env[-fade_n:] = 0.5 * (1.0 + np.cos(np.pi * np.linspace(0.0, 1.0, fade_n)))
    swell = 0.88 + 0.12 * np.sin(2.0 * np.pi * t_chord / (bar_s * 2.0) - np.pi / 2.0)

    for c_idx, (bass_midi, pad_midis, arp_midis) in enumerate(chords):
        start_i = int(round(c_idx * bars_per_chord * bar_s * sr))
        end_i = start_i + chord_len_samples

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
            pan = 0.35 + 0.30 * (v_idx / max(1, len(pad_midis) - 1))
            chord_l += w_l * (1.0 - 0.35 * pan)
            chord_r += w_r * (0.65 + 0.35 * pan)

        pad[start_i:end_i] += np.column_stack([chord_l, chord_r]) * (0.055 * (env * swell)[:, None])

        b_freq = _midi_to_hz(bass_midi)
        b_seg = (np.sin(2.0 * np.pi * b_freq * t_chord) + 0.14 * np.sin(2.0 * np.pi * b_freq * 2.0 * t_chord)) * env * 0.14
        bass[start_i:end_i, 0] += b_seg
        bass[start_i:end_i, 1] += b_seg

        step_s = beat_s * 0.5
        steps = int(round((bars_per_chord * bar_s) / step_s))
        note_n = int(round(0.55 * sr))
        t_note = np.arange(note_n, dtype=np.float64) / sr
        note_env = (1.0 - np.exp(-t_note * 140.0)) * np.exp(-t_note * 7.5)

        for s_idx in range(steps):
            if s_idx % 8 in (3, 7):
                continue
            n_start = start_i + int(round(s_idx * step_s * sr))
            freq = _midi_to_hz(arp_midis[s_idx % len(arp_midis)])
            tone = (
                np.sin(2.0 * np.pi * freq * t_note)
                + 0.16 * np.sin(2.0 * np.pi * freq * 2.0 * t_note) * np.exp(-t_note * 10.0)
            ) * note_env * (0.036 if s_idx % 2 == 0 else 0.024)
            pan = 0.25 if s_idx % 2 == 0 else 0.75
            idxs = (n_start + np.arange(note_n)) % n_samples
            arp[idxs, 0] += tone * np.sqrt(1.0 - pan)
            arp[idxs, 1] += tone * np.sqrt(pan)

    total_beats = int(round(total_s / beat_s))
    kick_n = int(round(0.28 * sr))
    t_kick = np.arange(kick_n, dtype=np.float64) / sr
    for b_idx in range(total_beats):
        k_start = int(round(b_idx * beat_s * sr))
        is_downbeat = (b_idx % 4 == 0)
        pitch_sweep = 48.0 + (46.0 if is_downbeat else 32.0) * np.exp(-t_kick * 28.0)
        phase = 2.0 * np.pi * np.cumsum(pitch_sweep) / sr
        k_env = (1.0 - np.exp(-t_kick * 220.0)) * np.exp(-t_kick * 13.0)
        kick = np.sin(phase) * k_env * (0.15 if is_downbeat else 0.085)
        idxs = (k_start + np.arange(kick_n)) % n_samples
        pulse[idxs, 0] += kick
        pulse[idxs, 1] += kick

    delay_n = int(round(beat_s * 0.75 * sr))
    arp_wet = np.zeros_like(arp)
    arp_wet[:, 0] = np.roll(arp[:, 1], delay_n) * 0.36
    arp_wet[:, 1] = np.roll(arp[:, 0], delay_n) * 0.36
    arp = arp + arp_wet

    mix = (
        _lowpass(pad, cutoff_hz=1100.0, order=3, sr=sr)
        + _lowpass(bass, cutoff_hz=220.0, order=2, sr=sr)
        + _lowpass(arp, cutoff_hz=2800.0, order=2, sr=sr)
        + _lowpass(pulse, cutoff_hz=160.0, order=2, sr=sr)
    )
    mix = _highpass(mix, cutoff_hz=32.0, order=2, sr=sr)

    peak = float(np.max(np.abs(mix)))
    if peak > 1e-6:
        mix *= 0.707 / peak

    _write_stereo_pcm16(out_path, mix.astype(np.float32), sr)
    return out_path


def generate_upbeat_synth_music(out_path: Path, sr: int = SAMPLE_RATE) -> Path:
    """Seamless energetic synth loop at 116 BPM with groovy bass, bright plucks and soft hi-hat.

    Progression: Em - C - G - D (4 bars each = 16 bars ≈ 33.10 s exact).
    """
    bpm = 116.0
    beat_s = 60.0 / bpm
    bar_s = 4.0 * beat_s
    bars_per_chord = 4
    chords = [
        # (bass_midi, pad_midis, pluck_midis)
        (40, [52, 59, 64, 67], [64, 67, 71, 76, 71, 67, 74, 71]),  # Em
        (36, [48, 55, 60, 64], [60, 64, 67, 72, 67, 64, 71, 67]),  # C
        (43, [55, 59, 62, 67], [67, 71, 74, 79, 74, 71, 76, 74]),  # G
        (38, [50, 57, 62, 66], [62, 66, 69, 74, 69, 66, 71, 69]),  # D
    ]
    total_s = len(chords) * bars_per_chord * bar_s
    n_samples = int(round(total_s * sr))

    pad = np.zeros((n_samples, 2), dtype=np.float64)
    bass = np.zeros((n_samples, 2), dtype=np.float64)
    pluck = np.zeros((n_samples, 2), dtype=np.float64)
    drums = np.zeros((n_samples, 2), dtype=np.float64)
    hihat = np.zeros((n_samples, 2), dtype=np.float64)

    chord_len_samples = int(round(bars_per_chord * bar_s * sr))
    t_chord = np.arange(chord_len_samples, dtype=np.float64) / sr

    fade_n = int(round(0.30 * sr))
    env = np.ones(chord_len_samples, dtype=np.float64)
    env[:fade_n] = 0.5 * (1.0 - np.cos(np.pi * np.linspace(0.0, 1.0, fade_n)))
    env[-fade_n:] = 0.5 * (1.0 + np.cos(np.pi * np.linspace(0.0, 1.0, fade_n)))
    # Sidechain-like rhythmic pump synced to quarter notes
    pump = 0.68 + 0.32 * (1.0 - np.exp(-((t_chord % beat_s) / beat_s) * 4.5))

    eighth_s = beat_s * 0.5
    sixteenth_s = beat_s * 0.25

    for c_idx, (bass_midi, pad_midis, pluck_midis) in enumerate(chords):
        start_i = int(round(c_idx * bars_per_chord * bar_s * sr))
        end_i = min(n_samples, start_i + chord_len_samples)
        seg_n = end_i - start_i

        # Airy bright synth pad
        chord_l = np.zeros(seg_n, dtype=np.float64)
        chord_r = np.zeros(seg_n, dtype=np.float64)
        t_seg = t_chord[:seg_n]
        for v_idx, midi in enumerate(pad_midis):
            freq = _midi_to_hz(midi)
            detune = 0.0032 * ((v_idx % 2) * 2 - 1)
            phase = v_idx * 0.9
            w_l = np.sin(2.0 * np.pi * freq * (1.0 - detune) * t_seg + phase) + 0.25 * np.sin(2.0 * np.pi * freq * 2.0 * t_seg)
            w_r = np.sin(2.0 * np.pi * freq * (1.0 + detune) * t_seg + phase) + 0.25 * np.sin(2.0 * np.pi * freq * 2.0 * t_seg)
            chord_l += w_l
            chord_r += w_r
        pad[start_i:end_i] += np.column_stack([chord_l, chord_r]) * (0.036 * (env[:seg_n] * pump[:seg_n])[:, None])

        # Groovy syncopated bass (octave bounce pattern)
        bass_pattern = [0, 0, 12, 0, 0, 12, 0, 7]  # semitone offsets on 8th notes
        b_steps = int(round((bars_per_chord * bar_s) / eighth_s))
        b_note_n = int(round(eighth_s * 0.88 * sr))
        t_b = np.arange(b_note_n, dtype=np.float64) / sr
        b_env = (1.0 - np.exp(-t_b * 260.0)) * np.exp(-t_b * 8.0)

        for step in range(b_steps):
            if step % 8 == 3:
                continue  # pocket rest for groove
            semi = bass_pattern[step % len(bass_pattern)]
            bf = _midi_to_hz(bass_midi + semi)
            # Warm analog-like bass (fundamental + 2nd + soft 3rd harmonic)
            bw = (
                np.sin(2.0 * np.pi * bf * t_b)
                + 0.42 * np.sin(2.0 * np.pi * bf * 2.0 * t_b)
                + 0.14 * np.sin(2.0 * np.pi * bf * 3.0 * t_b)
            ) * b_env * (0.135 if semi == 0 else 0.088)
            b_start = start_i + int(round(step * eighth_s * sr))
            idxs = (b_start + np.arange(b_note_n)) % n_samples
            bass[idxs, 0] += bw
            bass[idxs, 1] += bw

        # Bright synth plucks / arpeggio on energetic 16th/8th groove
        p_steps = int(round((bars_per_chord * bar_s) / sixteenth_s))
        p_note_n = int(round(0.26 * sr))
        t_p = np.arange(p_note_n, dtype=np.float64) / sr
        p_env = (1.0 - np.exp(-t_p * 420.0)) * np.exp(-t_p * 14.5)
        active_mask = (0, 2, 3, 6, 8, 10, 11, 14)

        for step in range(p_steps):
            if step % 16 not in active_mask:
                continue
            midi = pluck_midis[(step // 2) % len(pluck_midis)]
            pf = _midi_to_hz(midi)
            tone = (
                np.sin(2.0 * np.pi * pf * t_p)
                + 0.35 * np.sin(2.0 * np.pi * pf * 2.0 * t_p) * np.exp(-t_p * 16.0)
                + 0.14 * np.sin(2.0 * np.pi * pf * 3.0 * t_p) * np.exp(-t_p * 24.0)
            ) * p_env * (0.068 if step % 4 == 0 else 0.046)
            pan = 0.22 if (step % 2 == 0) else 0.78
            p_start = start_i + int(round(step * sixteenth_s * sr))
            idxs = (p_start + np.arange(p_note_n)) % n_samples
            pluck[idxs, 0] += tone * np.sqrt(1.0 - pan)
            pluck[idxs, 1] += tone * np.sqrt(pan)

    # Punchy soft kick on every beat + crisp gentle offbeat clap/snap on 2 & 4
    total_beats = int(round(total_s / beat_s))
    kick_n = int(round(0.24 * sr))
    t_kick = np.arange(kick_n, dtype=np.float64) / sr
    rng = np.random.default_rng(116)

    for b_idx in range(total_beats):
        k_start = int(round(b_idx * beat_s * sr))
        pitch_sweep = 52.0 + 78.0 * np.exp(-t_kick * 36.0)
        phase = 2.0 * np.pi * np.cumsum(pitch_sweep) / sr
        k_env = (1.0 - np.exp(-t_kick * 320.0)) * np.exp(-t_kick * 16.0)
        kick = np.sin(phase) * k_env * (0.19 if b_idx % 4 == 0 else 0.15)
        idxs = (k_start + np.arange(kick_n)) % n_samples
        drums[idxs, 0] += kick
        drums[idxs, 1] += kick

        if b_idx % 2 == 1:
            sn_n = int(round(0.11 * sr))
            t_sn = np.arange(sn_n, dtype=np.float64) / sr
            sn_noise = rng.standard_normal((sn_n, 2))
            sn_env = (1.0 - np.exp(-t_sn * 500.0)) * np.exp(-t_sn * 36.0)
            sn_idxs = (k_start + np.arange(sn_n)) % n_samples
            drums[sn_idxs] += sn_noise * (sn_env * 0.042)[:, None]

    # Soft filtered hi-hat on 8th notes (accented on offbeats)
    total_eighths = int(round(total_s / eighth_s))
    hat_n = int(round(0.065 * sr))
    t_hat = np.arange(hat_n, dtype=np.float64) / sr
    hat_env_base = (1.0 - np.exp(-t_hat * 800.0)) * np.exp(-t_hat * 55.0)
    for e_idx in range(total_eighths):
        h_start = int(round(e_idx * eighth_s * sr))
        amp = 0.055 if (e_idx % 2 == 1) else 0.025
        noise = rng.standard_normal((hat_n, 2))
        idxs = (h_start + np.arange(hat_n)) % n_samples
        hihat[idxs] += noise * (hat_env_base * amp)[:, None]

    # Stereo dotted-eighth delay on bright pluck
    delay_n = int(round(beat_s * 0.75 * sr))
    pluck_wet = np.zeros_like(pluck)
    pluck_wet[:, 0] = np.roll(pluck[:, 1], delay_n) * 0.34
    pluck_wet[:, 1] = np.roll(pluck[:, 0], delay_n) * 0.34
    pluck = pluck + pluck_wet

    mix = (
        _lowpass(pad, cutoff_hz=1850.0, order=2, sr=sr)
        + _lowpass(bass, cutoff_hz=420.0, order=2, sr=sr)
        + _lowpass(pluck, cutoff_hz=4600.0, order=2, sr=sr)
        + _lowpass(drums, cutoff_hz=2600.0, order=2, sr=sr)
        + _bandpass(hihat, 5200.0, 10500.0, order=2, sr=sr)
    )
    mix = _highpass(mix, cutoff_hz=35.0, order=2, sr=sr)

    peak = float(np.max(np.abs(mix)))
    if peak > 1e-6:
        mix *= 0.707 / peak

    _write_stereo_pcm16(out_path, mix.astype(np.float32), sr)
    return out_path


def generate_clean_lofi_music(out_path: Path, sr: int = SAMPLE_RATE) -> Path:
    """Seamless warm editorial Rhodes / electric piano loop at 86 BPM with light percussion.

    Progression: Dm7 - G7 - Cmaj7 - A7 (4 bars each = 16 bars ≈ 44.65 s exact).
    Ideal for arctic_minimal light theme and calm explainer narration.
    """
    bpm = 86.0
    beat_s = 60.0 / bpm
    bar_s = 4.0 * beat_s
    bars_per_chord = 4
    chords = [
        # (bass_midi, rhodes_midis, top_bell_midis)
        (50, [57, 60, 64, 65, 69], [72, 74, 76]),  # Dm9 color
        (43, [53, 59, 62, 64, 67], [71, 74, 76]),  # G13/G7 color
        (48, [55, 59, 62, 64, 67], [71, 72, 76]),  # Cmaj9
        (45, [55, 61, 64, 67, 70], [69, 73, 76]),  # A7b9/A7 warm tension
    ]
    total_s = len(chords) * bars_per_chord * bar_s
    n_samples = int(round(total_s * sr))

    rhodes = np.zeros((n_samples, 2), dtype=np.float64)
    bass = np.zeros((n_samples, 2), dtype=np.float64)
    bells = np.zeros((n_samples, 2), dtype=np.float64)
    perc = np.zeros((n_samples, 2), dtype=np.float64)

    hit_len_s = bar_s * 2.0  # re-strike softly every 2 bars
    hit_n = int(round(hit_len_s * sr))
    t_hit = np.arange(hit_n, dtype=np.float64) / sr
    # Gentle warm Rhodes tremolo (4.2 Hz subtle stereo pan modulation)
    trem_l = 0.86 + 0.14 * np.sin(2.0 * np.pi * 4.2 * t_hit)
    trem_r = 0.86 + 0.14 * np.sin(2.0 * np.pi * 4.2 * t_hit + np.pi * 0.65)

    for c_idx, (bass_midi, rhodes_midis, top_midis) in enumerate(chords):
        chord_start_s = c_idx * bars_per_chord * bar_s
        for sub_bar in (0, 2):
            h_start_i = int(round((chord_start_s + sub_bar * bar_s) * sr))
            for v_idx, midi in enumerate(rhodes_midis):
                # Subtle human strum across keys (18 ms apart)
                strum_i = int(round(v_idx * 0.018 * sr))
                note_len = max(1, hit_n - strum_i)
                t_n = np.arange(note_len, dtype=np.float64) / sr
                freq = _midi_to_hz(midi)
                # Electric piano timbre: pure sine body + decaying tine 2nd/3rd harmonic
                body_env = (1.0 - np.exp(-t_n * 190.0)) * np.exp(-t_n * 0.92)
                tine_env = (1.0 - np.exp(-t_n * 520.0)) * np.exp(-t_n * 7.8)
                sig = (
                    np.sin(2.0 * np.pi * freq * t_n) * body_env * 0.068
                    + np.sin(2.0 * np.pi * freq * 2.0 * t_n) * tine_env * 0.022
                    + np.sin(2.0 * np.pi * freq * 3.0 * t_n) * tine_env * 0.009
                )
                pan = 0.30 + 0.40 * (v_idx / max(1, len(rhodes_midis) - 1))
                idxs = (h_start_i + strum_i + np.arange(note_len)) % n_samples
                rhodes[idxs, 0] += sig * np.sqrt(1.0 - pan) * trem_l[:note_len]
                rhodes[idxs, 1] += sig * np.sqrt(pan) * trem_r[:note_len]

        # Warm smooth bass (root on bar 0, gentle fifth approach on bar 3)
        for b_pos_s, semi, dur_bars, amp in (
            (0.0, 0, 2.0, 0.14),
            (2.0 * bar_s, 0, 1.5, 0.12),
            (3.5 * bar_s, 7, 0.5, 0.09),
        ):
            bn = int(round(dur_bars * bar_s * sr))
            tb = np.arange(bn, dtype=np.float64) / sr
            bf = _midi_to_hz(bass_midi - 12 + semi)
            b_env = (1.0 - np.exp(-tb * 95.0)) * np.exp(-tb * 0.65)
            fade_tail = np.minimum(1.0, (bn - np.arange(bn)) / max(1.0, 0.08 * sr))
            b_sig = (np.sin(2.0 * np.pi * bf * tb) + 0.22 * np.sin(2.0 * np.pi * bf * 2.0 * tb)) * b_env * fade_tail * amp
            b_start_i = int(round((chord_start_s + b_pos_s) * sr))
            idxs = (b_start_i + np.arange(bn)) % n_samples
            bass[idxs, 0] += b_sig
            bass[idxs, 1] += b_sig

        # Delicate editorial top melody sprinkles
        for m_idx, (beat_off, midi) in enumerate(((1.5, top_midis[0]), (5.5, top_midis[1]), (10.5, top_midis[2]), (13.0, top_midis[0]))):
            mn = int(round(1.1 * sr))
            tm = np.arange(mn, dtype=np.float64) / sr
            mf = _midi_to_hz(midi)
            m_env = (1.0 - np.exp(-tm * 240.0)) * np.exp(-tm * 3.4)
            m_sig = (np.sin(2.0 * np.pi * mf * tm) + 0.14 * np.sin(2.0 * np.pi * mf * 2.0 * tm) * np.exp(-tm * 9.0)) * m_env * 0.032
            pan = 0.32 if m_idx % 2 == 0 else 0.68
            m_start_i = int(round((chord_start_s + beat_off * beat_s) * sr))
            idxs = (m_start_i + np.arange(mn)) % n_samples
            bells[idxs, 0] += m_sig * np.sqrt(1.0 - pan)
            bells[idxs, 1] += m_sig * np.sqrt(pan)

    # Very light swung editorial percussion
    rng = np.random.default_rng(86)
    total_bars = len(chords) * bars_per_chord
    kick_n = int(round(0.22 * sr))
    t_kick = np.arange(kick_n, dtype=np.float64) / sr
    rim_n = int(round(0.08 * sr))
    t_rim = np.arange(rim_n, dtype=np.float64) / sr
    shaker_n = int(round(0.055 * sr))
    t_sh = np.arange(shaker_n, dtype=np.float64) / sr

    for bar_idx in range(total_bars):
        bar_start_s = bar_idx * bar_s
        # Soft round kick on beat 1 and syncopated 3.5 (or 3)
        for k_beat, k_amp in ((0.0, 0.135), (2.0, 0.105), (2.75 if bar_idx % 2 == 1 else 1.75, 0.065)):
            k_start = int(round((bar_start_s + k_beat * beat_s) * sr))
            f_sw = 46.0 + 42.0 * np.exp(-t_kick * 32.0)
            ph = 2.0 * np.pi * np.cumsum(f_sw) / sr
            k_env = (1.0 - np.exp(-t_kick * 200.0)) * np.exp(-t_kick * 14.0)
            k_sig = np.sin(ph) * k_env * k_amp
            idxs = (k_start + np.arange(kick_n)) % n_samples
            perc[idxs, 0] += k_sig
            perc[idxs, 1] += k_sig

        # Soft wood rim / brush on beats 2 & 4
        for s_beat in (1.0, 3.0):
            s_start = int(round((bar_start_s + s_beat * beat_s) * sr))
            noise = rng.standard_normal((rim_n, 2))
            brush = _bandpass(noise, 1200.0, 3800.0, order=2, sr=sr)
            s_env = (1.0 - np.exp(-t_rim * 600.0)) * np.exp(-t_rim * 42.0)
            wood = np.sin(2.0 * np.pi * 420.0 * t_rim) * np.exp(-t_rim * 75.0) * 0.025
            s_sig = brush * (s_env * 0.048)[:, None] + wood[:, None]
            idxs = (s_start + np.arange(rim_n)) % n_samples
            perc[idxs] += s_sig

        # Delicate swung 8th shaker
        for e in range(8):
            swing = 0.045 * beat_s if (e % 2 == 1) else 0.0
            sh_start = int(round((bar_start_s + e * 0.5 * beat_s + swing) * sr))
            sh_noise = rng.standard_normal((shaker_n, 2))
            sh_filt = _bandpass(sh_noise, 4500.0, 8800.0, order=2, sr=sr)
            sh_env = (1.0 - np.exp(-t_sh * 550.0)) * np.exp(-t_sh * 60.0)
            amp = 0.026 if (e % 2 == 1) else 0.014
            idxs = (sh_start + np.arange(shaker_n)) % n_samples
            perc[idxs] += sh_filt * (sh_env * amp)[:, None]

    # Very clean warm filtering (no muddy rumble, no hiss)
    mix = (
        _lowpass(rhodes, cutoff_hz=2300.0, order=2, sr=sr)
        + _lowpass(bass, cutoff_hz=280.0, order=2, sr=sr)
        + _lowpass(bells, cutoff_hz=3200.0, order=2, sr=sr)
        + _lowpass(perc, cutoff_hz=7200.0, order=2, sr=sr)
    )
    mix = _highpass(mix, cutoff_hz=34.0, order=2, sr=sr)

    peak = float(np.max(np.abs(mix)))
    if peak > 1e-6:
        mix *= 0.707 / peak

    _write_stereo_pcm16(out_path, mix.astype(np.float32), sr)
    return out_path


_MUSIC_GENERATORS = {
    "minimal_tech": ("music_minimal_tech.wav", generate_minimal_tech_music),
    "upbeat_synth": ("music_upbeat_synth.wav", generate_upbeat_synth_music),
    "clean_lofi": ("music_clean_lofi.wav", generate_clean_lofi_music),
}


def generate_sfx_whoosh(out_path: Path, sr: int = SAMPLE_RATE) -> Path:
    """Filtered noise frequency sweep (~0.28s)."""
    dur_s = 0.28
    n = int(round(dur_s * sr))
    t = np.arange(n, dtype=np.float64) / sr
    rng = np.random.default_rng(42)

    noise_l = rng.standard_normal(n)
    noise_r = rng.standard_normal(n)
    band_lo = _bandpass(np.column_stack([noise_l, noise_r]), 260.0, 900.0, order=2, sr=sr)
    band_mid = _bandpass(np.column_stack([noise_l, noise_r]), 800.0, 2200.0, order=2, sr=sr)
    band_hi = _bandpass(np.column_stack([noise_l, noise_r]), 1700.0, 4200.0, order=2, sr=sr)

    pos = t / dur_s
    w_lo = np.clip(1.0 - np.abs(pos - 0.15) * 3.0, 0.0, 1.0)
    w_mid = np.clip(1.0 - np.abs(pos - 0.50) * 2.6, 0.0, 1.0)
    w_hi = np.clip(1.0 - np.abs(pos - 0.72) * 3.0, 0.0, 1.0)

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
    """Bright arcade/bubble UI pop (~0.13s)."""
    dur_s = 0.13
    n = int(round(dur_s * sr))
    t = np.arange(n, dtype=np.float64) / sr
    freq = 240.0 + 520.0 * (1.0 - np.exp(-t * 48.0))
    phase = 2.0 * np.pi * np.cumsum(freq) / sr
    body = np.sin(phase) + 0.35 * np.sin(2.0 * phase) * np.exp(-t * 28.0) + 0.18 * np.sin(3.0 * phase) * np.exp(-t * 40.0)
    rng = np.random.default_rng(13)
    snap = rng.standard_normal(n) * np.exp(-t * 320.0) * 0.42
    env = (1.0 - np.exp(-t * 1400.0)) * np.exp(-t * 28.0)
    sig = _bandpass(body * env + snap, 180.0, 5600.0, order=2, sr=sr)
    stereo = np.column_stack([sig, sig * 0.96])
    peak = float(np.max(np.abs(stereo)))
    if peak > 1e-6:
        stereo *= 0.95 / peak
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

    f_sweep = 160.0 * (4.0 ** pos)
    phase = 2.0 * np.pi * np.cumsum(f_sweep) / sr
    tone = np.sin(phase) + 0.3 * np.sin(phase * 1.5)
    tone_stereo = np.column_stack([tone, np.sin(phase + 0.25) + 0.3 * np.sin(phase * 1.5)])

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
    """Bright sparkling closing/CTA chord (~0.65s)."""
    dur_s = 0.65
    n = int(round(dur_s * sr))
    notes = [
        (523.25, 0.00, 0.36, 0.34),  # C5
        (659.25, 0.03, 0.34, 0.48),  # E5
        (783.99, 0.06, 0.34, 0.62),  # G5
        (1046.50, 0.09, 0.30, 0.50), # C6
        (1318.51, 0.12, 0.22, 0.68), # E6
    ]
    out = np.zeros((n, 2), dtype=np.float64)
    for freq, delay_s, amp, pan in notes:
        start_i = int(round(delay_s * sr))
        rem = n - start_i
        if rem <= 0:
            continue
        t = np.arange(rem, dtype=np.float64) / sr
        env = (1.0 - np.exp(-t * 280.0)) * np.exp(-t * 5.2)
        tone = (
            np.sin(2.0 * np.pi * freq * t)
            + 0.28 * np.sin(2.0 * np.pi * freq * 2.0 * t) * np.exp(-t * 7.5)
        ) * env * amp
        out[start_i:, 0] += tone * np.sqrt(1.0 - pan)
        out[start_i:, 1] += tone * np.sqrt(pan)

    fade_n = min(int(0.03 * sr), n)
    out[-fade_n:] *= np.linspace(1.0, 0.0, fade_n)[:, None]

    peak = float(np.max(np.abs(out)))
    if peak > 1e-6:
        out *= 0.95 / peak
    _write_stereo_pcm16(out_path, out.astype(np.float32), sr)
    return out_path


def generate_sfx_click(out_path: Path, sr: int = SAMPLE_RATE) -> Path:
    """Crisp punchy double mechanical mouse click (~0.095s) unmistakable on phone speakers."""
    dur_s = 0.095
    n = int(round(dur_s * sr))
    t = np.arange(n, dtype=np.float64) / sr
    rng = np.random.default_rng(7)

    # Primary click downstroke: crisp high snap (2.4-5.8 kHz) + tactile 340 Hz body
    snap1 = np.sin(2.0 * np.pi * (4600.0 * np.exp(-t * 110.0) + 1200.0) * t) * np.exp(-t * 160.0)
    thump1 = np.sin(2.0 * np.pi * (340.0 * np.exp(-t * 42.0)) * t) * np.exp(-t * 72.0) * 0.95
    noise1 = rng.standard_normal(n) * np.exp(-t * 230.0) * 0.90

    # Micro release bounce at +26 ms for tactile double-click snap
    d = int(0.026 * sr)
    snap2 = np.zeros(n, dtype=np.float64)
    noise2 = np.zeros(n, dtype=np.float64)
    t2 = t[: n - d]
    snap2[d:] = np.sin(2.0 * np.pi * (3800.0 * np.exp(-t2 * 130.0) + 1400.0) * t2) * np.exp(-t2 * 185.0) * 0.72
    noise2[d:] = rng.standard_normal(n - d) * np.exp(-t2 * 260.0) * 0.60

    mono_l = snap1 + thump1 + noise1 + snap2 + noise2
    mono_r = snap1 * 0.94 + thump1 + noise1 * 0.96 + snap2 * 1.04 + noise2
    sig = _bandpass(np.column_stack([mono_l, mono_r]), 280.0, 6200.0, order=2, sr=sr)
    peak = float(np.max(np.abs(sig)))
    if peak > 1e-6:
        sig *= 0.98 / peak
    _write_stereo_pcm16(out_path, sig.astype(np.float32), sr)
    return out_path


def generate_sfx_slam(out_path: Path, sr: int = SAMPLE_RATE) -> Path:
    """Heavy cinematic sub-bass impact slam + mid-high crack (~0.26s)."""
    dur_s = 0.26
    n = int(round(dur_s * sr))
    t = np.arange(n, dtype=np.float64) / sr
    freq = 42.0 + 143.0 * np.exp(-t * 24.0)
    phase = 2.0 * np.pi * np.cumsum(freq) / sr
    body = (
        np.sin(phase) * np.exp(-t * 10.0)
        + 0.45 * np.sin(phase * 2.0) * np.exp(-t * 18.0)
        + 0.22 * np.sin(phase * 3.0) * np.exp(-t * 28.0)
    )
    rng = np.random.default_rng(21)
    raw_n = rng.standard_normal(n)
    hit_lo = _lowpass(raw_n * np.exp(-t * 44.0), cutoff_hz=1800.0, order=2, sr=sr) * 0.55
    crack_hi = _bandpass(raw_n * np.exp(-t * 140.0), 1800.0, 5200.0, order=2, sr=sr) * 0.85
    sig = np.column_stack([body + hit_lo + crack_hi, body + hit_lo * 0.95 + crack_hi * 1.04])
    peak = float(np.max(np.abs(sig)))
    if peak > 1e-6:
        sig *= 0.98 / peak
    _write_stereo_pcm16(out_path, sig.astype(np.float32), sr)
    return out_path


def generate_sfx_swipe(out_path: Path, sr: int = SAMPLE_RATE) -> Path:
    """Fast punchy airy UI whip/whoosh (~0.20s)."""
    dur_s = 0.20
    n = int(round(dur_s * sr))
    t = np.arange(n, dtype=np.float64) / sr
    pos = t / dur_s
    rng = np.random.default_rng(99)
    noise = np.column_stack([rng.standard_normal(n), rng.standard_normal(n)])
    lo = _bandpass(noise, 400.0, 2100.0, order=2, sr=sr)
    hi = _bandpass(noise, 2100.0, 6500.0, order=2, sr=sr)
    env = np.sin(np.pi * pos) ** 1.15
    out = (lo * (1.0 - pos)[:, None] + hi * pos[:, None] * 1.25) * env[:, None]
    out[:, 0] *= np.sqrt(1.0 - 0.65 * pos)
    out[:, 1] *= np.sqrt(0.35 + 0.65 * pos)
    peak = float(np.max(np.abs(out)))
    if peak > 1e-6:
        out *= 0.94 / peak
    _write_stereo_pcm16(out_path, out.astype(np.float32), sr)
    return out_path


def generate_sfx_ding(out_path: Path, sr: int = SAMPLE_RATE) -> Path:
    """Bright coin/achievement double-bell ding D6 + G6 + D7 shimmer (~0.28s)."""
    dur_s = 0.28
    n = int(round(dur_s * sr))
    t = np.arange(n, dtype=np.float64) / sr
    n1 = (np.sin(2.0 * np.pi * 1174.66 * t) + 0.28 * np.sin(2.0 * np.pi * 2349.32 * t) * np.exp(-t * 22.0)) * np.exp(-t * 14.0)
    n2 = np.zeros(n, dtype=np.float64)
    d = int(0.055 * sr)
    t2 = t[: n - d]
    n2[d:] = (
        np.sin(2.0 * np.pi * 1567.98 * t2)
        + 0.35 * np.sin(2.0 * np.pi * 2349.32 * t2) * np.exp(-t2 * 16.0)
    ) * np.exp(-t2 * 11.0) * 1.05
    sig = np.column_stack([n1 + n2 * 0.92, n1 * 0.90 + n2])
    peak = float(np.max(np.abs(sig)))
    if peak > 1e-6:
        sig *= 0.95 / peak
    _write_stereo_pcm16(out_path, sig.astype(np.float32), sr)
    return out_path


def generate_sfx_error(out_path: Path, sr: int = SAMPLE_RATE) -> Path:
    """Double dissonant alert/error buzzer (~0.24s) for rejections & warnings."""
    dur_s = 0.24
    n = int(round(dur_s * sr))
    t = np.arange(n, dtype=np.float64) / sr

    def _buzz_wave(tt: np.ndarray) -> np.ndarray:
        w = (
            np.sin(2.0 * np.pi * 185.0 * tt)
            + 0.90 * np.sin(2.0 * np.pi * 198.0 * tt)
            + 0.55 * np.sin(2.0 * np.pi * 370.0 * tt)
            + 0.45 * np.sin(2.0 * np.pi * 396.0 * tt)
            + 0.30 * np.sin(2.0 * np.pi * 555.0 * tt)
        )
        return np.tanh(w * 0.65)

    p1 = np.zeros(n, dtype=np.float64)
    p2 = np.zeros(n, dtype=np.float64)
    l1 = int(0.088 * sr)
    p1[:l1] = _buzz_wave(t[:l1]) * (1.0 - np.exp(-t[:l1] * 400.0)) * np.exp(-t[:l1] * 14.0)
    s2 = int(0.105 * sr)
    l2 = n - s2
    t2 = t[:l2]
    p2[s2:] = _buzz_wave(t2) * (1.0 - np.exp(-t2 * 400.0)) * np.exp(-t2 * 10.5) * 1.12

    sig = _lowpass(np.column_stack([p1 + p2, (p1 + p2) * 0.96]), cutoff_hz=3200.0, order=2, sr=sr)
    peak = float(np.max(np.abs(sig)))
    if peak > 1e-6:
        sig *= 0.95 / peak
    _write_stereo_pcm16(out_path, sig.astype(np.float32), sr)
    return out_path


def generate_sfx_tick(out_path: Path, sr: int = SAMPLE_RATE) -> Path:
    """Ultra-crisp bright UI tick (~0.05s) for progress counters & kinetic word pops."""
    dur_s = 0.05
    n = int(round(dur_s * sr))
    t = np.arange(n, dtype=np.float64) / sr
    rng = np.random.default_rng(31)
    ping = np.sin(2.0 * np.pi * 3200.0 * t) * np.exp(-t * 145.0)
    click = rng.standard_normal(n) * np.exp(-t * 380.0) * 0.45
    sig = _bandpass(np.column_stack([ping + click, ping * 0.95 + click]), 1400.0, 6800.0, order=2, sr=sr)
    peak = float(np.max(np.abs(sig)))
    if peak > 1e-6:
        sig *= 0.90 / peak
    _write_stereo_pcm16(out_path, sig.astype(np.float32), sr)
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

    def _resolve_mood(self, music_mood: str | None) -> str:
        mood = (music_mood or "").strip().lower()
        return mood if mood in _MUSIC_GENERATORS else "minimal_tech"

    def ensure_all_music_moods(self) -> dict[str, Path]:
        """Ensure all 3 royalty-free procedural music moods are cached in assets/audio/."""
        paths: dict[str, Path] = {}
        for mood, (filename, gen_fn) in _MUSIC_GENERATORS.items():
            music_path = self.cfg.audio_assets_dir / filename
            if not _is_valid_stereo_wav(music_path, min_duration_s=20.0):
                self.logger.info("Generating procedural background music [%s]: %s", mood, music_path.name)
                gen_fn(music_path)
            paths[mood] = music_path
        return paths

    def ensure_audio_assets(self, music_mood: str = "minimal_tech") -> tuple[Path, dict[str, Path]]:
        mood = self._resolve_mood(music_mood)
        filename, gen_fn = _MUSIC_GENERATORS[mood]
        music_path = self.cfg.audio_assets_dir / filename
        sfx_dir = self.cfg.audio_assets_dir / "sfx_v2"
        sfx_dir.mkdir(parents=True, exist_ok=True)

        if not _is_valid_stereo_wav(music_path, min_duration_s=20.0):
            self.logger.info("Generating procedural background music [%s]: %s", mood, music_path.name)
            gen_fn(music_path)

        generators = {
            "whoosh": generate_sfx_whoosh,
            "pop": generate_sfx_pop,
            "riser": generate_sfx_riser,
            "chime": generate_sfx_chime,
            "click": generate_sfx_click,
            "slam": generate_sfx_slam,
            "swipe": generate_sfx_swipe,
            "ding": generate_sfx_ding,
            "error": generate_sfx_error,
            "tick": generate_sfx_tick,
        }
        sfx_paths: dict[str, Path] = {}
        for name, sfx_gen in generators.items():
            p = sfx_dir / f"{name}.wav"
            if not _is_valid_stereo_wav(p, min_duration_s=0.05):
                self.logger.info("Generating procedural SFX: %s", p.name)
                sfx_gen(p)
            sfx_paths[name] = p

        return music_path, sfx_paths

    def _build_sfx_track(
        self,
        storyboard: Storyboard,
        voice_clips: list[VoiceClip],
        sfx_paths: dict[str, Path],
        total_duration_s: float,
        out_path: Path,
        extra_sfx_events: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        n_total = max(1, int(round(total_duration_s * SAMPLE_RATE)))
        buffer = np.zeros((n_total, 2), dtype=np.float32)
        sfx_gain = float(10.0 ** (self.sfx_volume_db / 20.0))

        clip_by_index = {c.scene_index: c for c in voice_clips}
        clip_by_id = {c.scene_id: c for c in voice_clips}
        loaded_sfx: dict[str, np.ndarray] = {}
        sfx_events: list[dict[str, Any]] = []

        def _place(sfx_name: str, start_s: float, gain_db: float = 0.0, scene_index: int = -1, scene_id: str = "") -> None:
            if sfx_name not in sfx_paths:
                return
            if sfx_name not in loaded_sfx:
                loaded_sfx[sfx_name] = _read_stereo_float32(sfx_paths[sfx_name], target_sr=SAMPLE_RATE)
            sfx_data = loaded_sfx[sfx_name]
            start_idx = int(round(max(0.0, start_s) * SAMPLE_RATE))
            if start_idx >= n_total:
                return
            end_idx = min(n_total, start_idx + sfx_data.shape[0])
            copy_len = end_idx - start_idx
            if copy_len <= 0:
                return
            g = sfx_gain * float(10.0 ** (gain_db / 20.0))
            buffer[start_idx:end_idx] += sfx_data[:copy_len] * g
            sfx_events.append(
                {
                    "scene_index": scene_index,
                    "scene_id": scene_id,
                    "sfx": sfx_name,
                    "start_s": round(max(0.0, start_s), 4),
                    "duration_s": round(copy_len / float(SAMPLE_RATE), 4),
                    "path": str(sfx_paths[sfx_name]),
                }
            )

        for scene in sorted(storyboard.scenes, key=lambda s: s.index):
            if scene.sfx == "none":
                continue
            clip = clip_by_index.get(scene.index) or clip_by_id.get(scene.scene_id)
            if clip is not None:
                _place(scene.sfx, max(0.0, clip.start_s), 0.0, scene.index, scene.scene_id)

        for ev in (extra_sfx_events or []):
            _place(
                str(ev.get("sfx", "")),
                float(ev.get("t_s", 0.0)),
                float(ev.get("gain_db", 0.0)),
                int(ev.get("scene_index", -1)),
                str(ev.get("scene_id", "fx")),
            )

        # Soft limiter so simultaneous hits stay punchy instead of ducking the whole SFX bus
        buffer = (np.tanh(buffer * 1.15) / np.tanh(1.15)).astype(np.float32) * 0.96

        _write_stereo_pcm16(out_path, buffer, SAMPLE_RATE)
        return sfx_events

    def mix_master_audio(
        self,
        storyboard: Storyboard,
        voice_clips: list[VoiceClip],
        narration_wav: Path,
        total_duration_s: float,
        project_dir: Path,
        extra_sfx_events: list[dict[str, Any]] | None = None,
    ) -> AudioMixPlan:
        """Mix narration + ducked mood-matched music + frame-accurate SFX via FFmpeg."""
        audio_dir = project_dir / "audio"
        audio_dir.mkdir(parents=True, exist_ok=True)

        selected_mood = self._resolve_mood(storyboard.music_mood)
        music_path, sfx_paths = self.ensure_audio_assets(music_mood=selected_mood)
        sfx_track_wav = audio_dir / "sfx_track.wav"
        mixed_wav = audio_dir / "master_mix.wav"

        dur = max(0.5, float(total_duration_s))
        sfx_events = self._build_sfx_track(
            storyboard, voice_clips, sfx_paths, dur, sfx_track_wav, extra_sfx_events=extra_sfx_events
        )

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
            "Master mix ready: %s (%.2fs, mood=%s, %d SFX events, music=%.1fdB, loudnorm=%.1f LUFS)",
            mixed_wav.name,
            dur,
            selected_mood,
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
