"""Voice-band energy analysis used to place and verify cut points."""
import wave
from functools import lru_cache

import numpy as np
from scipy.signal import butter, sosfilt

SR = 16000
_SOS = butter(4, [250, 3500], btype="band", fs=SR, output="sos")


@lru_cache(maxsize=16)
def load16(path):
    with wave.open(str(path)) as w:
        a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    return a


@lru_cache(maxsize=16)
def voiceband(path):
    return sosfilt(_SOS, load16(path)).astype(np.float32)


def profile(path, a, b, step=0.02):
    """dB energy in the voice band, one value per `step` seconds."""
    x = voiceband(path)
    n = int(round((b - a) / step))
    out = np.full(n, -120.0)
    for i in range(n):
        s = x[int((a + i * step) * SR):int((a + (i + 1) * step) * SR)]
        if len(s):
            out[i] = 20 * np.log10(np.sqrt(np.mean(s ** 2)) + 1e-9)
    return out


def ascii_profile(path, a, b, step=0.1):
    chars = " .:-=+*#%@"
    p = profile(path, a, b, step)
    return "".join(chars[min(9, max(0, int((d + 60) / 4)))] for d in p)


def gaps(path, a, b, threshold=-45.0, min_len=0.15, step=0.02):
    q = profile(path, a, b, step) < threshold
    res, i = [], 0
    while i < len(q):
        if q[i]:
            j = i
            while j < len(q) and q[j]:
                j += 1
            if (j - i) * step >= min_len:
                res.append((round(a + i * step, 2), round(a + j * step, 2)))
            i = j
        else:
            i += 1
    return res


def bursts(path, a, b, step=0.01, rel_db=12, merge=0.12):
    """Voiced regions inside [a, b], threshold relative to the local noise floor."""
    lo = max(0.0, a - 0.5)
    p = profile(path, lo, b + 0.5, step)
    floor = np.percentile(p, 15)
    v = np.convolve(p > floor + rel_db, np.ones(3), "same") > 0
    t = lo + np.arange(len(p)) * step
    res, k = [], None
    for j in range(len(t)):
        inside = a <= t[j] < b
        if v[j] and inside and k is None:
            k = j
        if (not v[j] or not inside) and k is not None:
            res.append([t[k], t[j]])
            k = None
    if k is not None:
        res.append([t[k], min(b, t[-1])])
    merged = []
    for x in res:
        if merged and x[0] - merged[-1][1] < merge:
            merged[-1][1] = x[1]
        else:
            merged.append(x)
    return merged, floor


def _voiced_through(path, t, floor, span=0.12, rel_db=15, step=0.01):
    """True if there is continuous loud voice from t - span to t + span (a cut inside a word)."""
    p = profile(path, max(0.0, t - span), t + span, step)
    return bool(len(p)) and bool(np.all(p > floor + rel_db))


def edge_report(path, a, b):
    """Suspicious cut points: leftovers of a neighbouring word, cuts inside words and long
    silences. These are suspects – confirm with `say` before changing anything."""
    bs, floor = bursts(path, a, b)
    bs = [x for x in bs if x[1] - x[0] >= 0.06]
    if not bs:
        return {"silent": True, "warnings": []}
    r = {"lead": round(bs[0][0] - a, 2), "tail": round(b - bs[-1][1], 2), "floor": round(float(floor), 1),
         "warnings": []}
    if len(bs) > 1:
        first, nxt = bs[0], bs[1]
        if first[0] - a < 0.03 and first[1] - first[0] < 0.3 and nxt[0] - first[1] >= 0.15:
            r["warnings"].append(f"isolated sound right at the in-point {first[0]:.2f}-{first[1]:.2f} "
                                 f"(tail of the previous word?)")
        last, prev = bs[-1], bs[-2]
        if b - last[1] < 0.03 and last[1] - last[0] < 0.3 and last[0] - prev[1] >= 0.15:
            r["warnings"].append(f"isolated sound right at the out-point {last[0]:.2f}-{last[1]:.2f} "
                                 f"(start of the next word?)")
    if _voiced_through(path, a, floor):
        r["warnings"].append(f"in-point {a:.2f} lies inside continuous speech (word cut?)")
    if _voiced_through(path, b, floor):
        r["warnings"].append(f"out-point {b:.2f} lies inside continuous speech (word cut?)")
    if r["lead"] > 0.4:
        r["warnings"].append(f"{r['lead']:.2f}s silence before speech")
    if r["tail"] > 0.5:
        r["warnings"].append(f"{r['tail']:.2f}s silence after speech")
    return r
