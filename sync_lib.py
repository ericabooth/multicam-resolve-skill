"""
sync_lib.py — audio-waveform sync engine (PluralEyes-style, deterministic).

Extracts a low-rate mono scratch track from each camera clip and cross-correlates
a window of it against the full master (Zoom) recording to find the exact time
offset. Frame-accurate, no GUI, fully repeatable.
"""
from __future__ import annotations
import subprocess, os, sys
import numpy as np
import soundfile as sf


def run(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True, stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def extract_mono(src: str, out_wav: str, rate: int,
                 start: float | None = None, dur: float | None = None,
                 audio_stream: int = 0) -> None:
    """Decode one mono scratch track at `rate` Hz. Input-seeking keeps it fast."""
    cmd = ["ffmpeg", "-y", "-nostdin", "-v", "error"]
    if start is not None:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", src]
    if dur is not None:
        cmd += ["-t", f"{dur:.3f}"]
    cmd += ["-map", f"0:a:{audio_stream}", "-ac", "1", "-ar", str(rate),
            "-c:a", "pcm_s16le", out_wav]
    run(cmd)


def load(path: str) -> np.ndarray:
    x, _ = sf.read(path, dtype="float32", always_2d=False)
    if x.ndim > 1:
        x = x.mean(axis=1)
    return x.astype(np.float32)


def _zscore(x: np.ndarray) -> np.ndarray:
    x = x - x.mean()
    s = x.std()
    return x / s if s > 1e-9 else x


def find_offset(master: np.ndarray, clip: np.ndarray, rate: int,
                max_neg: float = 30.0):
    """
    Locate `clip` inside `master` via GCC-PHAT (phase-transform) cross-correlation.
    PHAT whitening makes this robust to level/EQ/reverb differences between a
    room recorder and hot on-camera audio — the case that defeats raw correlation.

    Returns (offset_seconds, psr) where offset_seconds is the clip head position
    on the master timeline (may be slightly negative) and psr is the
    peak-to-sidelobe ratio (a real lock is typically >8; noise floor ~3-4).
    """
    a = _zscore(master)
    b = _zscore(clip)
    La, Lb = len(a), len(b)
    N = 1
    while N < La + Lb:
        N <<= 1
    A = np.fft.rfft(a, N)
    B = np.fft.rfft(b, N)
    R = A * np.conj(B)
    R /= (np.abs(R) + 1e-9)                 # PHAT weighting
    cc = np.fft.irfft(R, N)
    # lag tau = index where clip starts in master. Positive lags are cc[0:La];
    # small negative lags (clip a hair before master) wrap to the tail.
    neg = int(max_neg * rate)
    search = np.concatenate([cc[N - neg:], cc[:La]])   # [-neg .. La)
    peak_i = int(np.argmax(search))
    tau = peak_i - neg
    peak_val = float(search[peak_i])
    guard = int(rate * 0.5)
    lo, hi = max(0, peak_i - guard), min(len(search), peak_i + guard)
    side = np.concatenate([search[:lo], search[hi:]])
    psr = (peak_val - side.mean()) / (side.std() + 1e-9)
    return tau / rate, float(psr)


def sync_clip(master_sig: np.ndarray, cfg: dict, clip_path: str, tmp_wav: str):
    """Full-clip GCC-PHAT sync. Returns offset_seconds + confidence (PSR)."""
    rate = cfg["analysis_rate"]
    extract_mono(clip_path, tmp_wav, rate)          # whole clip; ffmpeg reads only audio pkts
    clip_sig = load(tmp_wav)
    offset, psr = find_offset(master_sig, clip_sig, rate)
    return {"offset_seconds": offset, "confidence": psr,
            "clip_seconds": len(clip_sig) / rate}
