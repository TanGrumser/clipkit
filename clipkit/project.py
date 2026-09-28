"""Project folder model: edit.json (timeline), comments.json and the .clipkit cache."""
import copy
import subprocess
import time
from pathlib import Path

from .util import read_json, write_json, stable_hash

SCHEMA = 1

DEFAULT_STYLE = {
    "background": "#0d0f12",
    "pip": {"camera_width": 440, "screen_width": 560, "margin": 28, "radius": 18},
    "captions": {"font": "/System/Library/Fonts/HelveticaNeue.ttc", "font_index": 1, "size": 54,
                 "max_chars": 26, "bottom": 70, "box_alpha": 170},
    "labels": {"size": 34},
    "audio": {"chain": "highpass=f=80,afftdn=nf=-30:tn=1,acompressor=threshold=-24dB:ratio=3:attack=10:release=150,"
                       "loudnorm=I=-16:TP=-1.5:LRA=9"},
}

PROJECT_GITIGNORE = """# only the edit state is versioned, never media or caches
*
!.gitignore
!edit.json
!comments.json
!history.json
"""


def deep_merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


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

    def source_path(self, sid, edit=None):
        src = (edit or self.load())["sources"][sid]
        p = Path(src["path"])
        return p if p.is_absolute() else self.root / p

    def proxy_path(self, sid):
        return self.cache("proxy", f"{sid}.mp4")

    def audio_path(self, sid, rate=48000):
        return self.cache("audio", f"{sid}.wav" if rate == 48000 else f"{sid}.{rate // 1000}k.wav")

    # ---- edit.json -----------------------------------------------------------
    def load(self):
        e = read_json(self.edit_path)
        if e is None:
            raise SystemExit(f"{self.edit_path} missing")
        return e

    def style(self, edit=None):
        return deep_merge(DEFAULT_STYLE, (edit or self.load()).get("style"))

    def save(self, edit, note=None, author="claude"):
        """Write edit.json. The version is bumped whenever the content differs from the last
        recorded version, which also catches direct edits of the file."""
        hist = read_json(self.history_path, [])
        h = content_hash(edit)
        if hist and hist[-1].get("hash") == h:
            if not self.edit_path.exists() or content_hash(self.load()) != h:
                write_json(self.edit_path, edit)
            return edit.get("version", hist[-1]["version"])
        edit["version"] = (hist[-1]["version"] if hist else 0) + 1
        write_json(self.edit_path, edit)
        hist.append({"version": edit["version"], "time": int(time.time()), "author": author,
                     "note": note or "", "hash": h})
        write_json(self.history_path, hist)
        return edit["version"]

    def commit(self, message):
        if not (self.root / ".git").exists():
            return
        subprocess.run(["git", "add", "-A"], cwd=self.root, capture_output=True)
        subprocess.run(["git", "commit", "-q", "-m", message], cwd=self.root, capture_output=True)

    # ---- comments ------------------------------------------------------------
    def load_comments(self):
        return read_json(self.comments_path, {"round": 1, "comments": []})

    def save_comments(self, data):
        write_json(self.comments_path, data)


def content_hash(edit):
    e = {k: v for k, v in edit.items() if k != "version"}
    return stable_hash(e)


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
        cam = c.get("camera")
        if cam:
            if cam not in edit["sources"]:
                errs.append(f"{cid}: unknown camera {cam}")
            else:
                try:
                    map_time(edit, c["source"], c["in"], cam)
                except ValueError as ex:
                    errs.append(f"{cid}: {ex}")
    return errs


def next_clip_id(edit):
    nums = [int(c["id"][1:]) for c in edit["clips"] if c["id"][1:].isdigit()]
    return f"c{(max(nums) + 1) if nums else 1:02d}"
