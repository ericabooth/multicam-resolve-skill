#!/usr/bin/env python3
"""
random_cuts.py — razor the whole timeline stack at randomized intervals.

Resolve's scripting API has no razor/split call (verified through v21; the
davinci-resolve-mcp wrapper has none either, for the same reason). So this
script rebuilds the timeline instead: it reads every item on every track,
picks global cut points spaced Uniform(min_gap, max_gap) seconds apart, and
re-appends each clip as ranged segments split at those points — same track,
same position, same source frames. The result is a new '<name>_CUTS' timeline
where every clip on every layer is broken at the same marks (a razor through
the whole stack), with the original timeline left untouched.

Carried over per segment: source range, track, position, enabled state, clip
color, inspector properties (zoom/pan/etc.), and the color grade (CopyGrades).
Not carried: transitions, and title/generator items that have no media pool
item (reported, not silently dropped).
"""
from __future__ import annotations
import argparse, os, random, sys


# ---------------------------------------------------------------- connection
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


def find_timeline(proj, name: str | None):
    if not name:
        tl = proj.GetCurrentTimeline()
        if tl is None:
            raise RuntimeError("No current timeline. Open one or pass --timeline NAME.")
        return tl
    for i in range(1, proj.GetTimelineCount() + 1):
        tl = proj.GetTimelineByIndex(i)
        if tl and tl.GetName() == name:
            return tl
    raise RuntimeError(f"Timeline '{name}' not found in this project.")


def source_start(item) -> int:
    """Source in-point of a timeline item, in media-pool-clip frames."""
    try:
        s = item.GetSourceStartFrame()          # Resolve 18.6+
        if s is not None:
            return int(s)
    except Exception:
        pass
    return int(item.GetLeftOffset() or 0)       # older fallback


def collect(tl, track_type: str):
    """All items on all tracks of one type, with placement + source info."""
    out = []
    for ti in range(1, tl.GetTrackCount(track_type) + 1):
        for it in (tl.GetItemListInTrack(track_type, ti) or []):
            out.append({
                "item": it, "mpi": it.GetMediaPoolItem(),
                "start": int(it.GetStart()), "end": int(it.GetEnd()),  # end EXCLUSIVE
                "src": source_start(it), "track": ti, "name": it.GetName(),
            })
    return out


def tc(frame: int, fps: float) -> str:
    s, f = divmod(int(frame), int(round(fps)))
    h, s = divmod(s, 3600); m, s = divmod(s, 60)
    return f"{h:02d}:{m:02d}:{s:02d}:{f:02d}"


# ------------------------------------------------------------------ planning
def plan_cuts(t0: int, t1: int, fps: float, min_gap: float, max_gap: float,
              rng: random.Random) -> list[int]:
    """Global cut frames in (t0, t1), gaps ~ Uniform(min_gap, max_gap) seconds.
    Seconds are accumulated as floats and converted once per cut, so rounding
    never drifts the average gap."""
    cuts, acc = [], 0.0
    while True:
        acc += rng.uniform(min_gap, max_gap)
        f = t0 + int(round(acc * fps))
        if f >= t1:
            return cuts
        cuts.append(f)


def split_items(items, cuts: list[int], min_seg_f: int, do_cut: bool):
    """Per-track segment dicts for AppendToTimeline. Items with no media pool
    item (titles/generators) can't be re-appended -> returned as skipped."""
    segs, skipped = [], []
    for rec in items:
        if rec["mpi"] is None:
            skipped.append(rec)
            continue
        pts = {rec["start"], rec["end"]}
        if do_cut:
            for c in cuts:
                # don't leave a sliver shorter than min_seg on either side
                if rec["start"] + min_seg_f <= c <= rec["end"] - min_seg_f:
                    pts.add(c)
        pts = sorted(pts)
        for a, b in zip(pts, pts[1:]):
            segs.append({"rec": rec, "a": a, "b": b})
    return segs, skipped


def seg_dict(seg, media_type: int, shift: int = 0):
    rec = seg["rec"]
    return {"mediaPoolItem": rec["mpi"],
            "startFrame": rec["src"] + (seg["a"] - rec["start"]),
            "endFrame":   rec["src"] + (seg["b"] - rec["start"]),  # EXCLUSIVE
            "trackIndex": rec["track"], "recordFrame": seg["a"] + shift,
            "mediaType": media_type}


# ------------------------------------------------------------------- rebuild
def ensure_tracks(tl, track_type: str, n: int, src_tl):
    while tl.GetTrackCount(track_type) < n:
        if track_type == "audio":
            sub = None
            try:
                sub = src_tl.GetTrackSubType("audio", tl.GetTrackCount("audio") + 1)
            except Exception:
                pass
            (tl.AddTrack("audio", sub) if sub else tl.AddTrack("audio"))
        else:
            tl.AddTrack(track_type)


def copy_item_extras(src_item, new_items):
    """Enabled state, clip color, inspector properties, grade -> each segment."""
    try:
        if src_item.GetClipEnabled() is False:
            for ni in new_items:
                ni.SetClipEnabled(False)
    except Exception:
        pass
    try:
        col = src_item.GetClipColor()
        if col:
            for ni in new_items:
                ni.SetClipColor(col)
    except Exception:
        pass
    try:
        props = src_item.GetProperty() or {}
        for ni in new_items:
            have = ni.GetProperty() or {}
            for k, v in props.items():
                if have.get(k) == v:
                    continue            # only set diffs — thousands fewer API calls
                try:
                    ni.SetProperty(k, v)
                except Exception:
                    pass
    except Exception:
        pass
    try:
        src_item.CopyGrades(new_items)          # Resolve 18.5+
    except Exception:
        pass


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    p.add_argument("--timeline", help="source timeline name (default: current timeline)")
    p.add_argument("--min-gap", type=float, default=6.0, help="minimum seconds between cuts")
    p.add_argument("--max-gap", type=float, default=12.0, help="maximum seconds between cuts")
    p.add_argument("--min-segment", type=float, default=1.0,
                   help="skip a cut on a clip if it would leave a piece shorter than this")
    p.add_argument("--seed", type=int, help="RNG seed for a reproducible cut pattern")
    p.add_argument("--suffix", default="_CUTS", help="name suffix for the new timeline")
    p.add_argument("--cut-audio", action="store_true",
                   help="also razor audio tracks at the same marks (default: copy audio whole)")
    p.add_argument("--dry-run", action="store_true",
                   help="print the planned cut timecodes and per-track counts; change nothing")
    args = p.parse_args()
    if args.min_gap <= 0 or args.max_gap < args.min_gap:
        p.error("need 0 < min-gap <= max-gap")

    seed = args.seed if args.seed is not None else random.SystemRandom().randrange(10**9)
    rng = random.Random(seed)

    resolve = get_resolve()
    proj = resolve.GetProjectManager().GetCurrentProject()
    if proj is None:
        raise RuntimeError("No project open in Resolve.")
    src_tl = find_timeline(proj, args.timeline)
    fps = float(src_tl.GetSetting("timelineFrameRate"))
    min_seg_f = max(1, int(round(args.min_segment * fps)))

    vid = collect(src_tl, "video")
    aud = collect(src_tl, "audio")
    if not vid:
        raise RuntimeError("Source timeline has no video items.")
    t0 = min(r["start"] for r in vid)
    t1 = max(r["end"] for r in vid)

    cuts = plan_cuts(t0, t1, fps, args.min_gap, args.max_gap, rng)
    vsegs, vskip = split_items(vid, cuts, min_seg_f, do_cut=True)
    asegs, askip = split_items(aud, cuts, min_seg_f, do_cut=args.cut_audio)

    print(f"[cuts] source '{src_tl.GetName()}': {len(vid)} video items on "
          f"{src_tl.GetTrackCount('video')} tracks, {len(aud)} audio items; "
          f"{fps:g} fps, span {tc(t0, fps)}..{tc(t1, fps)}")
    print(f"[cuts] seed {seed}: {len(cuts)} cut marks, gaps {args.min_gap:g}-{args.max_gap:g}s "
          f"-> {len(vsegs)} video segments" +
          (f", {len(asegs)} audio segments" if args.cut_audio else ""))
    for rec in vskip + askip:
        print(f"[cuts] WARN: '{rec['name']}' (track {rec['track']}) has no media pool item "
              f"(title/generator?) — cannot be re-appended, left out of the new timeline")
    for rec in vid:
        try:
            spd = float(rec["item"].GetProperty("Speed") or 1.0)
            if abs(spd - 1.0) > 1e-6:
                print(f"[cuts] WARN: '{rec['name']}' is retimed ({spd:g}x); "
                      f"source ranges assume 100% speed — check this clip after the rebuild")
        except Exception:
            pass

    if args.dry_run:
        gaps = [(b - a) / fps for a, b in zip([t0] + cuts, cuts)]
        tail = (t1 - cuts[-1]) / fps if cuts else (t1 - t0) / fps
        print(f"[cuts] gap stats: min {min(gaps):.1f}s  avg {sum(gaps)/len(gaps):.1f}s  "
              f"max {max(gaps):.1f}s  (+{tail:.1f}s tail after the last mark)")
        shown = ", ".join(tc(c, fps) for c in cuts[:15])
        more = f" … (+{len(cuts) - 15} more)" if len(cuts) > 15 else ""
        print(f"[cuts] first marks: {shown}{more}")
        print("[cuts] dry run — nothing changed.")
        return

    # ---- fresh output timeline (source is never modified) ------------------
    mp = proj.GetMediaPool()
    new_name = src_tl.GetName() + args.suffix
    for i in range(1, proj.GetTimelineCount() + 1):
        t = proj.GetTimelineByIndex(i)
        if t and t.GetName() == new_name:
            mp.DeleteTimelines([t])
            break
    tl = mp.CreateEmptyTimeline(new_name)
    if tl is None:
        raise RuntimeError(f"Failed to create timeline '{new_name}'")
    proj.SetCurrentTimeline(tl)
    try:
        tl.SetStartTimecode(src_tl.GetStartTimecode())
    except Exception:
        pass
    ensure_tracks(tl, "video", src_tl.GetTrackCount("video"), src_tl)
    ensure_tracks(tl, "audio", src_tl.GetTrackCount("audio"), src_tl)

    # recordFrame is normally in the same absolute frame space as GetStart();
    # probe with the first segment and compensate if this Resolve disagrees.
    shift = 0
    probe = vsegs[0]
    got = mp.AppendToTimeline([seg_dict(probe, 1)]) or []
    if not got:
        raise RuntimeError("AppendToTimeline failed on the first segment — aborting "
                           "with the source timeline untouched.")
    delta = int(got[0].GetStart()) - probe["a"]
    if delta:
        print(f"[cuts] recordFrame offset detected ({delta:+d} frames) — compensating")
        tl.DeleteClips([got[0]])
        shift = -delta
        mp.AppendToTimeline([seg_dict(probe, 1, shift)])

    def append_batch(segs, media_type, prefix):
        """Batch-append a track's segments in one call; on shortfall, retry
        per-segment so failures can be named."""
        nonlocal fail
        if not segs:
            return
        got = mp.AppendToTimeline([seg_dict(s, media_type, shift) for s in segs]) or []
        if len(got) == len(segs):
            return
        print(f"[cuts] batch append came up short on {prefix} "
              f"({len(got)}/{len(segs)}) — retrying that track per segment")
        placed = {int(it.GetStart()) for it in got}
        for s in segs:
            if s["a"] + shift in placed:
                continue
            if not mp.AppendToTimeline([seg_dict(s, media_type, shift)]):
                fail += 1
                print(f"[cuts] WARN: append failed for '{s['rec']['name']}' "
                      f"{prefix} @ {tc(s['a'] + shift, fps)}")

    fail = 0
    by_track_segs: dict[tuple[int, int], list] = {}
    for seg in vsegs[1:]:                       # [0] was the probe, already placed
        by_track_segs.setdefault((1, seg["rec"]["track"]), []).append(seg)
    for seg in asegs:
        by_track_segs.setdefault((2, seg["rec"]["track"]), []).append(seg)
    for (media_type, ti), segs in sorted(by_track_segs.items()):
        append_batch(segs, media_type, f"{'V' if media_type == 1 else 'A'}{ti}")

    # ---- carry per-clip state onto the segments ----------------------------
    for track_type, segs in (("video", vsegs), ("audio", asegs)):
        by_track: dict[int, dict[int, object]] = {}
        for ti in range(1, tl.GetTrackCount(track_type) + 1):
            by_track[ti] = {int(it.GetStart()): it
                            for it in (tl.GetItemListInTrack(track_type, ti) or [])}
        by_src: dict[int, list] = {}
        for seg in segs:
            ni = by_track.get(seg["rec"]["track"], {}).get(seg["a"] + shift)
            if ni is not None:
                by_src.setdefault(id(seg["rec"]["item"]), (seg["rec"]["item"], []))
                by_src[id(seg["rec"]["item"])][1].append(ni)
        for src_item, new_items in by_src.values():
            copy_item_extras(src_item, new_items)

    resolve.GetProjectManager().SaveProject()
    n = sum(len(tl.GetItemListInTrack("video", i) or [])
            for i in range(1, tl.GetTrackCount("video") + 1))
    print(f"[cuts] '{new_name}' built: {n} video segments across "
          f"{tl.GetTrackCount('video')} tracks ({len(cuts)} marks, seed {seed}"
          + (f", {fail} appends failed" if fail else "") + ")")
    print(f"[cuts] source timeline '{src_tl.GetName()}' untouched. done.")


if __name__ == "__main__":
    main()
