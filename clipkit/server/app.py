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
from ..util import log, read_json

STATIC = Path(__file__).parent / "static"
MIN_CLIP = 0.2


class Renderer:
    """Runs preview renders in a background thread; coalesces requests made while busy."""

    def __init__(self, project):
        self.project = project
        self.lock = threading.Lock()
        self.pending = False
        self.running = False

    def request(self):
        with self.lock:
            self.pending = True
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
                self.pending = False
            try:
                render(self.project, "preview")
            except BaseException as ex:  # render() also records the error in status.json
                log(f"render failed: {ex}")


def build_app(project):
    renderer = Renderer(project)
    clients = set()

    def state():
        edit = project.load()
        return {
            "project": {"title": edit.get("title"), "version": edit["version"], "root": str(project.root)},
            "timeline": read_json(project.renders / "timeline.json"),
            "comments": project.load_comments(),
            "history": read_json(project.history_path, [])[-20:],
            "status": read_json(project.cache("status.json"), {"state": "never rendered"}),
        }

    async def index(request):
        return FileResponse(STATIC / "index.html")

    async def api_state(request):
        return JSONResponse(state())

    async def preview(request):
        p = project.renders / "preview.mp4"
        return FileResponse(p) if p.exists() else Response(status_code=404)

    async def thumb(request):
        p = project.dir / "thumbs" / Path(request.path_params["name"]).name
        return FileResponse(p) if p.exists() else Response(status_code=404)

    async def add_comment(request):
        body = await request.json()
        if not body.get("text", "").strip():
            return JSONResponse({"error": "empty comment"}, status_code=400)
        data = project.load_comments()
        c = cm.add(data, body["text"].strip(), body["anchor"])
        project.save_comments(data)
        return JSONResponse(c)

    async def edit_comment(request):
        body = await request.json()
        data = project.load_comments()
        c = next((c for c in data["comments"] if c["id"] == request.path_params["id"]), None)
        if c is None:
            return JSONResponse({"error": "not found"}, status_code=404)
        if request.method == "DELETE":
            if c["status"] != "draft":
                return JSONResponse({"error": "only drafts can be deleted"}, status_code=400)
            data["comments"].remove(c)
        elif "reply" in body:
            cm.reply(data, c["id"], body["reply"], body.get("status"), project.load()["version"], author="user")
            if c["status"] in ("done", "question", "wontfix") and body.get("reopen"):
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
        edit = project.load()
        c = next((c for c in edit["clips"] if c["id"] == body["clip"]), None)
        if c is None or body.get("edge") not in ("in", "out"):
            return JSONResponse({"error": "bad request"}, status_code=400)
        new = round(c[body["edge"]] + float(body["delta"]), 3)
        if body["edge"] == "in":
            new = max(0.0, min(new, c["out"] - MIN_CLIP))
        else:
            dur = edit["sources"][c["source"]].get("meta", {}).get("duration", 1e9)
            new = min(dur, max(new, c["in"] + MIN_CLIP))
        old = c[body["edge"]]
        c[body["edge"]] = new
        v = project.save(edit, note=f"{c['id']} {body['edge']} {old:.2f} → {new:.2f} (trim in UI)", author="user")
        project.commit(f"v{v}: trim {c['id']} {body['edge']} (UI)")
        renderer.request()
        return JSONResponse({"version": v, "value": new})

    async def rerender(request):
        renderer.request()
        return JSONResponse({"ok": True})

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

    watched = {project.edit_path, project.comments_path, project.history_path,
               project.renders / "timeline.json", project.renders / "preview.mp4", project.dir / "status.json"}

    async def watcher():
        project.renders.mkdir(exist_ok=True)
        async for changes in awatch(project.root, watch_filter=lambda _, p: Path(p) in watched,
                                    debounce=250, recursive=True):
            names = sorted({Path(p).name for _, p in changes})
            for q in list(clients):
                q.put_nowait({"type": "changed", "files": names})

    @contextlib.asynccontextmanager
    async def lifespan(app):
        task = asyncio.get_running_loop().create_task(watcher())
        yield
        task.cancel()

    routes = [
        Route("/", index),
        Route("/api/state", api_state),
        Route("/api/comments", add_comment, methods=["POST"]),
        Route("/api/comments/{id}", edit_comment, methods=["PATCH", "DELETE"]),
        Route("/api/submit", submit, methods=["POST"]),
        Route("/api/trim", trim, methods=["POST"]),
        Route("/api/render", rerender, methods=["POST"]),
        Route("/api/events", events),
        Route("/media/preview.mp4", preview, methods=["GET", "HEAD"]),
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
