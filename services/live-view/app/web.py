#!/usr/bin/env python3
"""lab-live web (ADR 0009): the live values of the lab servers in the browser.

Serves one page (web/index.html) and a live stream (/events, Server-Sent
Events): once per second the number of open pages and every server's latest
values. Uses agents.py, like the terminal viewer cli.py.

Started by systemd on the first visit (socket activation): it then exits by
itself when no page has been open for --idle-exit seconds, and systemd starts
it again on the next visit. Started by hand (development), it keeps running.
"""
import argparse
import asyncio
import json
import os
import signal
import socket
import sys
import time
from dataclasses import dataclass, field

from aiohttp import web

from agents import from_args, from_config, parse_address
import history

DEFAULT_CONFIG = "/etc/lab-live/agents.json"
IDLE_CHECK_S = 5
HERE = os.path.dirname(os.path.abspath(__file__))
# The page: next to web.py, or in the repo / installed layout (../web/).
PAGE_CANDIDATES = [os.path.join(HERE, "index.html"), os.path.join(HERE, "..", "web", "index.html")]


@dataclass
class State:
    """What changes while running (kept out of the app object itself, as aiohttp wants)."""
    viewers: int = 0                                # open pages (/events connections)
    idle_since: float = field(default_factory=time.monotonic)   # idle from the start until a page opens


def log(msg: str) -> None:
    print(f"lab-live web: {msg}", flush=True)       # stdout goes to the journal under systemd


def systemd_socket():
    """The listening socket handed over by systemd, or None when started by hand."""
    if os.environ.get("LISTEN_PID") == str(os.getpid()) and int(os.environ.get("LISTEN_FDS", "0")) >= 1:
        return socket.socket(fileno=3)              # systemd's first socket is always fd 3
    return None


def snapshot(app: web.Application) -> dict:
    """What the page gets every second."""
    return {
        "viewers": app["state"].viewers,
        "servers": [{"name": a.name, "online": a.online, "error": a.error, "latest": a.latest,
                     "info_at": a.info_at}              # the info itself: /info, only when this changes
                    for a in app["agents"]],
    }


# Browsers must ask before reusing the page or app.js (they still keep a copy;
# unchanged = a short "304 Not Modified"). Without this, a browser can keep an
# old app.js after an update, even across a normal reload.
NO_CACHE = {"Cache-Control": "no-cache"}


# Preview only (--dev-reload): added to the page, never on the servers.
# Reloads the page when /dev-reload says a file changed, and after web.py was
# restarted (the stream drops, the browser reconnects by itself).
DEV_RELOAD_JS = """<script>
  // Preview only (web.py --dev-reload): reload when index.html or app.js changes.
  (() => {
    let lost = false;
    const s = new EventSource("/dev-reload");
    s.onmessage = () => location.reload();
    s.onerror = () => { lost = true; };
    s.onopen = () => { if (lost) location.reload(); };
  })();
</script>
"""


SCRIPTS = ("app.js", "users.js")                    # built page logic (npm run build)


def script_file(app: web.Application, name: str = "app.js"):
    """The built page logic: next to index.html (installed) or in dist/ (repo, npm run build)."""
    folder = os.path.dirname(app["pages"]["live"])
    for f in (os.path.join(folder, name), os.path.join(folder, "dist", name)):
        if os.path.isfile(f):
            return f
    return None


def page_handler(key: str):
    """GET handler for one page of the lab site: "home" (/), "live" (/liveview/), "users" (/users/)."""
    async def page(request: web.Request) -> web.StreamResponse:
        file = request.app["pages"][key]
        if request.app["dev_reload"]:               # preview: the same page plus the reload script
            with open(file) as f:
                html = f.read().replace("</body>", DEV_RELOAD_JS + "</body>", 1)
            return web.Response(text=html, content_type="text/html", headers=NO_CACHE)
        return web.FileResponse(file, headers=NO_CACHE)   # read on every request: edit + F5 is enough
    return page


def script_handler(name: str):
    async def script(request: web.Request) -> web.FileResponse:
        f = script_file(request.app, name)
        if f is None:
            raise web.HTTPNotFound(text=f"{name} not built yet: run `npm run build` in services/live-view/web\n")
        return web.FileResponse(f, headers=NO_CACHE)
    return script


def redirect_to(path: str):
    async def redirect(request: web.Request) -> web.Response:
        raise web.HTTPFound(path)
    return redirect


async def accounts(request: web.Request) -> web.Response:
    """/users/accounts: the accounts on every server (experiment). Today only from a
    file given with --users (the preview's fake data, dev/mock_users.json); read on
    every request, so an edit shows on the next reload."""
    path = request.app["users_file"]
    if not path:
        return web.json_response({"error": "no accounts source (web.py --users FILE)"}, status=404,
                                 headers=NO_CACHE)
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        return web.json_response({"error": f"accounts file: {e}"}, status=500, headers=NO_CACHE)
    return web.json_response(data, headers=NO_CACHE)


async def dev_reload(request: web.Request) -> web.StreamResponse:
    """Preview only: one "reload" message as soon as a page or its script changes on disk."""
    app = request.app

    def stamp() -> tuple:
        files = [*app["pages"].values(), *(script_file(app, n) or "" for n in SCRIPTS)]
        return tuple(os.path.getmtime(f) if os.path.isfile(f) else 0 for f in files)

    resp = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache"})
    await resp.prepare(request)
    first = stamp()
    try:
        while stamp() == first:
            await asyncio.sleep(0.5)
        await asyncio.sleep(0.3)                    # let the writer finish the file
        await resp.write(b"data: reload\n\n")
    except (ConnectionResetError, asyncio.CancelledError):    # page closed or reloaded
        pass
    return resp


async def info(request: web.Request) -> web.Response:
    """Device info of every server (model, OS, kernel, …), as its agent sent it in the
    first line of the current (or last) connection. The page asks only when a
    server's info_at in the stream changes: on opening, and after a reconnect."""
    return web.json_response({a.name: {"info": a.info, "at": a.info_at} for a in request.app["agents"]},
                             headers=NO_CACHE)


async def graphs(request: web.Request) -> web.Response:
    """The graph ranges, and which values have history (ADR 0018). Not the queries."""
    return web.json_response(history.public(request.app["graphs"]), headers=NO_CACHE)


async def history_view(request: web.Request) -> web.Response:
    """/history?server=NAME&metric=KEY&range=ID: past values from Prometheus.
    Only names from the known lists; anything else is refused (400)."""
    app, q = request.app, request.query
    server, metric, range_id = q.get("server", ""), q.get("metric", ""), q.get("range", "")
    ranges = {r["id"] for r in app["graphs"]["ranges"] if r.get("source") == "history"}
    if (server not in {a.name for a in app["agents"]} or metric not in app["graphs"]["metrics"]
            or range_id not in ranges):
        raise web.HTTPBadRequest(text="unknown server, metric or range\n")
    try:
        data = await history.query(app["graphs"], app["prometheus"], server, metric, range_id)
    except history.HistoryError as e:
        return web.json_response({"error": str(e)}, status=502, headers=NO_CACHE)
    return web.json_response(data, headers=NO_CACHE)


async def events(request: web.Request) -> web.StreamResponse:
    """Server-Sent Events: one "data: <json>" message per second until the page is closed."""
    app, state = request.app, request.app["state"]
    resp = web.StreamResponse(headers={"Content-Type": "text/event-stream",
                                       "Cache-Control": "no-cache"})
    await resp.prepare(request)
    state.viewers += 1
    log(f"viewer connected ({state.viewers} watching)")
    try:
        while True:
            await resp.write(f"data: {json.dumps(snapshot(app))}\n\n".encode())
            await asyncio.sleep(1)
    except (ConnectionResetError, asyncio.CancelledError):    # page closed
        pass
    finally:
        state.viewers -= 1
        if state.viewers == 0:
            state.idle_since = time.monotonic()
        log(f"viewer left ({state.viewers} watching)")
    return resp


async def idle_watch(app: web.Application) -> None:
    """Exit cleanly after idle_exit seconds without any open page."""
    state = app["state"]
    while True:
        await asyncio.sleep(IDLE_CHECK_S)
        if state.viewers == 0 and time.monotonic() - state.idle_since >= app["idle_exit"]:
            log(f"no viewers for {app['idle_exit']} s, exiting (systemd starts me again on the next visit)")
            signal.raise_signal(signal.SIGTERM)    # aiohttp shuts down cleanly on SIGTERM
            return


async def start_background(app: web.Application) -> None:
    app["tasks"] = [asyncio.create_task(a.run()) for a in app["agents"]]
    if app["idle_exit"] > 0:
        app["tasks"].append(asyncio.create_task(idle_watch(app)))


async def stop_background(app: web.Application) -> None:
    for t in app["tasks"]:
        t.cancel()


def main() -> None:
    p = argparse.ArgumentParser(description="Live usage of the lab servers in the browser (ADR 0009)")
    p.add_argument("--listen", default="127.0.0.1:8090", metavar="HOST:PORT",
                   help="where the page is served when started by hand (default: %(default)s); "
                        "under systemd the socket comes from systemd")
    p.add_argument("--agent", action="append", default=[], metavar="NAME=HOST:PORT",
                   help="watch this agent instead of the config file (repeat for more)")
    p.add_argument("--config", default=DEFAULT_CONFIG, help="list of agents (default: %(default)s)")
    p.add_argument("--idle-exit", type=int, default=None, metavar="SECONDS",
                   help="exit after this long without viewers; 0 = never "
                        "(default: 60 under systemd, 0 when started by hand)")
    p.add_argument("--look", metavar="DIR",
                   help="preview only: also serve DIR/css, DIR/js, DIR/img (a website build, "
                        "e.g. ~/.cache/home-lab/website-deploy/_site). On the Pi, Caddy serves "
                        "them (ADR 0016), so the service never uses this")
    p.add_argument("--prometheus", default="http://127.0.0.1:9090", metavar="URL",
                   help="where the history comes from (default: %(default)s, Prometheus on the Pi)")
    p.add_argument("--graphs", metavar="FILE",
                   help="graph ranges and queries (JSON); default: /etc/lab-live/graphs.json "
                        "if it exists, else the built-in ones (history.py)")
    p.add_argument("--dev-reload", action="store_true",
                   help="preview only: the page reloads itself when index.html or app.js changes "
                        "(dev/preview.sh). Never used by the service")
    p.add_argument("--users", metavar="FILE",
                   help="experiment: accounts shown on /users/ (JSON, e.g. dev/mock_users.json "
                        "with fake data). Without it /users/ says there is no source")
    args = p.parse_args()

    sock = systemd_socket()
    try:
        agents = from_args(args.agent) if args.agent else from_config(args.config)
        host, port = parse_address(args.listen)
    except (OSError, ValueError, KeyError) as e:
        sys.exit(f"lab-live web: {e}")
    page_file = next((f for f in PAGE_CANDIDATES if os.path.isfile(f)), None)
    if page_file is None:
        sys.exit(f"lab-live web: page not found (looked for {', '.join(PAGE_CANDIDATES)})")

    folder = os.path.dirname(page_file)
    app = web.Application()
    app["agents"] = agents
    app["pages"] = {"live": page_file,                                  # index.html
                    "home": os.path.join(folder, "home.html"),
                    "users": os.path.join(folder, "users.html")}
    app["users_file"] = os.path.expanduser(args.users) if args.users else None
    app["state"] = State()
    app["idle_exit"] = args.idle_exit if args.idle_exit is not None else (60 if sock else 0)
    # Lab site (experiment): / home page, /liveview/ the live view, /users/ the accounts.
    # The pages use relative links, so each one finds its data under its own path.
    app.router.add_get("/", page_handler("home"))
    app.router.add_get("/liveview", redirect_to("/liveview/"))
    app.router.add_get("/liveview/", page_handler("live"))
    app.router.add_get("/users", redirect_to("/users/"))
    app.router.add_get("/users/", page_handler("users"))
    app.router.add_get("/users/users.js", script_handler("users.js"))
    app.router.add_get("/users/accounts", accounts)
    app.router.add_get("/users/events", events)          # online state + who is active now
    for prefix in ("/liveview", ""):                     # "": the old addresses keep working
        app.router.add_get(f"{prefix}/app.js", script_handler("app.js"))
        app.router.add_get(f"{prefix}/events", events)
        app.router.add_get(f"{prefix}/info", info)
        app.router.add_get(f"{prefix}/graphs", graphs)
        app.router.add_get(f"{prefix}/history", history_view)
    app["prometheus"] = args.prometheus.rstrip("/")
    try:
        app["graphs"] = history.load_graphs(args.graphs)
    except (OSError, ValueError) as e:
        sys.exit(f"lab-live web: graphs config: {e}")
    app["dev_reload"] = args.dev_reload
    if args.dev_reload:
        app.router.add_get("/dev-reload", dev_reload)
    if args.look:
        for part in ("css", "js", "img"):
            app.router.add_static(f"/{part}/", os.path.join(os.path.expanduser(args.look), part))
    app.on_startup.append(start_background)
    app.on_cleanup.append(stop_background)

    where = f"systemd socket {sock.getsockname()}" if sock else f"http://{host}:{port}/"
    idle = f"exits after {app['idle_exit']} s without viewers" if app["idle_exit"] else "keeps running"
    start_msg = f"started on {where}, {len(agents)} servers, {idle}"
    if sock:
        web.run_app(app, sock=sock, print=lambda _: log(start_msg))
    else:
        web.run_app(app, host=host, port=port, print=lambda _: log(start_msg + " (Ctrl+C to stop)"))
    log("stopped")


if __name__ == "__main__":
    main()
