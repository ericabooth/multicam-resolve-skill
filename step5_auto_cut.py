#!/usr/bin/env python3
"""
step5_auto_cut.py — build a beat-synced rough cut on a NEW timeline.

Detects the beat grid from the mastered Zoom (librosa), lays out shots ~every
N beats, forces a cut whenever a camera becomes available/unavailable, then
fills each shot with an available angle (rotating, no immediate repeats). The
source multicam-stack timeline is left untouched; this creates a separate
'..._ROUGHCUT' timeline you can trim. Because it is built from ranged appends,
every shot is already an independent, trimmable edit — i.e. the footage is
pre-cut at the suggested points.
"""
import sys, os, json
import soundfile as sf
import librosa
from resolve_lib import load_config, get_resolve, frames

cfg = load_config(sys.argv[1] if len(sys.argv) > 1 else "config_atxmjune.toml")
fps = float(cfg["fps"]); work = cfg["work_dir"]
ac = cfg.get("autocut", {})
bps = int(ac.get("beats_per_shot", 16))
min_shot_f = int(float(ac.get("min_shot_seconds", 3.0)) * fps)
rc_name = ac.get("rough_timeline_name", cfg["timeline_name"] + "_ROUGHCUT")
sr = int(ac.get("librosa_sr", 22050))
avoid_repeat = bool(ac.get("avoid_repeat_angle", True))

offsets = json.load(open(os.path.join(work, "offsets.json")))
off_by_clip = {c["clip"]: c for c in offsets["clips"]}
master_wav = os.path.join(work, os.path.splitext(cfg["master_audio"])[0] + "_master.wav")

resolve = get_resolve(); resolve.OpenPage("edit")
proj = resolve.GetProjectManager().GetCurrentProject()
mp = proj.GetMediaPool()
items = {c.GetName(): c for c in (mp.GetRootFolder().GetClipList() or [])}

# ---- coverage intervals (timeline frames) per camera clip -----------------
cover = []
for cam in cfg["cameras"]:
    for clip in cam["clips"]:
        it = items.get(clip); info = off_by_clip.get(clip)
        if not it or not info:
            continue
        cf = int(it.GetClipProperty("Frames"))
        start = max(0, frames(info["offset_seconds"], fps))
        cover.append({"cam": cam["name"], "item": it, "start": start, "end": start + cf})

master_frames = round(sf.info(master_wav).duration * fps)

# ---- beat grid from the master --------------------------------------------
print("[step5] loading master for beat tracking ...")
y, _sr = librosa.load(master_wav, sr=sr, mono=True)
tempo, beat_times = librosa.beat.beat_track(y=y, sr=_sr, units="time")
tempo = float(tempo if not hasattr(tempo, "__len__") else tempo[0])
beat_f = [frames(t, fps) for t in beat_times]
print(f"[step5] tempo ~{tempo:.1f} BPM, {len(beat_f)} beats")

# ---- shot boundaries: every `bps` beats + forced at coverage changes ------
bounds = set(beat_f[::bps])
for c in cover:
    bounds.add(c["start"]); bounds.add(c["end"])
bounds = sorted(f for f in bounds if 0 <= f <= master_frames)

# merge boundaries closer than min_shot
shots, cur = [], (bounds[0] if bounds else 0)
for nxt in bounds[1:]:
    if nxt - cur >= min_shot_f:
        shots.append((cur, nxt)); cur = nxt

# ---- pick an angle per shot (rotate, avoid repeats) -----------------------
segs, last_cam, used, last_used = [], None, {}, {}
for a, b in shots:
    covering = sorted([c for c in cover if c["start"] <= a and b <= c["end"]],
                      key=lambda c: c["cam"])
    if not covering:
        continue                      # no angle here -> leave a gap
    # rotate by least-recently-used, excluding the immediately-previous angle
    cands = [c for c in covering if not (avoid_repeat and c["cam"] == last_cam)] or covering
    pick = min(cands, key=lambda c: last_used.get(c["cam"], -1))
    segs.append({"mediaPoolItem": pick["item"], "startFrame": a - pick["start"],
                 "endFrame": b - pick["start"], "recordFrame": a,   # endFrame is EXCLUSIVE
                 "trackIndex": 1, "mediaType": 1})
    last_cam = pick["cam"]; last_used[pick["cam"]] = a
    used[pick["cam"]] = used.get(pick["cam"], 0) + 1

print(f"[step5] {len(shots)} shots planned, {len(segs)} filled "
      f"({master_frames - segs[0]['recordFrame'] if segs else 0} frames covered)")
print(f"[step5] angle usage: {used}")

# ---- fresh rough-cut timeline ---------------------------------------------
for i in range(1, proj.GetTimelineCount() + 1):
    t = proj.GetTimelineByIndex(i)
    if t and t.GetName() == rc_name:
        mp.DeleteTimelines([t])
tl = mp.CreateEmptyTimeline(rc_name)
proj.SetCurrentTimeline(tl); tl.SetStartTimecode("00:00:00:00")

# master audio on A1
aud = items.get(os.path.basename(master_wav))
mp.AppendToTimeline([{ "mediaPoolItem": aud, "startFrame": 0,
    "endFrame": master_frames, "trackIndex": 1, "recordFrame": 0, "mediaType": 2 }])
# all shots on V1 in one call
mp.AppendToTimeline(segs)

n = len(tl.GetItemListInTrack("video", 1) or [])
print(f"[step5] rough cut '{rc_name}' built with {n} cuts on V1 + master on A1")
resolve.GetProjectManager().SaveProject()
print("[step5] done.")
