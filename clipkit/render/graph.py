"""Filter-graph builder shared by layouts and effects. Geometry in layouts/effects is
written for a 1920x1080 frame and multiplied by `s` for other output sizes."""
from PIL import Image, ImageDraw


class Graph:
    def __init__(self, project, edit, clip, W, H, style):
        self.project, self.edit, self.clip = project, edit, clip
        self.W, self.H, self.s = W, H, W / 1920
        self.style = style
        self.filters = []
        self.extra_inputs = []  # (args, path) appended after the video inputs
        self.n_video_inputs = 0
        self._k = 0
        self.layers = {}  # role -> {"label", "w", "h", "kind", "sid"}

    def label(self, prefix="v"):
        self._k += 1
        return f"{prefix}{self._k}"

    def add(self, src, chain, prefix="v"):
        out = self.label(prefix)
        self.filters.append(f"[{src}]{chain}[{out}]")
        return out

    def input_image(self, path, loop=True):
        idx = self.n_video_inputs + len(self.extra_inputs)
        self.extra_inputs.append(((["-loop", "1"] if loop else []) + ["-i", str(path)]))
        return f"{idx}:v"

    # ---- geometry helpers --------------------------------------------------
    def px(self, v):
        return round(v * self.s / 2) * 2

    def fit(self, layer, W=None, H=None):
        """Scale a layer to fit W x H, letterboxed with the background colour."""
        W, H = W or self.W, H or self.H
        w, h = layer["w"], layer["h"]
        k = min(W / w, H / h)
        sw, sh = round(w * k / 2) * 2, round(h * k / 2) * 2
        bg = self.style["background"].replace("#", "0x")
        return self.add(layer["label"], f"scale={sw}:{sh}:flags=lanczos,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:{bg}")

    def crop_box(self, layer, box, aspect):
        """Crop a normalized box [x, y, w, h] adjusted to `aspect` around its centre."""
        w, h = layer["w"], layer["h"]
        bx, by, bw, bh = box
        cw, ch = bw * w, bh * h
        cx, cy = (bx + bw / 2) * w, (by + bh / 2) * h
        if cw / ch > aspect:
            cw = ch * aspect
        else:
            ch = cw / aspect
        cw, ch = min(cw, w), min(ch, h)
        x = min(max(0, cx - cw / 2), w - cw)
        y = min(max(0, cy - ch / 2), h - ch)
        return f"crop={int(cw) // 2 * 2}:{int(ch) // 2 * 2}:{int(x)}:{int(y)}"

    def fill(self, layer, box, W=None, H=None):
        W, H = W or self.W, H or self.H
        return self.add(layer["label"], f"{self.crop_box(layer, box, W / H)},scale={W}:{H}:flags=lanczos")

    def rounded(self, label, w, h, r):
        mask = self.project.cache("masks", f"{w}x{h}r{r}.png")
        if not mask.exists():
            im = Image.new("L", (w * 4, h * 4), 0)
            ImageDraw.Draw(im).rounded_rectangle([0, 0, w * 4 - 1, h * 4 - 1], r * 4, fill=255)
            im.resize((w, h), Image.LANCZOS).save(mask)
        m = self.input_image(mask)
        a = self.add(label, "format=yuva420p")
        out = self.label()
        self.filters.append(f"[{a}][{m}]alphamerge[{out}]")
        return out

    def overlay(self, base, top, x, y, enable=None):
        out = self.label()
        en = f":enable='{enable}'" if enable else ""
        self.filters.append(f"[{base}][{top}]overlay={x}:{y}{en}[{out}]")
        return out

    def framing(self, role):
        """Normalized crop boxes of a camera source: 'main' (full frame) and 'pip'."""
        sid = self.layers[role]["sid"]
        fr = self.edit["sources"][sid].get("framing", {})
        return fr.get("main", [0, 0, 1, 1]), fr.get("pip", fr.get("main", [0, 0, 1, 1]))
