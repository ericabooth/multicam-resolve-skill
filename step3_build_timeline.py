#!/usr/bin/env python3
"""
step3_build_timeline.py — build the 4K multicam timeline in DaVinci Resolve.

- creates/opens the project, sets UHD 29.97 DF
- imports the mastered audio + all camera clips
- lays each camera on its own stacked video track at its synced offset
- puts the mastered Zoom on A1 (camera audio is intentionally NOT imported to the
  timeline, so "everything muted except the master" is true by construction)
- drops IN/OUT + battery-gap + suggested-switch markers
- exports a .drp next to the media
"""
import sys, os, json
import soundfile as sf
from resolve_lib import (load_config, get_resolve, fresh_project,
                         apply_timeline_settings, import_media, ensure_video_tracks,
                         frames)

cfg = load_config(sys.argv[1] if len(sys.argv) > 1 else "config_atxmjune.toml")
fps = float(cfg["fps"])
work = cfg["work_dir"]
offsets = json.load(open(os.path.join(work, "offsets.json")))
off_by_clip = {c["clip"]: c for c in offsets["clips"]}

master_wav = os.path.join(work, os.path.splitext(cfg["master_audio"])[0] + "_master.wav")

resolve = get_resolve()
resolve.OpenPage("edit")
pm = resolve.GetProjectManager()
proj = fresh_project(pm, cfg["project_name"])
apply_timeline_settings(proj, cfg)
print(f"[step3] project: {proj.GetName()}  {cfg['width']}x{cfg['height']} @ {fps}")

# ---- import media ---------------------------------------------------------
all_paths = [master_wav] + [os.path.join(cfg["media_dir"], clip)
                            for cam in cfg["cameras"] for clip in cam["clips"]]
mp, items = import_media(resolve, proj, all_paths)
print(f"[step3] imported {len(items)} media pool items")

# ---- empty timeline -------------------------------------------------------
tl = mp.CreateEmptyTimeline(cfg["timeline_name"])
proj.SetCurrentTimeline(tl)
tl.SetStartTimecode("00:00:00:00")
ensure_video_tracks(tl, len(cfg["cameras"]))
print(f"[step3] timeline '{cfg['timeline_name']}' with {tl.GetTrackCount('video')} video tracks")

def clip_frames(item):
    try: return int(item.GetClipProperty("Frames"))
    except (TypeError, ValueError): return None

# ---- place master audio on A1 (audio clips report no "Frames"; compute it) -
aud = items.get(os.path.basename(master_wav))
if aud:
    af = round(sf.info(master_wav).duration * fps)
    mp.AppendToTimeline([{ "mediaPoolItem": aud, "startFrame": 0,
        "endFrame": af, "trackIndex": 1, "recordFrame": 0,        # endFrame is EXCLUSIVE
        "mediaType": 2 }])
    print(f"[step3] master audio placed on A1 ({af} frames)")

# ---- place each camera (video only) at its synced offset ------------------
markers = []   # (frame, color, name)
for ti, cam in enumerate(cfg["cameras"], start=1):
    for clip in cam["clips"]:
        item = items.get(clip)
        info = off_by_clip.get(clip)
        if not item or not info:
            print(f"[step3]  ! skip {clip} (item={bool(item)} offset={bool(info)})")
            continue
        off_s = info["offset_seconds"]
        cf = clip_frames(item) or frames(0, fps)
        rec = max(0, frames(off_s, fps))          # position on master timeline
        head = max(0, frames(-off_s, fps))        # trim if clip started before master
        endf = cf if cf else 0                    # endFrame is EXCLUSIVE (source out-point)
        mp.AppendToTimeline([{ "mediaPoolItem": item, "startFrame": head,
            "endFrame": endf, "trackIndex": ti, "recordFrame": rec,
            "mediaType": 1 }])
        out_frame = rec + (endf - head)
        markers.append((rec, "Green", f"{cam['name']} IN  ({clip})"))
        markers.append((out_frame, "Red", f"{cam['name']} OUT ({clip})"))
        print(f"[step3]  V{ti} {clip:34s} rec={rec:>7d}f  conf={info['confidence']:.3f}")

# ---- battery-gap markers (gap between two clips on the same track) --------
for cam in cfg["cameras"]:
    prev_out = None
    for clip in cam["clips"]:
        info = off_by_clip.get(clip); item = items.get(clip)
        if not info or not item: continue
        rec = max(0, frames(info["offset_seconds"], fps))
        cf = clip_frames(item) or 0
        if prev_out is not None and rec - prev_out > int(fps):   # >1s gap
            markers.append(((prev_out + rec)//2, "Blue",
                            f"{cam['name']} BATTERY GAP ~{(rec-prev_out)/fps:.0f}s"))
        prev_out = rec + cf

# ---- suggested-switch markers: every clip boundary is a natural switch ----
for f, color, name in sorted(markers, key=lambda x: x[0]):
    tl.AddMarker(int(f), color, name, "", 1, "")
print(f"[step3] added {len(markers)} markers")

# ---- verify placement -----------------------------------------------------
for ti in range(1, len(cfg["cameras"])+1):
    for it in (tl.GetItemListInTrack("video", ti) or []):
        print(f"[verify] V{ti}: {it.GetName():30s} start={it.GetStart()}  end={it.GetEnd()}")

# ---- save + export --------------------------------------------------------
pm.SaveProject()
drp = os.path.join(cfg["media_dir"], f"{cfg['project_name']}.drp")
try:
    pm.ExportProject(cfg["project_name"], drp)
    print(f"[step3] exported project -> {drp}")
except Exception as e:
    print(f"[step3] export note: {e}")
print("[step3] done.")
