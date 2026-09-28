"""Audio-based synchronisation of sources recorded at the same time."""
import numpy as np
from scipy.signal import fftconvolve

from .audio_analysis import load16, SR


def envelope(x, hop):
    n = len(x) // hop
    e = np.log1p(np.abs(x[:n * hop]).reshape(n, hop).mean(1) * 1000)
    e = e - e.mean()
    return e / (e.std() + 1e-9)


def find_offset(ref_wav, other_wav, hop=80):
    """Returns (lag, confidence): ref time t corresponds to other time t + lag."""
    r = envelope(load16(ref_wav), hop)
    o = envelope(load16(other_wav), hop)
    c = fftconvolve(o, r[::-1])
    k = int(np.argmax(c))
    lag = (k - (len(r) - 1)) * hop / SR
    # confidence: peak vs. the best peak more than 1 s away
    guard = int(SR / hop)
    c2 = c.copy()
    c2[max(0, k - guard):k + guard] = -np.inf
    conf = float(c[k] / (np.max(c2) + 1e-9)) if np.isfinite(np.max(c2)) else 99.0
    return lag, conf


def refine(ref_wav, other_wav, lag, window=20.0, search=1.0, hop=16):
    """Fine offsets measured in windows along the overlap; reveals drift."""
    r, o = load16(ref_wav), load16(other_wav)
    re, oe = envelope(r, hop), envelope(o, hop)
    step = hop / SR
    dur_r = len(r) / SR
    res = []
    t = max(0.0, -lag) + 2
    while t + window < min(dur_r, len(o) / SR - lag) - 2:
        seg = re[int(t / step):int((t + window) / step)]
        b = int((t + lag - search) / step)
        if b >= 0:
            win = oe[b:b + len(seg) + int(2 * search / step)]
            if len(win) > len(seg):
                c = fftconvolve(win, seg[::-1], "valid")
                res.append((round(t, 1), round((b + int(np.argmax(c))) * step - t, 4)))
        t += window
    return res
