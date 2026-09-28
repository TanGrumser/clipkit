"""Review comments, each belonging to a variant. Anchors: a clip id (stable across edits),
a timeline range with the version it was written against, or "general" (whole video)."""
import time

from .project import timeline
from .util import fmt_time

STATUSES = ("draft", "open", "working", "done", "question", "wontfix")


def new_id(data):
    nums = [int(c["id"][1:]) for c in data["comments"] if c["id"][1:].isdigit()]
    return f"k{(max(nums) + 1) if nums else 1}"


def add(data, text, anchor, variant, author="user", status="draft"):
    c = {"id": new_id(data), "variant": variant, "author": author, "time": int(time.time()), "text": text,
         "anchor": anchor, "status": status, "round": None, "replies": []}
    data["comments"].append(c)
    return c


def submit_round(data):
    n = data.get("round", 1)
    ids = []
    for c in data["comments"]:
        if c["status"] == "draft":
            c["status"], c["round"] = "open", n
            ids.append(c["id"])
    if ids:
        data["round"] = n + 1
    return n, ids


def reply(data, cid, text, status=None, version=None, author="claude"):
    c = next((c for c in data["comments"] if c["id"] == cid), None)
    if c is None:
        raise SystemExit(f"no comment {cid}")
    if status:
        if status not in STATUSES:
            raise SystemExit(f"status must be one of {STATUSES}")
        c["status"] = status
    if text:
        c["replies"].append({"author": author, "text": text, "time": int(time.time()), "version": version})
    return c


def describe_anchor(edit, anchor):
    if anchor["type"] == "general":
        return "general (whole video)"
    tl = {r["id"]: r for r in timeline(edit)}
    clips = {c["id"]: c for c in edit["clips"]}
    if anchor["type"] == "clip":
        cid = anchor["clip"]
        if cid not in tl:
            return f"clip {cid} (no longer in the timeline)"
        r, c = tl[cid], clips[cid]
        at = anchor.get("at", 0)
        src_t = c["in"] + at * c.get("speed", 1)
        return (f"clip {cid} +{at:.2f}s  (timeline {fmt_time(r['start'] + at)}, "
                f"{c['source']} @ {src_t:.2f}s, layout {c.get('layout')})")
    s, e = anchor["start"], anchor["end"]
    f, t = anchor.get("from"), anchor.get("to")
    if f and t and f["clip"] in tl and t["clip"] in tl:
        cs, ct = clips[f["clip"]], clips[t["clip"]]
        now = (f"now {fmt_time(tl[f['clip']]['start'] + f['at'])}-{fmt_time(tl[t['clip']]['start'] + t['at'])}: "
               f"{f['clip']} +{f['at']:.2f}s ({cs['source']} @ {cs['in'] + f['at'] * cs.get('speed', 1):.2f}) → "
               f"{t['clip']} +{t['at']:.2f}s ({ct['source']} @ {ct['in'] + t['at'] * ct.get('speed', 1):.2f})")
        return f"range {now}  (written on v{anchor.get('version')})"
    return (f"range {fmt_time(s)}-{fmt_time(e)} (written on v{anchor.get('version')}; "
            f"clips then: {', '.join(anchor.get('clips', []))})")
