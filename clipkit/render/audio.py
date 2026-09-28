"""Builds the full audio track sample-exactly from the clip list, plus optional music.

Music level per clip (clip["music"]): "full", "duck" or "off". Default: "duck" for clips
with audible speech, "full" for muted / fast-forwarded clips. Transitions are ramped.
"""
import wave

import numpy as np

from ..project import clip_frames, timeline
from ..util import ffmpeg

ENV_RATE = 1000  # envelope samples per second, upsampled by ffmpeg


def clip_music_level(c):
    if c.get("music"):
        return c["music"]
    silent = c.get("mute") or c.get("speed", 1) > 2
    return "full" if silent else "duck"


def music_envelope(edit, m, path):
    """Gain curve (linear) for one music entry, written as a mono wav."""
    tl = timeline(edit)
    total = tl[-1]["end"] if tl else 0
    n = int(total * ENV_RATE) + 1
    levels = {"full": 1.0, "duck": 10 ** (m.get("duck", -12) / 20), "off": 0.0}
    target = np.ones(n, dtype=np.float32)
    for row, c in zip(tl, edit["clips"]):
        target[int(row["start"] * ENV_RATE):int(row["end"] * ENV_RATE) + 1] = levels[clip_music_level(c)]
    ramp = max(1, int(m.get("ramp", 0.4) * ENV_RATE))
    k = np.ones(ramp, dtype=np.float32) / ramp
    env = np.convolve(np.pad(target, (ramp // 2, ramp - ramp // 2 - 1), mode="edge"), k, mode="valid")[:n]
    fi, fo = int(m.get("fade_in", 1.0) * ENV_RATE), int(m.get("fade_out", 2.0) * ENV_RATE)
    if fi:
        env[:fi] *= np.linspace(0, 1, fi)
    if fo:
        env[-fo:] *= np.linspace(1, 0, fo)
    with wave.open(str(path), "w") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(ENV_RATE)
        w.writeframes((np.clip(env, 0, 1) * 32767).astype(np.int16).tobytes())
    return total


def build_audio(project, edit, out):
    fps = edit["output"]["fps"]
    style = project.style(edit)["audio"]
    voice_chain = style.get("voice") or style.get("chain", "anull")
    master_chain = style.get("master") or "anull"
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
                      f"aformat=sample_rates=48000:channel_layouts=stereo,"
                      f"afade=t=in:d={fade},afade=t=out:st={max(0, d - fade):.6f}:d={fade}[x{i}]")
        labels.append(f"[x{i}]")
    fc.append("".join(labels) + f"concat=n={len(labels)}:v=0:a=1,{voice_chain}[voice]")
    mix = ["[voice]"]
    n_in = len(sids)
    for k, m in enumerate(edit.get("music", [])):
        env_path = project.cache("work", f"music_env_{edit['variant']}_{k}.wav")
        total = music_envelope(edit, m, env_path)
        args += ["-stream_loop", "-1", "-i", project.media_path(m["file"]), "-i", env_path]
        mi, ei = n_in, n_in + 1
        n_in += 2
        fc.append(f"[{mi}:a]atrim={m.get('start', 0):.3f}:{m.get('start', 0) + total:.3f},asetpts=N/SR/TB,"
                  f"aformat=sample_rates=48000:channel_layouts=stereo,volume={m.get('gain', -16)}dB[mus{k}]")
        fc.append(f"[{ei}:a]aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo[env{k}]")
        fc.append(f"[mus{k}][env{k}]amultiply[m{k}]")
        mix.append(f"[m{k}]")
    if len(mix) > 1:
        fc.append("".join(mix) + f"amix=inputs={len(mix)}:normalize=0:duration=first,{master_chain}[out]")
    else:
        fc.append(f"[voice]{master_chain}[out]")
    ffmpeg(*args, "-filter_complex", ";".join(fc), "-map", "[out]", "-ar", "48000", "-c:a", "pcm_s16le", out)
    return out
