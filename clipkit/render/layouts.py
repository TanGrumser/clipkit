"""Layouts decide how the clip's layers are arranged in the frame.

Roles: "source" is the clip's own source (its time base and default audio),
"camera" the optional synced second source. Register new layouts with @layout.
"""
LAYOUTS = {}


def layout(name, needs=("source",), aliases=()):
    def deco(fn):
        fn.needs = needs
        for n in (name, *aliases):
            LAYOUTS[n] = fn
        return fn
    return deco


def full_frame(g, role):
    """Cameras fill the frame via their 'main' framing, screens are letterboxed."""
    layer = g.layers[role]
    if layer["kind"] == "camera":
        return g.fill(layer, g.framing(role)[0])
    return g.fit(layer)


def pip_camera(g, base, role="camera"):
    ps = g.style["pip"]
    w, h = g.px(ps["camera_width"]), g.px(ps["camera_width"] * 9 / 16)
    cam = g.fill(g.layers[role], g.framing(role)[1], w, h)
    cam = g.rounded(cam, w, h, round(ps["radius"] * g.s))
    m = round(ps["margin"] * g.s)
    return g.overlay(base, cam, g.W - w - m, g.H - h - m)


def pip_screen(g, base, role="source"):
    ps = g.style["pip"]
    layer = g.layers[role]
    w = g.px(ps["screen_width"])
    h = round(w * layer["h"] / layer["w"] / 2) * 2
    scr = g.add(layer["label"], f"scale={w}:{h}:flags=lanczos")
    scr = g.rounded(scr, w, h, round(ps["radius"] * g.s))
    m = round(ps["margin"] * g.s)
    return g.overlay(base, scr, g.W - w - m, g.H - h - m)


@layout("full", aliases=("screen-only",))
def l_full(g):
    return full_frame(g, "source")


@layout("cam-only", needs=("camera",))
def l_cam_only(g):
    return full_frame(g, "camera")


@layout("screen-main", needs=("source", "camera"))
def l_screen_main(g):
    return pip_camera(g, full_frame(g, "source"))


@layout("cam-main", needs=("source", "camera"))
def l_cam_main(g):
    return pip_screen(g, full_frame(g, "camera"))
