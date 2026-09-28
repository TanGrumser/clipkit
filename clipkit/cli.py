"""clipkit command line. Run `clipkit <command> -h` for details."""
import argparse
import subprocess
import sys
from pathlib import Path

from . import comments as cm
from .project import PROJECT_GITIGNORE, SCHEMA, Project, timeline, validate
from .util import fmt_time, log, parse_range, read_json, require_tools, write_json


def _source_media(p, edit, sid, prefer_proxy=True):
    proxy = p.proxy_path(sid)
    return proxy if prefer_proxy and proxy.exists() else p.source_path(sid, edit)


# ---- setup --------------------------------------------------------------------
def cmd_init(a):
    from .media import AUDIO_EXT, VIDEO_EXT, guess_kind, probe
    root = Path(a.dir).resolve()
    p = Project(root)
    if p.edit_path.exists() and not a.force:
        raise SystemExit("edit.json exists (use --force to rescan sources)")
    files = sorted(f for f in root.iterdir() if f.suffix.lower() in VIDEO_EXT | AUDIO_EXT and not f.name.startswith("."))
    found = []
    for f in files:
        meta = probe(f)
        found.append((meta.get("created") or "", f, meta))
    found.sort(key=lambda x: x[0])
    sources, counters = {}, {}
    prefix = {"screen": "scr", "camera": "cam", "audio": "aud"}
    for _, f, meta in found:
        kind = guess_kind(f, meta)
        counters[kind] = counters.get(kind, 0) + 1
        sources[f"{prefix[kind]}{counters[kind]}"] = {"path": f.name, "kind": kind, "meta": meta}
    edit = {"schema": SCHEMA, "version": 0, "title": a.title or root.name,
            "output": {"width": 1920, "height": 1080, "fps": 30},
            "style": {}, "captions": {"enabled": True, "replace": {}},
            "sources": sources, "clips": []}
    p.save(edit, note="init", author="claude")
    if not p.comments_path.exists():
        p.save_comments({"round": 1, "comments": []})
    (root / ".gitignore").write_text(PROJECT_GITIGNORE) if not (root / ".gitignore").exists() else None
    if not (root / ".git").exists():
        subprocess.run(["git", "init", "-q"], cwd=root)
    p.commit("init")
    for sid, s in sources.items():
        m = s["meta"]
        dims = f"{m.get('width')}x{m.get('height')}" if "width" in m else "audio"
        print(f"{sid:6} {s['kind']:7} {m['duration']:8.1f}s {dims:10} {'HDR' if m.get('hdr') else '   '} {s['path']}")


def cmd_ingest(a):
    from .media import ingest
    p = Project.find()
    ingest(p, p.load(), a.sources or None, jobs=a.jobs)


def cmd_sync(a):
    from .sync import find_offset, refine
    p = Project.find()
    edit = p.load()
    src = edit["sources"]
    refs = [a.ref] if a.ref else [s for s, v in src.items() if v["kind"] == "screen" and v["meta"].get("has_audio")]
    cams = [a.source] if a.source else [s for s, v in src.items() if v["kind"] == "camera" and v["meta"].get("has_audio")]
    for cam in cams:
        best = None
        for ref in refs:
            if ref == cam:
                continue
            lag, conf = find_offset(p.audio_path(ref, 16000), p.audio_path(cam, 16000))
            log(f"{cam} vs {ref}: lag {lag:+.3f}s confidence {conf:.2f}")
            if best is None or conf > best[2]:
                best = (ref, lag, conf)
        if not best or best[2] < a.min_confidence:
            print(f"{cam}: no confident match (best {best})")
            continue
        ref, lag, conf = best
        fine = refine(p.audio_path(ref, 16000), p.audio_path(cam, 16000), lag)
        offs = sorted(o for _, o in fine) or [lag]
        lag = offs[len(offs) // 2]
        drift = (fine[-1][1] - fine[0][1]) if len(fine) > 1 else 0.0
        ref_sync = src[ref].get("sync") or {"group": ref, "offset": 0.0}
        src[ref]["sync"] = ref_sync
        # group_time = source_time + offset; cam_time = ref_time + lag
        src[cam]["sync"] = {"group": ref_sync["group"], "offset": round(ref_sync["offset"] - lag, 4),
                            "confidence": round(conf, 2), "drift": round(drift, 4)}
        print(f"{cam} -> {ref}: {cam} time = {ref} time {lag:+.3f}s  (confidence {conf:.1f}, drift {drift*1000:.0f} ms)")
    p.save(edit, note="sync")


def cmd_transcribe(a):
    from .whisper import transcribe_segments
    p = Project.find()
    edit = p.load()
    sids = a.sources or [s for s, v in edit["sources"].items() if v["meta"].get("has_audio")]
    for sid in sids:
        out = p.cache("transcripts", f"{sid}.json")
        if not out.exists() or a.force:
            write_json(out, transcribe_segments(p.audio_path(sid, 16000)))
        rows = read_json(out)
        txt = p.cache("transcripts", f"{sid}.txt")
        txt.write_text("".join(f"[{r['start']:7.2f}-{r['end']:7.2f}] {r['text']}\n" for r in rows))
        print(f"== {sid} ({txt})")
        if a.print:
            print(txt.read_text())


# ---- looking & listening ---------------------------------------------------------
def cmd_sheet(a):
    from .inspection import contact_sheet
    p = Project.find()
    edit = p.load()
    media = p.renders / "preview.mp4" if a.source == "preview" else _source_media(p, edit, a.source)
    tag = f"{a.source}_{a.start:g}_{a.dur or 'all'}_{a.every:g}"
    out = contact_sheet(media, p.cache("inspect", f"sheet_{tag}.jpg"), a.start, a.dur, a.every, a.cols)
    print(out)


def cmd_frame(a):
    from .inspection import frame
    p = Project.find()
    edit = p.load()
    media = p.renders / "preview.mp4" if a.source == "preview" else _source_media(p, edit, a.source, not a.original)
    print(frame(media, a.t, p.cache("inspect", f"frame_{a.source}_{a.t:g}.jpg")))


def cmd_energy(a):
    from .audio_analysis import ascii_profile
    p = Project.find()
    wav = p.audio_path(a.source, 16000)
    for w in a.ranges:
        s, e = parse_range(w)
        t = s
        while t < e:
            print(f"{t:8.1f} |{ascii_profile(wav, t, min(e, t + 10))}|")
            t += 10
    print("(one char = 0.1 s, ' ' silent ... '@' loud)")


def cmd_gaps(a):
    from .audio_analysis import gaps
    p = Project.find()
    s, e = parse_range(a.range)
    print(" ".join(f"{x:.2f}-{y:.2f}" for x, y in gaps(p.audio_path(a.source, 16000), s, e, a.threshold)))


def cmd_say(a):
    from .whisper import say
    p = Project.find()
    wins = [parse_range(w) for w in a.ranges]
    for grp, text in say(p.audio_path(a.source, 16000), wins, join=a.join):
        print(f"{' + '.join(f'{x:g}-{y:g}' for x, y in grp)}: {text}")


def cmd_edges(a):
    from .audio_analysis import edge_report
    p = Project.find()
    edit = p.load()
    if a.clip:
        c = next(c for c in edit["clips"] if c["id"] == a.clip)
        sid, s, e = c.get("audio_source", c["source"]), c["in"], c["out"]
    else:
        sid = a.source
        s, e = parse_range(a.range)
    print(edge_report(p.audio_path(sid, 16000), s, e))


def cmd_timeline(a):
    p = Project.find()
    edit = p.load()
    for r, c in zip(timeline(edit), edit["clips"]):
        extra = f" x{c['speed']}" if c.get("speed", 1) != 1 else ""
        extra += " mute" if c.get("mute") else ""
        print(f"{c['id']:5} {fmt_time(r['start'])}-{fmt_time(r['end'])}  {c['source']}:{c['in']:.2f}-{c['out']:.2f}"
              f"{extra}  [{c.get('layout', 'full')}{'+' + c['camera'] if c.get('camera') else ''}]  {c.get('text', '')}")
    tl = timeline(edit)
    print(f"total {fmt_time(tl[-1]['end']) if tl else '0'}  (v{edit['version']})")


# ---- render & review ----------------------------------------------------------------
def cmd_render(a):
    from .render.pipeline import render
    p = Project.find()
    edit = p.load()
    errs = validate(edit)
    if errs:
        raise SystemExit("edit.json invalid:\n  " + "\n  ".join(errs))
    v = p.save(edit, note=a.note)
    p.commit(f"v{v}: {a.note or 'render'}")
    out = render(p, "final" if a.final else "preview", jobs=a.jobs)
    print(out)


def cmd_verify(a):
    from .verify import verify
    p = Project.find()
    issues = verify(p, p.load())
    for cid, msg in issues:
        print(f"{cid:5} {msg}")
    print(f"{len(issues)} issue(s)")


def cmd_comments(a):
    p = Project.find()
    edit, data = p.load(), p.load_comments()
    shown = [c for c in data["comments"] if a.all or c["status"] in ("open", "working", "question")]
    for c in shown:
        print(f"{c['id']} [{c['status']}] round {c['round']} — {cm.describe_anchor(edit, c['anchor'])}")
        print(f"    {c['author']}: {c['text']}")
        for r in c["replies"]:
            print(f"    ↳ {r['author']}: {r['text']}")
    drafts = sum(c["status"] == "draft" for c in data["comments"])
    print(f"{len(shown)} shown, {drafts} unsent draft(s), next round {data.get('round', 1)}")


def cmd_reply(a):
    p = Project.find()
    data = p.load_comments()
    cm.reply(data, a.id, a.text, a.status, p.load()["version"])
    p.save_comments(data)


def cmd_serve(a):
    from .server.app import serve
    serve(Project.find(), a.port, a.open)


def cmd_status(a):
    p = Project.find()
    print(read_json(p.cache("status.json"), {"state": "never rendered"}))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="clipkit", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def c(name, fn, help):
        sp = sub.add_parser(name, help=help)
        sp.set_defaults(fn=fn)
        return sp

    sp = c("init", cmd_init, "create edit.json from the media in a folder")
    sp.add_argument("dir", nargs="?", default=".")
    sp.add_argument("--title")
    sp.add_argument("--force", action="store_true")
    sp = c("ingest", cmd_ingest, "extract audio and build preview proxies")
    sp.add_argument("sources", nargs="*")
    sp.add_argument("--jobs", type=int, default=3)
    sp = c("sync", cmd_sync, "sync cameras to screen recordings by audio")
    sp.add_argument("source", nargs="?")
    sp.add_argument("--ref")
    sp.add_argument("--min-confidence", type=float, default=1.5)
    sp = c("transcribe", cmd_transcribe, "sentence-level transcripts of sources")
    sp.add_argument("sources", nargs="*")
    sp.add_argument("--print", action="store_true")
    sp.add_argument("--force", action="store_true")
    sp = c("sheet", cmd_sheet, "contact sheet of a source (or 'preview')")
    sp.add_argument("source")
    sp.add_argument("--start", type=float, default=0)
    sp.add_argument("--dur", type=float)
    sp.add_argument("--every", type=float, default=2)
    sp.add_argument("--cols", type=int, default=6)
    sp = c("frame", cmd_frame, "single frame of a source (or 'preview') at time t")
    sp.add_argument("source")
    sp.add_argument("t", type=float)
    sp.add_argument("--original", action="store_true")
    sp = c("energy", cmd_energy, "ascii voice-energy profile, e.g. energy scr1 10-40")
    sp.add_argument("source")
    sp.add_argument("ranges", nargs="+")
    sp = c("gaps", cmd_gaps, "list pauses in a range")
    sp.add_argument("source")
    sp.add_argument("range")
    sp.add_argument("--threshold", type=float, default=-45)
    sp = c("say", cmd_say, "transcribe windows, e.g. say scr1 13.9-27.2 28.4-36.6 [--join]")
    sp.add_argument("source")
    sp.add_argument("ranges", nargs="+")
    sp.add_argument("--join", action="store_true")
    sp = c("edges", cmd_edges, "silence/fragments at the edges of a clip or range")
    sp.add_argument("source", nargs="?")
    sp.add_argument("range", nargs="?")
    sp.add_argument("--clip")
    c("timeline", cmd_timeline, "print the clip list with timeline positions")
    sp = c("render", cmd_render, "render preview (default) or --final")
    sp.add_argument("--final", action="store_true")
    sp.add_argument("--note", "-m", help="what changed in this version (shown in the UI)")
    sp.add_argument("--jobs", type=int, default=3)
    c("verify", cmd_verify, "find fragments, long pauses and repeated words at cuts")
    sp = c("comments", cmd_comments, "list open review comments")
    sp.add_argument("--all", action="store_true")
    sp = c("reply", cmd_reply, "answer / resolve a comment")
    sp.add_argument("id")
    sp.add_argument("--text", "-t")
    sp.add_argument("--status", "-s")
    sp = c("serve", cmd_serve, "start the review UI for this project")
    sp.add_argument("--port", type=int, default=4410)
    sp.add_argument("--open", action="store_true")
    c("status", cmd_status, "render status")

    a = ap.parse_args(argv)
    if a.cmd not in ("comments", "reply", "timeline", "status"):
        require_tools()
    a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
