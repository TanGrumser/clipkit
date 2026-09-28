"""Checks a timeline for audible cut problems before anyone watches it."""
import re

from .audio_analysis import edge_report
from .captions import clip_words


def _norm(w):
    return re.sub(r"[^\w']", "", w.lower())


def verify(project, edit):
    issues = []
    spoken = [c for c in edit["clips"] if not c.get("mute") and c.get("speed", 1) == 1]
    for c in spoken:
        if "items" in (c.get("captions") or {}) or c.get("fade", 0) >= 0.1:
            continue  # music / sound passages, not speech cuts
        wav = project.audio_path(c.get("audio_source", c["source"]), 16000)
        r = edge_report(wav, c["in"], c["out"])
        for w in r.get("warnings", []):
            issues.append((c["id"], w))
    words = {c["id"]: clip_words(project, edit, c) for c in spoken}
    for a, b in zip(edit["clips"], edit["clips"][1:]):
        wa, wb = words.get(a["id"]), words.get(b["id"])
        if not wa or not wb:
            continue
        tail = [_norm(w[0]) for w in wa[-2:]]
        head = [_norm(w[0]) for w in wb[:2]]
        if tail[-1] == head[0] and tail[-1] not in ("", "the", "a"):
            issues.append((b["id"], f"repeated word across cut {a['id']}->{b['id']}: '{head[0]}'"))
        elif len(tail) == 2 and len(head) == 2 and tail == head:
            issues.append((b["id"], f"repeated words across cut: '{' '.join(head)}'"))
    return issues
