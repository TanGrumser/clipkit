"""Project folder model: edit.json (sources + variants), comments.json and the .clipkit cache.

edit.json holds shared sources/defaults and one or more *variants*. Each variant is a full,
independent timeline (clips, output, music, overrides). Variants replace version control:
duplicate a variant before a bigger change, or keep one per platform.
Most code works on a *resolved* variant: a flat dict with sources, output, style,
captions, clips, music, version and variant name.
"""
import copy
import re
import time
from pathlib import Path

from .util import LIBRARY, read_json, write_json, stable_hash

SCHEMA = 2
SHARED_KEYS = ("title", "sources", "style", "captions")

DEFAULT_STYLE = {
    "background": "#0d0f12",
    "pip": {"camera_width": 440, "screen_width": 560, "margin": 28, "radius": 18},
    "captions": {"font": "/System/Library/Fonts/HelveticaNeue.ttc", "font_index": 1, "size": 54,
                 "max_chars": 26, "bottom": 70, "box_alpha": 170},
    "labels": {"size": 34},
    "overlays": {"size": 36, "margin": 44},
    "audio": {"voice": "highpass=f=80,afftdn=nf=-30:tn=1,acompressor=threshold=-24dB:ratio=3:attack=10:release=150",
              "master": "loudnorm=I=-16:TP=-1.5:LRA=9"},
}


def deep_merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def upgrade(raw):
    """schema 1 (single timeline) -> schema 2 (variants)."""
    if "variants" in raw:
        return raw
    variant = {k: raw.pop(k) for k in ("output", "clips") if k in raw}
    variant["version"] = raw.pop("version", 1)
    raw["schema"] = SCHEMA
    raw["active"] = "main"
    raw["variants"] = {"main": variant}
    return raw


def resolve(raw, name):
    if name not in raw["variants"]:
        raise SystemExit(f"unknown variant '{name}' (available: {', '.join(raw['variants'])})")
    v = raw["variants"][name]
    return {
        "variant": name,
        "title": v.get("title", raw.get("title", "")),
        "sources": raw["sources"],
        "output": v["output"],
        "style": deep_merge(raw.get("style", {}), v.get("style")),
        "captions": deep_merge(raw.get("captions", {}), v.get("captions")),
        "clips": v["clips"],
        "music": v.get("music", []),
        "version": v.get("version", 1),
    }


def valid_variant_name(name):
    return bool(re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,31}", name or ""))


class Project:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.dir = self.root / ".clipkit"
        self.edit_path = self.root / "edit.json"
        self.comments_path = self.root / "comments.json"
        self.history_path = self.root / "history.json"
        self.renders = self.root / "renders"

    @classmethod
    def find(cls, start="."):
        p = Path(start).resolve()
        for d in [p, *p.parents]:
            if (d / "edit.json").exists():
                return cls(d)
        raise SystemExit("no edit.json found here or in parent folders (run `clipkit init`)")

    # ---- paths -------------------------------------------------------------
    def cache(self, *parts):
        p = self.dir.joinpath(*parts)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def render_dir(self, variant):
        d = self.renders / variant
        d.mkdir(parents=True, exist_ok=True)
        return d

    def source_path(self, sid, edit=None):
        src = (edit or self.load_raw())["sources"][sid]
        p = Path(src["path"])
        return p if p.is_absolute() else self.root / p

    def media_path(self, path):
        """Project-relative, absolute, or "lib:<path>" inside the shared library."""
        if path.startswith("lib:"):
            return LIBRARY / path[4:]
        p = Path(path).expanduser()
        return p if p.is_absolute() else self.root / p

    def proxy_path(self, sid):
        return self.cache("proxy", f"{sid}.mp4")

    def audio_path(self, sid, rate=48000):
        return self.cache("audio", f"{sid}.wav" if rate == 48000 else f"{sid}.{rate // 1000}k.wav")

    # ---- edit.json -----------------------------------------------------------
    def load_raw(self):
        raw = read_json(self.edit_path)
        if raw is None:
            raise SystemExit(f"{self.edit_path} missing")
        return upgrade(raw)

    def active(self, raw=None):
        return (raw or self.load_raw()).get("active") or next(iter((raw or self.load_raw())["variants"]))

    def load(self, variant=None):
        """Resolved variant (default: the active one)."""
        raw = self.load_raw()
        return resolve(raw, variant or self.active(raw))

    def style(self, edit):
        return deep_merge(DEFAULT_STYLE, edit.get("style"))

    def save_raw(self, raw, note=None, author="claude", only=None):
        """Write edit.json and bump the version of every variant whose resolved content changed
        since its last history entry (this also catches direct edits of the file)."""
        hist = read_json(self.history_path, [])
        last = {}
        for h in hist:
            last[h.get("variant", "main")] = h
        bumped = {}
        for name, v in raw["variants"].items():
            if only and name not in only:
                continue
            r = resolve(raw, name)
            r.pop("version")
            h = stable_hash(r)
            if last.get(name, {}).get("hash") == h:
                continue
            v["version"] = last[name]["version"] + 1 if name in last else v.get("version", 1)
            hist.append({"variant": name, "version": v["version"], "time": int(time.time()),
                         "author": author, "note": note or "", "hash": h})
            bumped[name] = v["version"]
        write_json(self.edit_path, raw)
        if bumped:
            write_json(self.history_path, hist)
        return bumped

    def fork(self, raw, src, name, note=None):
        if not valid_variant_name(name):
            raise SystemExit("variant names: lowercase letters, digits, - and _ (max 32)")
        if name in raw["variants"]:
            raise SystemExit(f"variant '{name}' exists")
        v = copy.deepcopy(raw["variants"][src])
        v["version"] = 1
        v["forked_from"] = {"variant": src, "version": raw["variants"][src].get("version", 1)}
        raw["variants"][name] = v
        self.save_raw(raw, note=note or f"duplicated from {src} v{v['forked_from']['version']}", only=[name])
        return v

    # ---- comments ------------------------------------------------------------
    def load_comments(self):
        return read_json(self.comments_path, {"round": 1, "comments": []})

    def save_comments(self, data):
        write_json(self.comments_path, data)


# ---- timing -------------------------------------------------------------------
def clip_frames(clip, fps):
    return max(1, round((clip["out"] - clip["in"]) / clip.get("speed", 1) * fps))


def timeline(edit):
    """Clip positions on the output timeline (frame-exact)."""
    fps = edit["output"]["fps"]
    t, rows = 0, []
    for c in edit["clips"]:
        n = clip_frames(c, fps)
        rows.append({"id": c["id"], "start": t / fps, "end": (t + n) / fps, "frames": n})
        t += n
    return rows


def map_time(edit, from_sid, t, to_sid):
    """Convert a time in one source to another source of the same sync group.
    Convention: group_time = source_time + sync.offset."""
    a = edit["sources"][from_sid].get("sync") or {"group": from_sid, "offset": 0}
    b = edit["sources"][to_sid].get("sync") or {"group": to_sid, "offset": 0}
    if a["group"] != b["group"]:
        raise ValueError(f"{from_sid} and {to_sid} are not synced (groups {a['group']} / {b['group']})")
    return t + a["offset"] - b["offset"]


def validate(edit):
    errs = []
    ids = set()
    for c in edit.get("clips", []):
        cid = c.get("id")
        if cid in ids:
            errs.append(f"duplicate clip id {cid}")
        ids.add(cid)
        if c.get("source") not in edit["sources"]:
            errs.append(f"{cid}: unknown source {c.get('source')}")
        if c.get("out", 0) <= c.get("in", 0):
            errs.append(f"{cid}: out <= in")
        if c.get("music") not in (None, "duck", "full", "off"):
            errs.append(f"{cid}: music must be duck | full | off")
        cam = c.get("camera")
        if cam:
            if cam not in edit["sources"]:
                errs.append(f"{cid}: unknown camera {cam}")
            else:
                try:
                    map_time(edit, c["source"], c["in"], cam)
                except ValueError as ex:
                    errs.append(f"{cid}: {ex}")
    for m in edit.get("music", []):
        if "file" not in m:
            errs.append("music entry without 'file'")
    return errs


def next_clip_id(edit):
    nums = [int(c["id"][1:]) for c in edit["clips"] if c["id"][1:].isdigit()]
    return f"c{(max(nums) + 1) if nums else 1:02d}"
