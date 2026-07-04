#!/usr/bin/env python3
"""
step4_apply_grade.py — the *scriptable* slice of the color pass.

The API cannot build node trees, so NR + sharpen live in a hand-built reference
grade (see SKILL.md) that you apply once via the GUI "Apply Grade to All Clips".
What IS scriptable — and what this does across every timeline clip:
  * a shared look LUT (optional, config: look_lut = "/path/to.cube")
  * a base CDL: +contrast and lifted shadows (your +10% / +10% ask, approximated)
Run AFTER the grade template exists so this only tops up the primary.
"""
import sys, os
from resolve_lib import load_config, get_resolve

cfg = load_config(sys.argv[1] if len(sys.argv) > 1 else "config_atxmjune.toml")
CONTRAST = 1.10   # +10% around mid
SHADOW_LIFT = 0.02
GAMMA = 0.96      # <1 lifts shadows/mids slightly
look_lut = cfg.get("look_lut")

resolve = get_resolve()
resolve.OpenPage("color")
proj = resolve.GetProjectManager().GetCurrentProject()
tl = proj.GetCurrentTimeline()

slope = f"{CONTRAST:.4f} {CONTRAST:.4f} {CONTRAST:.4f}"
offset = f"{SHADOW_LIFT:.4f} {SHADOW_LIFT:.4f} {SHADOW_LIFT:.4f}"
power = f"{GAMMA:.4f} {GAMMA:.4f} {GAMMA:.4f}"

n = 0
for track in range(1, tl.GetTrackCount("video") + 1):
    for it in (tl.GetItemListInTrack("video", track) or []):
        try:
            if look_lut:
                it.SetLUT(1, look_lut)
            it.SetCDL({"NodeIndex": "1", "Slope": slope, "Offset": offset,
                       "Power": power, "Saturation": "1.0"})
            n += 1
        except Exception as e:
            print(f"[step4]  ! {it.GetName()}: {e}")
print(f"[step4] applied base CDL (+contrast/+shadows"
      f"{', look LUT' if look_lut else ''}) to {n} clips")
print("[step4] NOTE: apply NR + sharpen via GUI 'Apply Grade to All Clips' from the template clip.")
