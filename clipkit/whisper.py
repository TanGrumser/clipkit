"""whisper.cpp wrapper. Word timings are taken from short clips, where they are far
more reliable than on long files (long-file timings drift at segment starts)."""
import json
import tempfile
from pathlib import Path

from .util import ffmpeg, model_path, run

PROMPT = "acubemy, Claude, SDK, GitHub, plugins."


def _cli(wav, out_base, extra, prompt=None):
    args = ["whisper-cli", "-m", model_path("whisper"), "-f", wav, "-l", "en", "-np", "-oj", "-of", out_base, *extra]
    if prompt:
        args += ["--prompt", prompt]
    run(args, capture=True)
    return json.loads(Path(f"{out_base}.json").read_text())["transcription"]


def transcribe_segments(wav16, prompt=PROMPT):
    """Sentence-level transcript of a whole file, with VAD to suppress hallucinations in silence."""
    with tempfile.TemporaryDirectory() as td:
        rows = _cli(wav16, f"{td}/t", ["--vad", "-vm", model_path("vad")], prompt)
    return [{"start": r["offsets"]["from"] / 1000, "end": r["offsets"]["to"] / 1000, "text": r["text"].strip()}
            for r in rows if r["text"].strip()]


def transcribe_words(wav16, a, b, prompt=PROMPT):
    """Word timings for the window [a, b] of a 16 kHz wav, relative to a."""
    with tempfile.TemporaryDirectory() as td:
        clip = f"{td}/c.wav"
        ffmpeg("-ss", f"{a:.3f}", "-to", f"{b:.3f}", "-i", wav16, "-af", "apad=pad_dur=0.5", clip)
        rows = _cli(clip, f"{td}/w", ["-ml", "1", "-sow"], prompt)
    words = []
    for r in rows:
        w = r["text"].strip()
        if w:
            words.append([w, r["offsets"]["from"] / 1000, min(b - a, r["offsets"]["to"] / 1000)])
    return words


def say(wav16, windows, join=False):
    """Plain text of one or more windows; with join=True they are concatenated first
    (to hear exactly what a sequence of cuts will sound like)."""
    with tempfile.TemporaryDirectory() as td:
        outs = []
        groups = [windows] if join else [[w] for w in windows]
        for gi, grp in enumerate(groups):
            fc = "".join(f"[0]atrim={a}:{b},asetpts=N/SR/TB[a{i}];" for i, (a, b) in enumerate(grp))
            fc += "".join(f"[a{i}]" for i in range(len(grp))) + f"concat=n={len(grp)}:v=0:a=1,apad=pad_dur=1[o]"
            clip = f"{td}/s{gi}.wav"
            ffmpeg("-i", wav16, "-filter_complex", fc, "-map", "[o]", clip)
            r = run(["whisper-cli", "-m", model_path("whisper"), "-f", clip, "-l", "en", "-nt", "-np"], capture=True)
            outs.append((grp, " ".join(r.stdout.split())))
        return outs
