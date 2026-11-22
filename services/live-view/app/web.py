#!/usr/bin/env python3
"""lab-live web (ADR 0009): the live values of the lab servers in the browser.

Step e1: serves one page (web/index.html) and a live stream (/events,
Server-Sent Events) with every server's latest values, once per second.
Uses agents.py, like the terminal viewer cli.py.
"""
import argparse
import asyncio
import json
import os
import sys

from aiohttp import web

from agents import from_args, from_config, parse_address

DEFAULT_CONFIG = "/etc/lab-live/agents.json"
HERE = os.path.dirname(os.path.abspath(__file__))
# The page: next to web.py (copied by hand / installed), or in the repo layout.
PAGE_CANDIDATES = [os.path.join(HERE, "index.html"), os.path.join(HERE, "..", "web", "index.html")]


def snapshot(agents: list) -> list:
    """What the page gets every second: one entry per server, values as the agent sent them."""
    return [{"name": a.name, "online": a.online, "error": a.error, "latest": a.latest}
            for a in agents]


async def page(request: web.Request) -> web.FileResponse:
    return web.FileResponse(request.app["page"])


async def events(request: web.Request) -> web.StreamResponse:
    """Server-Sent Events: one "data: <json>" message per second until the browser leaves."""
    resp = web.StreamResponse(headers={"Content-Type": "text/event-stream",
                                       "Cache-Control": "no-cache"})
    await resp.prepare(request)
    try:
        while True:
            data = json.dumps(snapshot(request.app["agents"]))
            await resp.write(f"data: {data}\n\n".encode())
            await asyncio.sleep(1)
    except (ConnectionResetError, asyncio.CancelledError):   # tab closed
        pass
    return resp


async def start_agents(app: web.Application) -> None:
    app["tasks"] = [asyncio.create_task(a.run()) for a in app["agents"]]


async def stop_agents(app: web.Application) -> None:
    for t in app["tasks"]:
        t.cancel()


def main() -> None:
    p = argparse.ArgumentParser(description="Live usage of the lab servers in the browser (ADR 0009)")
    p.add_argument("--listen", default="127.0.0.1:8090", metavar="HOST:PORT",
                   help="where the page is served (default: %(default)s, the Pi itself only)")
    p.add_argument("--agent", action="append", default=[], metavar="NAME=HOST:PORT",
                   help="watch this agent instead of the config file (repeat for more)")
    p.add_argument("--config", default=DEFAULT_CONFIG, help="list of agents (default: %(default)s)")
    args = p.parse_args()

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
    app.router.add_get("/", page)
    app.router.add_get("/events", events)
    app.on_startup.append(start_agents)
    app.on_cleanup.append(stop_agents)
    web.run_app(app, host=host, port=port, print=lambda _: print(
        f"lab-live web: http://{host}:{port}/  ({len(agents)} servers, Ctrl+C to stop)", flush=True))


if __name__ == "__main__":
    main()
