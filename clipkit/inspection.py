"""Tools for looking at media: contact sheets and single frames."""
import glob
import os
import tempfile

from PIL import Image, ImageDraw, ImageFont

from .util import ffmpeg


def contact_sheet(src, out, start=0.0, dur=None, every=2.0, cols=6, width=400):
    with tempfile.TemporaryDirectory() as td:
        args = ["-ss", f"{start}"] + (["-t", f"{dur}"] if dur else []) + ["-i", src,
                "-vf", f"fps=1/{every},scale={width}:-2", "-q:v", "4", f"{td}/%05d.jpg"]
        ffmpeg(*args)
        files = sorted(glob.glob(f"{td}/*.jpg"))
        if not files:
            raise SystemExit("no frames in that range")
        ims = [Image.open(f) for f in files]
        w, h = ims[0].size
        rows = (len(ims) + cols - 1) // cols
        sheet = Image.new("RGB", (w * cols, h * rows))
        d = ImageDraw.Draw(sheet)
        font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 22)
        for i, im in enumerate(ims):
            x, y = (i % cols) * w, (i // cols) * h
            sheet.paste(im, (x, y))
            label = f"{start + i * every:.1f}s"
            d.rectangle([x, y, x + 12 * len(label) + 8, y + 26], fill="black")
            d.text((x + 4, y + 2), label, fill="yellow", font=font)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        sheet.save(out, quality=80)
    return out


def frame(src, t, out, width=1280):
    ffmpeg("-ss", f"{t:.3f}", "-i", src, "-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", "3", out)
    return out
