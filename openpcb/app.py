"""Interface OpenPCB : serveur web local (127.0.0.1) affiché dans une fenêtre native (pywebview) ou le navigateur."""
from __future__ import annotations

import json
import queue
import secrets
import socket
import threading
import webbrowser
from pathlib import Path

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from . import __version__, ai, library, model, preview, tools
from . import config as config_mod

STATIC = Path(__file__).parent / "static"
TOKEN = secrets.token_urlsafe(24)
CONVERSATIONS: dict[str, ai.Conversation] = {}


def _auth(request: Request):
    if request.headers.get("x-openpcb-token") != TOKEN:
        raise PermissionError("Jeton invalide")


def api(fn):
    async def wrapper(request: Request):
        try:
            _auth(request)
            return await fn(request)
        except PermissionError as e:
            return JSONResponse({"error": str(e)}, status_code=403)
        except Exception as e:  # noqa: BLE001
            return JSONResponse({"error": f"{type(e).__name__}: {e}"}, status_code=400)
    return wrapper


async def index(request: Request):
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(html.replace("__TOKEN__", TOKEN).replace("__VERSION__", __version__))


async def static_file(request: Request):
    name = request.path_params["name"]
    f = (STATIC / name).resolve()
    if STATIC.resolve() not in f.parents or not f.is_file():
        return Response(status_code=404)
    return FileResponse(f)


@api
async def status(request: Request):
    w = tools.ws()
    return JSONResponse({"version": __version__, "kicad": w.kicad.as_dict(),
                         "config": config_mod.redacted(w.cfg), "config_path": str(config_mod.config_path())})


@api
async def save_config(request: Request):
    incoming = await request.json()
    w = tools.ws()
    new = config_mod.update_from_ui(w.cfg, incoming)
    config_mod.save(new)
    w.reload()
    return JSONResponse({"ok": True, "config": config_mod.redacted(w.cfg), "kicad": w.kicad.as_dict()})


@api
async def test_ai(request: Request):
    return JSONResponse(ai.test_connection(tools.ws().cfg))


@api
async def projects(request: Request):
    if request.method == "POST":
        d = await request.json()
        return JSONResponse(json.loads(tools.call("create_project", d)))
    return JSONResponse(tools.list_projects())


@api
async def project(request: Request):
    name = request.path_params["name"]
    p = tools.ws().project(name)
    s = p.summary()
    fab_dir = p.path / "fab"
    s["fab_files"] = sorted(str(f.relative_to(p.path)).replace("\\", "/") for f in fab_dir.glob("*") if f.is_file()) \
        if fab_dir.exists() else []
    s["path"] = str(p.path)
    return JSONResponse(s)


@api
async def project_svg(request: Request):
    p = tools.ws().project(request.path_params["name"])
    if not p.components:
        return Response('<svg xmlns="http://www.w3.org/2000/svg"/>', media_type="image/svg+xml")
    if not (p.path / f"{p.name}.kicad_pcb").exists():
        tools.call("generate_kicad", {"project": p.name})
    return Response(preview.build_svg(p, tools.ws().libs), media_type="image/svg+xml")


@api
async def project_file(request: Request):
    p = tools.ws().project(request.path_params["name"])
    rel = request.query_params.get("path", "")
    f = (p.path / rel).resolve()
    if p.path.resolve() not in f.parents or not f.is_file():
        return Response(status_code=404)
    return FileResponse(f, filename=f.name)


@api
async def action(request: Request):
    name = request.path_params["tool"]
    if name not in tools.TOOLS:
        return JSONResponse({"error": "Action inconnue"}, status_code=404)
    args = await request.json() if request.headers.get("content-length") not in (None, "0") else {}
    return JSONResponse(json.loads(tools.call(name, args)))


@api
async def lib_search(request: Request):
    q = request.query_params
    return JSONResponse({"parts": library.search(q.get("q", ""), q.get("category", ""), q.get("basic") == "1", 200),
                         "categories": library.categories()})


@api
async def lcsc(request: Request):
    return JSONResponse(json.loads(tools.call("lcsc_search", {"query": request.query_params.get("q", "")})))


@api
async def chat(request: Request):
    d = await request.json()
    project_name = d.get("project") or ""
    conv = CONVERSATIONS.setdefault(project_name, ai.Conversation(project_name or None))
    if d.get("reset"):
        CONVERSATIONS[project_name] = ai.Conversation(project_name or None)
        return JSONResponse({"ok": True})
    q: queue.Queue = queue.Queue()

    def worker():
        ai.run(conv, d["message"], tools.ws().cfg, on_event=lambda e: q.put(e.as_dict()))
        q.put(None)

    threading.Thread(target=worker, daemon=True).start()

    def stream():
        while True:
            item = q.get()
            if item is None:
                yield json.dumps({"kind": "done"}) + "\n"
                return
            yield json.dumps(item, ensure_ascii=False) + "\n"

    return StreamingResponse(stream(), media_type="application/x-ndjson")


def build_app() -> Starlette:
    return Starlette(routes=[
        Route("/", index),
        Route("/static/{name}", static_file),
        Route("/api/status", status),
        Route("/api/config", save_config, methods=["POST"]),
        Route("/api/test-ai", test_ai, methods=["POST"]),
        Route("/api/projects", projects, methods=["GET", "POST"]),
        Route("/api/projects/{name}", project),
        Route("/api/projects/{name}/board.svg", project_svg),
        Route("/api/projects/{name}/file", project_file),
        Route("/api/action/{tool}", action, methods=["POST"]),
        Route("/api/library", lib_search),
        Route("/api/lcsc", lcsc),
        Route("/api/chat", chat, methods=["POST"]),
    ])


def _free_port(preferred: int = 8765) -> int:
    for port in (preferred, 0):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    return preferred


def serve(open_window: bool = True, port: int | None = None):
    import uvicorn

    port = port or _free_port()
    url = f"http://127.0.0.1:{port}/"
    server = uvicorn.Server(uvicorn.Config(build_app(), host="127.0.0.1", port=port, log_level="warning"))
    if not open_window:
        print(f"OpenPCB : {url}")
        server.run()
        return
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    try:
        import webview  # pywebview (fenêtre native Windows / WebView2)
    except ImportError:
        webbrowser.open(url)
        th.join()
        return
    webview.create_window("OpenPCB", url, width=1400, height=900, min_size=(1000, 650))
    webview.start()
    server.should_exit = True
