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


async def page(request: web.Request) -> web.FileResponse:
    return web.FileResponse(request.app["page"], headers=NO_CACHE)   # read on every request: edit + F5 is enough


async def script(request: web.Request) -> web.FileResponse:
    """The built page logic: next to index.html (installed) or in dist/ (repo, npm run build)."""
    folder = os.path.dirname(request.app["page"])
    for f in (os.path.join(folder, "app.js"), os.path.join(folder, "dist", "app.js")):
        if os.path.isfile(f):
            return web.FileResponse(f, headers=NO_CACHE)
    raise web.HTTPNotFound(text="app.js not built yet: run `npm run build` in services/live-view/web\n")


async def info(request: web.Request) -> web.Response:
    """Device info of every server (model, OS, kernel, …), as its agent sent it in the
    first line of the current (or last) connection. The page asks only when a
    server's info_at in the stream changes: on opening, and after a reconnect."""
    return web.json_response({a.name: {"info": a.info, "at": a.info_at} for a in request.app["agents"]},
                             headers=NO_CACHE)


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

    app = web.Application()
    app["agents"], app["page"] = agents, page_file
    app["state"] = State()
    app["idle_exit"] = args.idle_exit if args.idle_exit is not None else (60 if sock else 0)
    app.router.add_get("/", page)
    app.router.add_get("/app.js", script)
    app.router.add_get("/events", events)
    app.router.add_get("/info", info)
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
