"""Full render: segments (cached) -> concat -> audio -> mux, plus UI metadata."""
import fcntl
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import numpy as np

from ..captions import clip_words
from ..project import timeline, validate
from ..util import ffmpeg, log, write_json
from .audio import build_audio
from .segment import render_clip


def set_status(project, **kw):
    write_json(project.cache("status.json"), {"time": time.time(), **kw})


@contextmanager
def render_lock(project):
    f = open(project.cache("render.lock"), "w")
    fcntl.flock(f, fcntl.LOCK_EX)
    try:
        yield
    finally:
        fcntl.flock(f, fcntl.LOCK_UN)
        f.close()


def waveform(wav, per_second=20):
    with wave.open(str(wav)) as w:
        n, ch, sr = w.getnframes(), w.getnchannels(), w.getframerate()
        x = np.frombuffer(w.readframes(n), dtype=np.int16).reshape(-1, ch)[:, 0].astype(np.float32) / 32768
    hop = sr // per_second
    m = len(x) // hop
    return [round(float(v), 3) for v in np.abs(x[:m * hop]).reshape(m, hop).max(1)]


def render(project, mode="preview", jobs=3, out=None, variant=None):
    edit = project.load(variant)
    variant = edit["variant"]
    errs = validate(edit)
    errs += [f"music file not found: {m['file']}" for m in edit.get("music", [])
             if "file" in m and not project.media_path(m["file"]).exists()]
    if errs:
        raise SystemExit("edit.json invalid:\n  " + "\n  ".join(errs))
    with render_lock(project):
        t0 = time.time()
        clips = edit["clips"]
        done = [0]
        set_status(project, state="rendering", mode=mode, variant=variant, version=edit["version"], done=0,
                   total=len(clips))

        def one(c):
            seg, p = render_clip(project, edit, c, mode)
            done[0] += 1
            set_status(project, state="rendering", mode=mode, variant=variant, version=edit["version"],
                       done=done[0], total=len(clips))
            return seg, p

        try:
            with ThreadPoolExecutor(jobs) as ex:
                results = list(ex.map(one, clips))
            rdir = project.render_dir(variant)
            work = project.dir / "work"
            work.mkdir(exist_ok=True)
            tag = f"{variant}_{mode}"
            (work / f"segs_{tag}.txt").write_text("".join(f"file '{seg}'\n" for seg, _ in results))
            ffmpeg("-f", "concat", "-safe", "0", "-i", work / f"segs_{tag}.txt", "-c", "copy", work / f"video_{tag}.mp4")
            wav = build_audio(project, edit, work / f"audio_{tag}.wav")
            out = out or (rdir / ("preview.mp4" if mode == "preview" else f"final_v{edit['version']}.mp4"))
            tmp = out.with_suffix(".part.mp4")
            ffmpeg("-i", work / f"video_{tag}.mp4", "-i", wav, "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                   "-c:a", "aac", "-b:a", "192k" if mode == "final" else "128k", "-movflags", "+faststart",
                   "-shortest", tmp)
            tmp.rename(out)
            if mode == "preview":
                write_ui_meta(project, edit, results, wav)
        except Exception as ex:
            set_status(project, state="error", mode=mode, variant=variant, version=edit["version"],
                       message=str(ex)[-800:])
            raise
        set_status(project, state="idle", mode=mode, variant=variant, version=edit["version"],
                   seconds=round(time.time() - t0, 1))
        log(f"rendered {out} in {time.time() - t0:.1f}s")
        return out


def spoken_text(project, edit, c, p):
    if p["captions"]:
        return " ".join(t for _, _, t in p["captions"])
    if c.get("mute") or c.get("speed", 1) != 1:
        return ""
    return " ".join(w[0] for w in clip_words(project, edit, c))


def write_ui_meta(project, edit, results, wav):
    tl = timeline(edit)
    thumbs = project.cache("thumbs", "x").parent
    for row, c, (seg, p) in zip(tl, edit["clips"], results):
        th = thumbs / f"{p['key']}.jpg"
        if not th.exists():
            ffmpeg("-ss", f"{(row['end'] - row['start']) / 2:.3f}", "-i", seg, "-frames:v", "1",
                   "-vf", "scale=240:-2", "-q:v", "4", th)
        row.update(thumb=f"{p['key']}.jpg", layout=c.get("layout", "full"), source=c["source"],
                   camera=c.get("camera"), speed=c.get("speed", 1), mute=bool(c.get("mute")),
                   label=c.get("label"), why=c.get("why", ""),
                   text=c.get("text") or spoken_text(project, edit, c, p),
                   **{"in": c["in"], "out": c["out"]}, captions=p["captions"])
    write_json(project.render_dir(edit["variant"]) / "timeline.json",
               {"variant": edit["variant"], "version": edit["version"], "title": edit.get("title", ""), "duration": tl[-1]["end"] if tl else 0,
                "fps": edit["output"]["fps"], "clips": tl, "waveform": waveform(wav)}, indent=None)
