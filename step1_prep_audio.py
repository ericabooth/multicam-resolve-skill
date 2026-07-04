#!/usr/bin/env python3
"""
step1_prep_audio.py — master the Zoom recording with ffmpeg.
Gentle bus compression -> EBU R128 loudness normalisation -> 48 kHz / 24-bit WAV.
Produces a broadcast-consistent master that gets imported onto the timeline's A1.
"""
import sys, os, subprocess
from resolve_lib import load_config

cfg = load_config(sys.argv[1] if len(sys.argv) > 1 else "config_atxmjune.toml")
src = os.path.join(cfg["media_dir"], cfg["master_audio"])
os.makedirs(cfg["work_dir"], exist_ok=True)
stem = os.path.splitext(cfg["master_audio"])[0]
out = os.path.join(cfg["work_dir"], f"{stem}_master.wav")

comp = (f"acompressor=threshold={cfg['comp_threshold_db']}dB:ratio={cfg['comp_ratio']}"
        f":attack={cfg['comp_attack_ms']}:release={cfg['comp_release_ms']}")
norm = (f"loudnorm=I={cfg['loudness_target_lufs']}:TP={cfg['loudness_true_peak']}"
        f":LRA={cfg['loudness_range']}")

cmd = ["ffmpeg", "-y", "-nostdin", "-v", "info", "-i", src,
       "-af", f"{comp},{norm}",
       "-ar", "48000", "-c:a", "pcm_s24le", out]

print(f"[step1] mastering {cfg['master_audio']}  ->  {out}")
print(f"[step1] chain: {comp},{norm}")
subprocess.run(cmd, check=True)
print(f"[step1] done: {out}")
