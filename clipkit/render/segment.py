"""Renders a single clip to a video-only segment file, cached by everything that affects it."""
from ..captions import clip_captions, text_card
from ..media import hdr_input_args, hdr_to_sdr_filter, probe
from ..project import clip_frames, map_time
from ..util import ffmpeg, file_identity, read_json, stable_hash, write_json
from .effects import apply_effects
from .graph import Graph
from .layouts import LAYOUTS

RENDERER_VERSION = 1
MODES = {
    "preview": {"width": 960, "crf": "23", "preset": "veryfast"},
    "final": {"width": None, "crf": "19", "preset": "slow"},
}


def output_size(edit, mode):
    W = MODES[mode]["width"] or edit["output"]["width"]
    H = round(W * edit["output"]["height"] / edit["output"]["width"] / 2) * 2
    return W, H


def media_for(project, edit, sid, mode):
    """(path, width, height, hdr) of the file a layer is read from in this mode."""
    if mode == "preview" and project.proxy_path(sid).exists():
        p = project.proxy_path(sid)
        key = f"proxy:{sid}"
        dims = read_json(project.cache("proxy", "dims.json"), {})
        if key not in dims or dims[key][2] != file_identity(p)[1]:
            m = probe(p)
            dims[key] = [m["width"], m["height"], file_identity(p)[1]]
            write_json(project.cache("proxy", "dims.json"), dims)
        return p, dims[key][0], dims[key][1], False
    src = edit["sources"][sid]
    meta = src.get("meta") or probe(project.source_path(sid, edit))
    return project.source_path(sid, edit), meta["width"], meta["height"], bool(meta.get("hdr"))


def plan(project, edit, clip, mode):
    """Everything needed to render the clip plus its cache key."""
    fn = LAYOUTS.get(clip.get("layout", "full"))
    if fn is None:
        raise ValueError(f"{clip['id']}: unknown layout '{clip.get('layout')}' (available: {sorted(LAYOUTS)})")
    fps = edit["output"]["fps"]
    speed = clip.get("speed", 1)
    roles = {"source": (clip["source"], clip["in"])}
    if "camera" in fn.needs:
        if not clip.get("camera"):
            raise ValueError(f"{clip['id']}: layout '{clip.get('layout')}' needs a 'camera'")
        roles["camera"] = (clip["camera"], map_time(edit, clip["source"], clip["in"], clip["camera"]))
    inputs = {}
    for role, (sid, start) in roles.items():
        path, w, h, hdr = media_for(project, edit, sid, mode)
        inputs[role] = {"sid": sid, "start": start, "path": path, "w": w, "h": h, "hdr": hdr,
                        "kind": edit["sources"][sid].get("kind", "screen"), "id": file_identity(path)}
    style = project.style(edit)
    W, H = output_size(edit, mode)
    caps = clip_captions(project, edit, clip)
    key = stable_hash({
        "r": RENDERER_VERSION, "mode": mode, "W": W, "H": H, "fps": fps,
        "clip": {k: v for k, v in clip.items() if k not in ("text", "why", "id", "fade", "mute", "gain", "music")},
        "inputs": {r: [i["id"], round(i["start"], 4)] for r, i in inputs.items()},
        "framing": {i["sid"]: edit["sources"][i["sid"]].get("framing") for i in inputs.values()},
        "style": {k: style[k] for k in ("background", "pip", "captions", "labels", "overlays")},
        "captions": caps,
        "captions_on": edit.get("captions", {}).get("enabled", True),
    })
    return {"fn": fn, "inputs": inputs, "W": W, "H": H, "fps": fps, "speed": speed,
            "frames": clip_frames(clip, fps), "captions": caps, "style": style, "key": key}


def overlay_position(pos, w, h, W, H, style, s, captions_on=True):
    m = round(style["overlays"]["margin"] * s)
    cap = round((style["captions"]["bottom"] + 130) * s) if captions_on else m
    xs = {"left": m, "center": (W - w) // 2, "right": W - w - m}
    ys = {"top": m, "middle": (H - h) // 2, "bottom": H - h - cap}
    v, _, hz = pos.partition("-")
    if v not in ys:
        raise ValueError(f"overlay position '{pos}': use top|middle|bottom[-left|-right]")
    return xs.get(hz or "center", xs["center"]), ys[v]


def render_clip(project, edit, clip, mode):
    p = plan(project, edit, clip, mode)
    out = project.cache("segments", mode, f"{p['key']}.mp4")
    if out.exists():
        return out, p
    g = Graph(project, edit, clip, p["W"], p["H"], p["style"])
    args = []
    for idx, (role, inp) in enumerate(p["inputs"].items()):
        start = inp["start"]
        pre = ""
        if start < 0:  # camera started after the clip's in-point
            pre = f"tpad=start_duration={-start:.3f}:color=black,"
            start = 0
        if inp["hdr"]:
            args += hdr_input_args()
        args += ["-ss", f"{start:.3f}", "-i", inp["path"]]
        chain = f"setpts=(PTS-STARTPTS)/{p['speed']},fps={p['fps']}"
        if inp["hdr"]:
            chain += "," + hdr_to_sdr_filter(inp["w"], inp["h"])
        chain = chain + ",format=yuv420p" + ("," + pre.rstrip(",") if pre else "")
        g.filters.append(f"[{idx}:v]{chain}[in_{role}]")
        g.layers[role] = {"label": f"in_{role}", "w": inp["w"], "h": inp["h"], "kind": inp["kind"], "sid": inp["sid"]}
    g.n_video_inputs = len(p["inputs"])
    apply_effects(g, clip)
    v = p["fn"](g)

    s = g.s
    for k, (a, b, text) in enumerate(p["captions"]):
        img = project.cache("cards", p["key"], f"c{k}.png")
        w, h = text_card(text, img, p["style"], s)
        v = g.overlay(v, g.input_image(img), (p["W"] - w) // 2, p["H"] - round(p["style"]["captions"]["bottom"] * s) - h,
                      enable=f"between(t,{a:.3f},{b:.3f})")
    if clip.get("label"):
        img = project.cache("cards", p["key"], "label.png")
        text_card(clip["label"], img, p["style"], s, kind="label")
        v = g.overlay(v, g.input_image(img), round(48 * s), round(44 * s))
    for k, o in enumerate(clip.get("overlays", [])):
        img = project.cache("cards", p["key"], f"o{k}.png")
        w, h = text_card(o["text"], img, p["style"], s, kind="overlay")
        x, y = overlay_position(o.get("position", "top"), w, h, p["W"], p["H"], p["style"], s,
                                edit.get("captions", {}).get("enabled", True))
        a, b = o.get("start", 0), o.get("end", p["frames"] / p["fps"])
        v = g.overlay(v, g.input_image(img), x, y, enable=f"between(t,{a:.3f},{b:.3f})")

    for extra in g.extra_inputs:
        args += extra
    m = MODES[mode]
    tmp = out.with_suffix(".part.mp4")
    ffmpeg(*args, "-filter_complex", ";".join(g.filters), "-map", f"[{v}]",
           "-frames:v", str(p["frames"]), "-r", str(p["fps"]),
           "-c:v", "libx264", "-preset", m["preset"], "-crf", m["crf"], "-pix_fmt", "yuv420p",
           "-g", str(p["fps"] * 2), "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
           "-an", tmp)
    tmp.rename(out)
    return out, p
