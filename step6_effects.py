#!/usr/bin/env python3
"""
step6_effects.py — framing pass over a built timeline.

 * Zooms every clip whose source name starts with a configured prefix (the DSLR
   "mvi*" clips) to a static punch-in (default 110%).  [fully scripted]
 * Flags a deterministic random subset for a Dynamic Zoom move: sets the ease to
   Linear and colors those clips so you can select them all at once. Resolve's
   scripting API can set DynamicZoomEase but CANNOT toggle Dynamic Zoom on, so
   enabling it is one GUI action on the color-flagged selection (see the note
   printed at the end).
"""
import sys, os, random
from resolve_lib import load_config, get_resolve

EASE = {"linear": 0, "in": 1, "out": 2, "in_out": 3}

cfg = load_config(sys.argv[1] if len(sys.argv) > 1 else "config_atxmjune.toml")
fx = cfg.get("effects", {})
target = fx.get("target_timeline", "rough")
mvi_zoom = float(fx.get("mvi_zoom", 1.10))
prefixes = tuple(p.upper() for p in fx.get("mvi_prefixes", ["MVI"]))
frac = float(fx.get("dynamic_zoom_fraction", 0.20))
ease = EASE.get(str(fx.get("dynamic_zoom_ease", "linear")).lower(), 0)
flag_color = fx.get("dynamic_zoom_flag_color", "Orange")
seed = int(fx.get("seed", 42))

name_map = {"rough": cfg.get("autocut", {}).get("rough_timeline_name"),
            "multicam": cfg.get("timeline_name")}
tl_name = name_map.get(target, target)

resolve = get_resolve(); resolve.OpenPage("edit")
proj = resolve.GetProjectManager().GetCurrentProject()
tl = None
for i in range(1, proj.GetTimelineCount() + 1):
    t = proj.GetTimelineByIndex(i)
    if t.GetName() == tl_name:
        tl = t
if tl is None:
    raise SystemExit(f"[step6] timeline '{tl_name}' not found")
proj.SetCurrentTimeline(tl)

items = []
for tr in range(1, tl.GetTrackCount("video") + 1):
    items += (tl.GetItemListInTrack("video", tr) or [])
print(f"[step6] timeline '{tl_name}': {len(items)} clips")

# ---- static zoom on the mvi* clips ----------------------------------------
zoomed = 0
for it in items:
    if it.GetName().upper().startswith(prefixes):
        it.SetProperty("ZoomGang", True)
        it.SetProperty("ZoomX", mvi_zoom); it.SetProperty("ZoomY", mvi_zoom)
        zoomed += 1
print(f"[step6] zoomed {zoomed} mvi* clips to {mvi_zoom:.0%}")

# ---- flag a deterministic random subset for Dynamic Zoom ------------------
rng = random.Random(seed)
k = round(frac * len(items))
subset = rng.sample(items, k) if k else []
for it in subset:
    it.SetProperty("DynamicZoomEase", ease)
    it.SetClipColor(flag_color)
print(f"[step6] flagged {len(subset)} clips ({frac:.0%}) '{flag_color}' with "
      f"'{[e for e,v in EASE.items() if v==ease][0]}' Dynamic Zoom ease")
print(f"[step6] TO ENABLE: on '{tl_name}', select the {flag_color} clips, and in the "
      f"Inspector turn on Dynamic Zoom (ease is preset). Or enable it on one clip, "
      f"copy it, select the rest, and Paste Attributes > Dynamic Zoom.")
resolve.GetProjectManager().SaveProject()
print("[step6] done.")
