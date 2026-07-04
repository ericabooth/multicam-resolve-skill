"""
resolve_lib.py — thin, well-behaved wrapper over the DaVinci Resolve scripting API.
"""
from __future__ import annotations
import os, sys, tomllib


def load_config(path: str) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)


def get_resolve():
    """Connect to a *running* Resolve and return the Resolve object."""
    api = os.environ.get("RESOLVE_SCRIPT_API",
        "/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting")
    lib = os.environ.get("RESOLVE_SCRIPT_LIB",
        "/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Libraries/Fusion/fusionscript.so")
    os.environ["RESOLVE_SCRIPT_API"] = api
    os.environ["RESOLVE_SCRIPT_LIB"] = lib
    mods = os.path.join(api, "Modules")
    if mods not in sys.path:
        sys.path.append(mods)
    import DaVinciResolveScript as dvr
    r = dvr.scriptapp("Resolve")
    if r is None:
        raise RuntimeError("Could not connect to DaVinci Resolve. Is it running, "
                           "and is Preferences > System > General > "
                           "'External scripting using' set to Local?")
    return r


def fps_float(cfg: dict) -> float:
    return float(cfg["fps"])


def open_or_create_project(resolve, name: str):
    pm = resolve.GetProjectManager()
    proj = pm.GetCurrentProject()
    if proj and proj.GetName() == name:
        return pm, proj
    proj = pm.LoadProject(name) or pm.CreateProject(name)
    if proj is None:
        raise RuntimeError(f"Failed to open or create project '{name}'")
    return pm, proj


def apply_timeline_settings(proj, cfg: dict):
    """Must run BEFORE creating the timeline."""
    proj.SetSetting("timelineResolutionWidth", str(cfg["width"]))
    proj.SetSetting("timelineResolutionHeight", str(cfg["height"]))
    proj.SetSetting("timelineFrameRate", f'{cfg["fps"]:.3f}')
    proj.SetSetting("timelinePlaybackFrameRate", f'{cfg["fps"]:.3f}')
    proj.SetSetting("timelineDropFrameTimecode", "1" if cfg.get("drop_frame") else "0")


def import_media(resolve, proj, paths: list[str]):
    """Import files into the media pool; return {basename: MediaPoolItem}.
    Uses MediaPool.ImportMedia (AddItemListToMediaPool proved unreliable here)."""
    mp = proj.GetMediaPool()
    items = mp.ImportMedia(paths) or []
    return mp, {it.GetName(): it for it in items}


def fresh_project(pm, name: str):
    """Delete any existing project of this name and create a clean one."""
    if name in (pm.GetProjectListInCurrentFolder() or []):
        pm.CreateProject("__scratch__")      # switch away so the target isn't current
        pm.DeleteProject(name)
        pm.DeleteProject("__scratch__")
    proj = pm.CreateProject(name)
    if proj is None:
        raise RuntimeError(f"Failed to create project '{name}'")
    return proj


def ensure_video_tracks(timeline, n: int):
    while timeline.GetTrackCount("video") < n:
        timeline.AddTrack("video")


def frames(seconds: float, fps: float) -> int:
    return int(round(seconds * fps))
