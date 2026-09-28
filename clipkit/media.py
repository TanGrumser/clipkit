"""Probing, audio extraction and preview proxies."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .util import ffmpeg, ffprobe_json, log

VIDEO_EXT = {".mov", ".mp4", ".m4v", ".mkv", ".webm"}
AUDIO_EXT = {".wav", ".mp3", ".m4a", ".aac", ".flac"}
HDR_TRANSFERS = {"arib-std-b67", "smpte2084"}
PROXY_HEIGHT = 720


def probe(path):
    info = ffprobe_json(path)
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    a = [s for s in info["streams"] if s["codec_type"] == "audio"]
    meta = {
        "duration": round(float(info["format"].get("duration", 0)), 3),
        "created": info["format"].get("tags", {}).get("creation_time"),
        "has_audio": bool(a),
    }
    if v:
        w, h = int(v["width"]), int(v["height"])
        rot = 0
        for sd in v.get("side_data_list", []):
            if "rotation" in sd:
                rot = int(sd["rotation"])
        if abs(rot) in (90, 270):
            w, h = h, w
        meta.update(width=w, height=h, fps=v.get("avg_frame_rate"),
                    hdr=v.get("color_transfer") in HDR_TRANSFERS, color_transfer=v.get("color_transfer"))
    return meta


def guess_kind(path, meta):
    name = Path(path).name.lower()
    if "width" not in meta:
        return "audio"
    if name.startswith(("screen recording", "bildschirmaufnahme", "screenshot")) or "screen" in name:
        return "screen"
    return "camera"


def extract_audio(src, dst48, dst16):
    if not dst48.exists():
        ffmpeg("-i", src, "-map", "0:a:0", "-vn", "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", dst48)
    if not dst16.exists():
        ffmpeg("-i", dst48, "-ac", "1", "-ar", "16000", dst16)


def hdr_to_sdr_filter(w, h):
    """VideoToolbox tone-maps HLG/PQ to BT.709 during scaling (no zscale needed)."""
    return (f"scale_vt=w={w}:h={h}:color_matrix=bt709:color_primaries=bt709:color_transfer=bt709,"
            f"hwdownload,format=p010le,format=yuv420p")


def hdr_input_args():
    return ["-hwaccel", "videotoolbox", "-hwaccel_output_format", "videotoolbox_vld"]


def make_proxy(src, dst, meta, fps):
    if dst.exists():
        return
    h = PROXY_HEIGHT
    w = round(meta["width"] * h / meta["height"] / 2) * 2
    tmp = dst.with_suffix(".part.mp4")
    if meta.get("hdr"):
        args = [*hdr_input_args(), "-i", src, "-vf", f"{hdr_to_sdr_filter(w, h)},fps={fps}"]
    else:
        args = ["-i", src, "-vf", f"fps={fps},scale={w}:{h}:flags=bicubic,format=yuv420p"]
    ffmpeg(*args, "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-g", str(fps),
           "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", tmp)
    tmp.rename(dst)


def ingest(project, edit, sids=None, jobs=3):
    outputs = [v["output"] for v in edit["variants"].values()] if "variants" in edit else [edit["output"]]
    fps = max(o["fps"] for o in outputs)
    sids = sids or list(edit["sources"])

    def one(sid):
        src = project.source_path(sid, edit)
        meta = edit["sources"][sid].get("meta") or probe(src)
        if meta.get("has_audio"):
            extract_audio(src, project.audio_path(sid), project.audio_path(sid, 16000))
        if "width" in meta:
            make_proxy(src, project.proxy_path(sid), meta, fps)
        log(f"ingested {sid}")

    with ThreadPoolExecutor(jobs) as ex:
        list(ex.map(one, sids))
