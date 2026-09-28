"""Captions: per-clip word timings, text corrections, chunking and caption/label images."""
import difflib
import re
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

from .util import read_json, write_json, stable_hash, file_identity
from .whisper import transcribe_words


def clip_words(project, edit, clip):
    """Word timings of a clip, relative to its in-point (cached by source + range)."""
    sid = clip.get("audio_source", clip["source"])
    wav = project.audio_path(sid, 16000)
    key = stable_hash([file_identity(wav), clip["in"], clip["out"]])
    path = project.cache("words", f"{key}.json")
    words = read_json(path)
    if words is None:
        words = transcribe_words(wav, clip["in"], clip["out"], prompt=edit.get("captions", {}).get("prompt"))
        write_json(path, words, indent=None)
    return words


def _norm(w):
    return re.sub(r"[^\w']", "", w.lower())


def align_text(words, text):
    """Replace recognised words by a corrected text while keeping the timings."""
    new = text.split()
    old = [_norm(w[0]) for w in words]
    sm = difflib.SequenceMatcher(a=old, b=[_norm(w) for w in new], autojunk=False)
    out = [None] * len(new)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(j2 - j1):
                out[j1 + k] = [new[j1 + k], words[i1 + k][1], words[i1 + k][2]]
        elif i2 > i1:
            a, b = words[i1][1], words[i2 - 1][2]
            n = j2 - j1
            for k in range(n):
                out[j1 + k] = [new[j1 + k], a + (b - a) * k / n, a + (b - a) * (k + 1) / n]
    for k in range(len(out)):  # inserted words without a counterpart: squeeze next to neighbours
        if out[k] is None:
            prev_end = out[k - 1][2] if k and out[k - 1] else (words[0][1] if words else 0)
            out[k] = [new[k], prev_end, prev_end + 0.2]
    return out


def apply_replacements(words, replace):
    for w in words:
        for pat, rep in (replace or {}).items():
            w[0] = re.sub(pat, rep, w[0])
    return [w for w in words if w[0].strip()]


def chunk(words, max_chars=26, max_gap=0.6):
    chunks, cur = [], []
    for w in words:
        text = " ".join(x[0] for x in cur + [w])
        if cur and (len(text) > max_chars or w[1] - cur[-1][2] > max_gap):
            chunks.append(cur)
            cur = []
        cur.append(w)
        if re.search(r"[.?!]$", w[0]):
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)
    return [[c[0][1], c[-1][2] + 0.25, " ".join(x[0] for x in c).rstrip(".")] for c in chunks]


def clip_captions(project, edit, clip):
    """Caption events for a clip in clip-local output seconds: [[t0, t1, text], ...]."""
    cfg = edit.get("captions", {})
    cc = clip.get("captions") or {}
    if not cfg.get("enabled", True) or cc.get("off") or clip.get("mute"):
        return []
    if "items" in cc:  # manual captions in source time, e.g. speech over music
        ev = [[a - clip["in"], b - clip["in"], t] for t, a, b in cc["items"]]
    else:
        if clip.get("speed", 1) != 1:
            return []
        words = [list(w) for w in clip_words(project, edit, clip)]
        if cc.get("text"):
            words = align_text(words, cc["text"])
        words = apply_replacements(words, cfg.get("replace"))
        ev = chunk(words, project.style(edit)["captions"]["max_chars"])
    dur = clip["out"] - clip["in"]
    ev = [[max(0.0, a), min(dur, b), t] for a, b, t in ev if a < dur]
    for k in range(len(ev) - 1):
        ev[k][1] = min(ev[k][1], ev[k + 1][0])
    return ev


@lru_cache(maxsize=8)
def _font(path, index, size):
    return ImageFont.truetype(path, size, index=index)


def text_card(text, path, style, scale, kind="caption"):
    """Rounded dark box with white text; returns the image size."""
    cs = style["captions"]
    size = round({"caption": cs["size"], "label": style["labels"]["size"],
                  "overlay": style["overlays"]["size"]}[kind] * scale)
    font = _font(cs["font"], cs["font_index"], size)
    d = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    x0, y0, x1, y1 = d.textbbox((0, 0), text, font=font)
    px, py = (round(30 * scale), round(16 * scale)) if kind == "caption" else (round(22 * scale), round(12 * scale))
    w, h = x1 - x0 + 2 * px, y1 - y0 + 2 * py
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    dr.rounded_rectangle([0, 0, w - 1, h - 1], round(14 * scale), fill=(0, 0, 0, cs["box_alpha"]))
    dr.text((px - x0, py - y0), text, font=font, fill=(255, 255, 255, 255))
    im.save(path)
    return w, h
