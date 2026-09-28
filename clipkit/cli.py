"""clipkit command line. Run `clipkit <command> -h` for details."""
import argparse
import sys
from pathlib import Path

from . import comments as cm
from .project import SCHEMA, Project, timeline, validate, valid_variant_name
from .util import fmt_time, log, parse_range, read_json, require_tools, write_json


def _media(p, edit, name, prefer_proxy=True):
    """A source id, or 'preview' for the variant's preview render."""
    if name == "preview":
        return p.render_dir(edit["variant"]) / "preview.mp4"
    proxy = p.proxy_path(name)
    return proxy if prefer_proxy and proxy.exists() else p.source_path(name, edit)


# ---- setup --------------------------------------------------------------------
def cmd_init(a):
    from .media import AUDIO_EXT, VIDEO_EXT, guess_kind, probe
    root = Path(a.dir).resolve()
    p = Project(root)
    if p.edit_path.exists() and not a.force:
        raise SystemExit("edit.json exists (use --force to rescan sources)")
    name = a.variant or "main"
    if not valid_variant_name(name):
        raise SystemExit("variant names: lowercase letters, digits, - and _")
    found = []
    for f in sorted(root.iterdir()):
        if f.suffix.lower() in VIDEO_EXT | AUDIO_EXT and not f.name.startswith("."):
            meta = probe(f)
            found.append((meta.get("created") or "", f, meta))
    found.sort(key=lambda x: x[0])
    sources, counters = {}, {}
    prefix = {"screen": "scr", "camera": "cam", "audio": "aud"}
    for _, f, meta in found:
        kind = guess_kind(f, meta)
        counters[kind] = counters.get(kind, 0) + 1
        sources[f"{prefix[kind]}{counters[kind]}"] = {"path": f.name, "kind": kind, "meta": meta}
    raw = {"schema": SCHEMA, "title": a.title or root.name, "style": {},
           "captions": {"enabled": True, "replace": {}}, "sources": sources, "active": name,
           "variants": {name: {"version": 1, "output": {"width": 1920, "height": 1080, "fps": 30}, "clips": []}}}
    p.save_raw(raw, note="init")
    if not p.comments_path.exists():
        p.save_comments({"round": 1, "comments": []})
    for sid, s in sources.items():
        m = s["meta"]
        dims = f"{m.get('width')}x{m.get('height')}" if "width" in m else "audio"
        print(f"{sid:6} {s['kind']:7} {m['duration']:8.1f}s {dims:10} {'HDR' if m.get('hdr') else '   '} {s['path']}")


def cmd_ingest(a):
    from .media import ingest
    p = Project.find()
    ingest(p, p.load_raw(), a.sources or None, jobs=a.jobs)


def cmd_sync(a):
    from .sync import find_offset, refine
    p = Project.find()
    raw = p.load_raw()
    src = raw["sources"]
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
    p.save_raw(raw, note="sync")


def cmd_transcribe(a):
    from .whisper import transcribe_segments
    p = Project.find()
    raw = p.load_raw()
    sids = a.sources or [s for s, v in raw["sources"].items() if v["meta"].get("has_audio")]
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


# ---- variants -------------------------------------------------------------------------
def cmd_variants(a):
    p = Project.find()
    raw = p.load_raw()
    for name, v in raw["variants"].items():
        e = p.load(name)
        tl = timeline(e)
        fr = v.get("forked_from")
        origin = f"  (from {fr['variant']} v{fr['version']})" if fr else ""
        print(f"{'*' if name == p.active(raw) else ' '} {name:12} v{v.get('version', 1):<4} {len(v['clips']):3} clips "
              f"{fmt_time(tl[-1]['end']) if tl else '0:00'}  {e['output']['width']}x{e['output']['height']}{origin}")


def cmd_fork(a):
    p = Project.find()
    raw = p.load_raw()
    src = a.source or a.variant or p.active(raw)
    p.fork(raw, src, a.name, a.note)
    if a.use:
        raw["active"] = a.name
        p.save_raw(raw)
    print(f"created variant {a.name} from {src}")


def cmd_use(a):
    p = Project.find()
    raw = p.load_raw()
    if a.name not in raw["variants"]:
        raise SystemExit(f"unknown variant {a.name}")
    raw["active"] = a.name
    p.save_raw(raw)
    print(f"active variant: {a.name}")


# ---- looking & listening ---------------------------------------------------------
def cmd_sheet(a):
    from .inspection import contact_sheet
    p = Project.find()
    edit = p.load(a.variant)
    tag = f"{edit['variant'] + '_' if a.source == 'preview' else ''}{a.source}_{a.start:g}_{a.dur or 'all'}_{a.every:g}"
    print(contact_sheet(_media(p, edit, a.source), p.cache("inspect", f"sheet_{tag}.jpg"),
                        a.start, a.dur, a.every, a.cols))


def cmd_frame(a):
    from .inspection import frame
    p = Project.find()
    edit = p.load(a.variant)
    tag = f"{edit['variant'] + '_' if a.source == 'preview' else ''}{a.source}_{a.t:g}"
    print(frame(_media(p, edit, a.source, not a.original), a.t, p.cache("inspect", f"frame_{tag}.jpg")))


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
    if a.clip:
        edit = p.load(a.variant)
        c = next(c for c in edit["clips"] if c["id"] == a.clip)
        sid, s, e = c.get("audio_source", c["source"]), c["in"], c["out"]
    else:
        sid = a.source
        s, e = parse_range(a.range)
    print(edge_report(p.audio_path(sid, 16000), s, e))


def cmd_timeline(a):
    p = Project.find()
    edit = p.load(a.variant)
    for r, c in zip(timeline(edit), edit["clips"]):
        extra = f" x{c['speed']}" if c.get("speed", 1) != 1 else ""
        extra += " mute" if c.get("mute") else ""
        extra += f" music:{c['music']}" if c.get("music") else ""
        print(f"{c['id']:5} {fmt_time(r['start'])}-{fmt_time(r['end'])}  {c['source']}:{c['in']:.2f}-{c['out']:.2f}"
              f"{extra}  [{c.get('layout', 'full')}{'+' + c['camera'] if c.get('camera') else ''}]  {c.get('text', '')}")
    tl = timeline(edit)
    print(f"total {fmt_time(tl[-1]['end']) if tl else '0'}  ({edit['variant']} v{edit['version']})")


# ---- render & review ----------------------------------------------------------------
def cmd_render(a):
    from .render.pipeline import render
    p = Project.find()
    raw = p.load_raw()
    name = a.variant or p.active(raw)
    errs = validate(p.load(name))
    if errs:
        raise SystemExit("edit.json invalid:\n  " + "\n  ".join(errs))
    p.save_raw(raw, note=a.note, only=[name])
    print(render(p, "final" if a.final else "preview", jobs=a.jobs, variant=name))


def cmd_verify(a):
    from .verify import verify
    p = Project.find()
    issues = verify(p, p.load(a.variant))
    for cid, msg in issues:
        print(f"{cid:5} {msg}")
    print(f"{len(issues)} issue(s)")


def cmd_comments(a):
    p = Project.find()
    raw, data = p.load_raw(), p.load_comments()
    shown = [c for c in data["comments"] if (a.all or c["status"] in ("open", "working", "question"))
             and (not a.variant or c.get("variant") == a.variant)]
    for c in shown:
        v = c.get("variant") or p.active(raw)
        where = cm.describe_anchor(p.load(v), c["anchor"]) if v in raw["variants"] else f"(variant {v} deleted)"
        print(f"{c['id']} [{c['status']}] {v} · round {c['round']} — {where}")
        print(f"    {c['author']}: {c['text']}")
        for r in c["replies"]:
            print(f"    ↳ {r['author']}: {r['text']}")
    drafts = sum(c["status"] == "draft" for c in data["comments"])
    print(f"{len(shown)} shown, {drafts} unsent draft(s), next round {data.get('round', 1)}")


def cmd_reply(a):
    p = Project.find()
    data = p.load_comments()
    c = next((c for c in data["comments"] if c["id"] == a.id), None)
    if c is None:
        raise SystemExit(f"no comment {a.id}")
    cm.reply(data, a.id, a.text, a.status, p.load(c.get("variant"))["version"])
    p.save_comments(data)


def cmd_serve(a):
    from .server.app import serve
    serve(Project.find(), a.port, a.open)


def cmd_status(a):
    p = Project.find()
    print(read_json(p.cache("status.json"), {"state": "never rendered"}))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="clipkit", description=__doc__)
    ap.add_argument("--variant", "-V", help="variant to work on (default: the active one)")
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
    c("variants", cmd_variants, "list variants (* = active)")
    sp = c("fork", cmd_fork, "duplicate a variant (default: the active one)")
    sp.add_argument("name")
    sp.add_argument("--from", dest="source")
    sp.add_argument("--note", "-m")
    sp.add_argument("--use", action="store_true", help="make the new variant active")
    sp = c("use", cmd_use, "set the active variant")
    sp.add_argument("name")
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
    sp = c("comments", cmd_comments, "list open review comments (all variants unless --variant)")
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
    if a.cmd not in ("comments", "reply", "timeline", "status", "variants", "fork", "use"):
        require_tools()
    a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
