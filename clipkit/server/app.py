"""Review UI server: serves the preview, timeline metadata and comments of one project,
pushes file changes to the browser and re-renders after trims made in the UI."""
import asyncio
import contextlib
import json
import socket
import threading
import webbrowser
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from watchfiles import awatch

from .. import comments as cm
from ..project import timeline, valid_variant_name
from ..util import log, read_json

STATIC = Path(__file__).parent / "static"
MIN_CLIP = 0.2
WATCHED_NAMES = {"edit.json", "comments.json", "history.json", "status.json", "timeline.json", "preview.mp4"}


class Renderer:
    """Runs preview renders in a background thread; coalesces requests made while busy."""

    def __init__(self, project):
        self.project = project
        self.lock = threading.Lock()
        self.pending = []
        self.running = False

    def request(self, variant):
        with self.lock:
            if variant not in self.pending:
                self.pending.append(variant)
            if self.running:
                return
            self.running = True
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        from ..render.pipeline import render
        while True:
            with self.lock:
                if not self.pending:
                    self.running = False
                    return
                variant = self.pending.pop(0)
            try:
                render(self.project, "preview", variant=variant)
            except BaseException as ex:  # render() also records the error in status.json
                log(f"render failed: {ex}")


class ApiError(Exception):
    def __init__(self, msg, code=400):
        super().__init__(msg)
        self.code = code


def build_app(project):
    renderer = Renderer(project)
    clients = set()

    def variant_of(request, body=None):
        raw = project.load_raw()
        name = (body or {}).get("variant") or request.query_params.get("variant") or project.active(raw)
        if name not in raw["variants"]:
            raise ApiError(f"unknown variant {name}", 404)
        return raw, name

    def state(request):
        raw, name = variant_of(request)
        variants = []
        for n, v in raw["variants"].items():
            tl = timeline(project.load(n))
            variants.append({"name": n, "version": v.get("version", 1), "forked_from": v.get("forked_from"),
                             "clips": len(v["clips"]), "duration": tl[-1]["end"] if tl else 0})
        return {
            "project": {"title": raw.get("title"), "root": str(project.root), "active": project.active(raw)},
            "variant": {"name": name, "version": raw["variants"][name].get("version", 1)},
            "variants": variants,
            "timeline": read_json(project.renders / name / "timeline.json"),
            "comments": project.load_comments(),
            "history": [h for h in read_json(project.history_path, []) if h.get("variant", "main") == name][-30:],
            "status": read_json(project.cache("status.json"), {"state": "never rendered"}),
        }

    def handler(fn):
        async def wrapped(request):
            try:
                return await fn(request)
            except ApiError as ex:
                return JSONResponse({"error": str(ex)}, status_code=ex.code)
        return wrapped

    async def index(request):
        return FileResponse(STATIC / "index.html")

    async def api_state(request):
        return JSONResponse(state(request))

    async def preview(request):
        p = project.renders / Path(request.path_params["variant"]).name / "preview.mp4"
        return FileResponse(p) if p.exists() else Response(status_code=404)

    async def thumb(request):
        p = project.dir / "thumbs" / Path(request.path_params["name"]).name
        return FileResponse(p) if p.exists() else Response(status_code=404)

    async def add_comment(request):
        body = await request.json()
        _, name = variant_of(request, body)
        if not body.get("text", "").strip():
            raise ApiError("empty comment")
        anchor = body.get("anchor") or {"type": "general"}
        if anchor.get("type") not in ("clip", "range", "general"):
            raise ApiError("bad anchor")
        data = project.load_comments()
        c = cm.add(data, body["text"].strip(), anchor, name)
        project.save_comments(data)
        return JSONResponse(c)

    async def edit_comment(request):
        body = await request.json() if request.method == "PATCH" else {}
        data = project.load_comments()
        c = next((c for c in data["comments"] if c["id"] == request.path_params["id"]), None)
        if c is None:
            raise ApiError("not found", 404)
        if request.method == "DELETE":
            if c["status"] != "draft":
                raise ApiError("only drafts can be deleted")
            data["comments"].remove(c)
        elif "reply" in body:
            version = project.load(c["variant"])["version"] if c.get("variant") in project.load_raw()["variants"] else None
            cm.reply(data, c["id"], body["reply"], None, version, author="user")
            if body.get("reopen") and c["status"] in ("done", "question", "wontfix"):
                c["status"] = "draft"
        else:
            if "text" in body and c["status"] == "draft":
                c["text"] = body["text"]
            if body.get("status") in ("draft", "done", "wontfix"):
                c["status"] = body["status"]
        project.save_comments(data)
        return JSONResponse({"ok": True})

    async def submit(request):
        data = project.load_comments()
        n, ids = cm.submit_round(data)
        project.save_comments(data)
        return JSONResponse({"round": n, "comments": ids})

    async def trim(request):
        body = await request.json()
        raw, name = variant_of(request, body)
        clips = raw["variants"][name]["clips"]
        c = next((c for c in clips if c["id"] == body.get("clip")), None)
        if c is None or body.get("edge") not in ("in", "out"):
            raise ApiError("bad request")
        new = round(c[body["edge"]] + float(body["delta"]), 3)
        if body["edge"] == "in":
            new = max(0.0, min(new, c["out"] - MIN_CLIP))
        else:
            dur = raw["sources"][c["source"]].get("meta", {}).get("duration", 1e9)
            new = min(dur, max(new, c["in"] + MIN_CLIP))
        old = c[body["edge"]]
        c[body["edge"]] = new
        project.save_raw(raw, note=f"{c['id']} {body['edge']} {old:.2f} → {new:.2f} (trim in UI)",
                         author="user", only=[name])
        renderer.request(name)
        return JSONResponse({"version": raw["variants"][name]["version"], "value": new})

    async def rerender(request):
        body = await request.json() if request.headers.get("content-length") not in (None, "0") else {}
        _, name = variant_of(request, body)
        renderer.request(name)
        return JSONResponse({"ok": True})

    async def fork(request):
        body = await request.json()
        raw, src = variant_of(request, {"variant": body.get("from")})
        name = (body.get("name") or "").strip().lower()
        if not valid_variant_name(name):
            raise ApiError("Name: Kleinbuchstaben, Ziffern, - und _ (max. 32 Zeichen)")
        if name in raw["variants"]:
            raise ApiError(f"Variante {name} gibt es schon")
        project.fork(raw, src, name)
        renderer.request(name)
        return JSONResponse({"name": name})

    async def events(request):
        q = asyncio.Queue()
        clients.add(q)

        async def gen():
            try:
                yield "data: {\"type\": \"hello\"}\n\n"
                while True:
                    try:
                        msg = await asyncio.wait_for(q.get(), 20)
                        yield f"data: {json.dumps(msg)}\n\n"
                    except asyncio.TimeoutError:
                        yield ": ping\n\n"
            finally:
                clients.discard(q)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    def interesting(_, path):
        p = Path(path)
        if p.name not in WATCHED_NAMES:
            return False
        rel = p.relative_to(project.root).parts
        return len(rel) == 1 or rel[0] == "renders" or rel == (".clipkit", "status.json")

    async def watcher():
        async for changes in awatch(project.root, watch_filter=interesting, debounce=250, recursive=True):
            files = sorted({str(Path(p).relative_to(project.root)) for _, p in changes})
            for q in list(clients):
                q.put_nowait({"type": "changed", "files": files})

    @contextlib.asynccontextmanager
    async def lifespan(app):
        task = asyncio.get_running_loop().create_task(watcher())
        yield
        task.cancel()

    routes = [
        Route("/", index),
        Route("/api/state", handler(api_state)),
        Route("/api/comments", handler(add_comment), methods=["POST"]),
        Route("/api/comments/{id}", handler(edit_comment), methods=["PATCH", "DELETE"]),
        Route("/api/submit", handler(submit), methods=["POST"]),
        Route("/api/trim", handler(trim), methods=["POST"]),
        Route("/api/render", handler(rerender), methods=["POST"]),
        Route("/api/variants", handler(fork), methods=["POST"]),
        Route("/api/events", events),
        Route("/media/{variant}/preview.mp4", preview, methods=["GET", "HEAD"]),
        Route("/media/thumbs/{name}", thumb, methods=["GET", "HEAD"]),
        Mount("/static", StaticFiles(directory=STATIC)),
    ]
    return Starlette(routes=routes, lifespan=lifespan)


def free_port(start):
    """First port from `start` that is free on both IPv4 and IPv6 localhost
    (a service on ::1 would otherwise capture http://localhost)."""
    for port in range(start, start + 100):
        ok = True
        for fam, host in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
            with socket.socket(fam, socket.SOCK_STREAM) as s:
                try:
                    s.bind((host, port))
                except OSError:
                    ok = False
        if ok:
            return port
    raise SystemExit(f"no free port near {start}")


def serve(project, port=4410, open_browser=False):
    port = free_port(port)
    url = f"http://localhost:{port}"
    log(f"clipkit review UI for {project.root.name}: {url}")
    if open_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    uvicorn.run(build_app(project), host="127.0.0.1", port=port, log_level="warning")
