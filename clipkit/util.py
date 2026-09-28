import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

CACHE_HOME = Path(os.environ.get("CLIPKIT_HOME", Path.home() / ".cache" / "clipkit"))
LIBRARY = Path(os.environ.get("CLIPKIT_LIBRARY", Path.home() / "clipkit-library"))  # shared music, sounds, snippets
MODELS = {
    "whisper": ("ggml-large-v3-turbo.bin",
                "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo.bin"),
    "vad": ("ggml-silero-v5.1.2.bin",
            "https://huggingface.co/ggml-org/whisper-vad/resolve/main/ggml-silero-v5.1.2.bin"),
}


def log(*args):
    print(*args, file=sys.stderr, flush=True)


def run(args, capture=False, check=True):
    args = [str(a) for a in args]
    r = subprocess.run(args, capture_output=capture, text=True)
    if check and r.returncode != 0:
        err = r.stderr if capture else ""
        raise RuntimeError(f"command failed ({r.returncode}): {' '.join(args[:6])} ...\n{err[-2000:]}")
    return r


def ffmpeg(*args, check=True):
    return run(["ffmpeg", "-hide_banner", "-v", "error", "-y", *args], capture=True, check=check)


def ffprobe_json(path):
    r = run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path], capture=True)
    return json.loads(r.stdout)


def read_json(path, default=None):
    p = Path(path)
    if not p.exists():
        return default
    return json.loads(p.read_text())


def write_json(path, data, indent=2):
    """Atomic write so file watchers never see a half-written file."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=f".{p.name}.")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=indent, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, p)


def stable_hash(obj, n=16):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:n]


def file_identity(path):
    st = Path(path).stat()
    return [str(Path(path).resolve()), st.st_size, int(st.st_mtime)]


def model_path(name):
    fname, url = MODELS[name]
    p = CACHE_HOME / "models" / fname
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        log(f"downloading {fname} ...")
        tmp = p.with_suffix(".part")
        urllib.request.urlretrieve(url, tmp)
        tmp.rename(p)
    return p


def require_tools():
    missing = [t for t in ("ffmpeg", "ffprobe", "whisper-cli") if not shutil.which(t)]
    if missing:
        raise SystemExit(f"missing tools: {', '.join(missing)} (brew install ffmpeg whisper-cpp)")


def parse_range(s):
    a, b = s.split("-", 1) if "-" in s[1:] else (s, None)
    return float(a), float(b)


def fmt_time(t):
    m, s = divmod(max(0.0, t), 60)
    return f"{int(m)}:{s:05.2f}"
