"""Builds the full audio track sample-exactly from the clip list."""
from ..project import clip_frames
from ..util import ffmpeg


def build_audio(project, edit, out):
    fps = edit["output"]["fps"]
    style = project.style(edit)
    sids = sorted({c.get("audio_source", c["source"]) for c in edit["clips"] if not c.get("mute")})
    idx = {s: i for i, s in enumerate(sids)}
    args, fc, labels = [], [], []
    for s in sids:
        args += ["-i", project.audio_path(s)]
    for i, c in enumerate(edit["clips"]):
        d = clip_frames(c, fps) / fps
        speed = c.get("speed", 1)
        if c.get("mute") or speed > 2:
            fc.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{d:.6f}[x{i}]")
        else:
            fade = c.get("fade", 0.02)
            tempo = f",atempo={speed}" if speed != 1 else ""
            gain = f",volume={c['gain']}dB" if c.get("gain") else ""
            fc.append(f"[{idx[c.get('audio_source', c['source'])]}:a]atrim={c['in']:.6f}:{c['in'] + d * speed:.6f},"
                      f"asetpts=N/SR/TB{tempo}{gain},apad,atrim=0:{d:.6f},"
                      f"afade=t=in:d={fade},afade=t=out:st={max(0, d - fade):.6f}:d={fade}[x{i}]")
        labels.append(f"[x{i}]")
    fc.append("".join(labels) + f"concat=n={len(labels)}:v=0:a=1,{style['audio']['chain']}[out]")
    if not sids:
        args = []
    ffmpeg(*args, "-filter_complex", ";".join(fc), "-map", "[out]", "-ar", "48000", "-c:a", "pcm_s16le", out)
    return out
