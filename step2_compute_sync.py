#!/usr/bin/env python3
"""
step2_compute_sync.py — compute frame-accurate sync offsets for every camera clip
against the master (Zoom) recording. Writes offsets.json.
"""
import sys, os, json, time
from resolve_lib import load_config
import sync_lib as S

cfg = load_config(sys.argv[1] if len(sys.argv) > 1 else "config_atxmjune.toml")
work = cfg["work_dir"]; os.makedirs(work, exist_ok=True)
rate = cfg["analysis_rate"]
fps = float(cfg["fps"])

# 1) full master scratch track at analysis rate
master_src = os.path.join(cfg["media_dir"], cfg["master_audio"])
master_wav = os.path.join(work, "_master_scratch.wav")
print(f"[step2] extracting master scratch @ {rate} Hz ...")
S.extract_mono(master_src, master_wav, rate)
master_sig = S.load(master_wav)
print(f"[step2] master: {len(master_sig)/rate:.1f}s")

# 2) sync each clip
results = []
for cam in cfg["cameras"]:
    for clip in cam["clips"]:
        path = os.path.join(cfg["media_dir"], clip)
        tmp = os.path.join(work, f"_clip_{clip}.wav")
        t0 = time.time()
        r = S.sync_clip(master_sig, cfg, path, tmp)
        r.update(camera=cam["name"], clip=clip,
                 offset_frames=int(round(r["offset_seconds"] * fps)))
        results.append(r)
        flag = "" if r["confidence"] >= cfg["min_confidence"] else "  <-- LOW CONF, review"
        secs = r["offset_seconds"]; sign = "-" if secs < 0 else " "
        a = abs(secs); hh = int(a)//3600; mm = (int(a)%3600)//60; ss = a % 60
        print(f"[step2] {cam['name']:18s} {clip:34s} offset={sign}{hh:02d}:{mm:02d}:{ss:06.3f}"
              f"  ({r['offset_frames']:>7d}f)  PSR={r['confidence']:6.2f}"
              f"  {time.time()-t0:.0f}s{flag}")
        try: os.remove(tmp)
        except OSError: pass

out = {"fps": fps, "analysis_rate": rate, "clips": results}
with open(os.path.join(work, "offsets.json"), "w") as f:
    json.dump(out, f, indent=2)
print(f"[step2] wrote {os.path.join(work, 'offsets.json')}")
