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
import ipaddress
import json
import os
import signal
import socket
import sys
import time
from dataclasses import dataclass, field

from aiohttp import web

from agents import from_args, from_config, parse_address
import actions
import history
import pending

DEFAULT_CONFIG = "/etc/lab-live/agents.json"
IDLE_CHECK_S = 5
HERE = os.path.dirname(os.path.abspath(__file__))
# The page: next to web.py, or in the installed layout (../web/). Its source is
# in the website repo (tools/lab/); the laptop preview points LAB_LIVE_PAGES there.
PAGE_CANDIDATES = [os.path.join(HERE, "index.html"), os.path.join(HERE, "..", "web", "index.html")]
if os.environ.get("LAB_LIVE_PAGES"):
    PAGE_CANDIDATES.insert(0, os.path.join(os.environ["LAB_LIVE_PAGES"], "index.html"))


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
    """GET handler for one page of the lab site: "home" (/), "live" (/live-view/), "users" (/users/)."""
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
            raise web.HTTPNotFound(text=f"{name} not built yet: run `npm run build` in the website repo's tools/lab\n")
        return web.FileResponse(f, headers=NO_CACHE)
    return script


def redirect_to(path: str):
    async def redirect(request: web.Request) -> web.Response:
        raise web.HTTPFound(path)
    return redirect


def moved(old: str, new: str):
    """An address that moved for good: same rest of the path and query, under `new`.
    301 for GET/HEAD (bookmarks, links); 308 otherwise, so a POST stays a POST."""
    async def handler(request: web.Request) -> web.Response:
        url = new + request.path[len(old):]
        if request.query_string:
            url += "?" + request.query_string
        if request.method in ("GET", "HEAD"):
            raise web.HTTPMovedPermanently(url)
        raise web.HTTPPermanentRedirect(url)
    return handler


# ---- Roles for the users page (ADR 0019): who may see what, from Tailscale ----
#
# The Tailscale policy gives each person a role for the lab site as an app
# capability ("grant"): {"users": "admin"} or {"users": "view"}. `tailscale whois`
# on the visitor's Tailscale address returns it. No role = 403 (default deny).

LAB_CAP = "polcarboni.dev/cap/lab"
GUARDED = ("/users", "/auth")           # paths that need a role (prefixes)
LIVE = "/live-view"                      # the live view's address (was /liveview until 2026-12-14)
WHOIS_CACHE_S = 30                       # a role change shows within this time
WHOIS_TIMEOUT_S = 3


def client_ip(request: web.Request):
    """The visitor's address. Behind Caddy (connection from localhost) it is the
    last X-Forwarded-For entry, which Caddy sets itself (no trusted_proxies, so a
    value sent by the browser is replaced). None if missing or not an address."""
    remote = request.remote or ""
    if remote in ("127.0.0.1", "::1"):
        remote = request.headers.get("X-Forwarded-For", "").split(",")[-1].strip()
    try:
        return str(ipaddress.ip_address(remote))
    except ValueError:
        return None


async def whois(app: web.Application, ip: str) -> dict:
    """Who a Tailscale address is: {"role": "admin" | "view" | None, "login",
    "name" (display name), "device", "kind": "computer" | "mobile"}.
    Cached for WHOIS_CACHE_S."""
    cache, now = app["whois_cache"], time.monotonic()
    hit = cache.get(ip)
    if hit and now - hit[0] < WHOIS_CACHE_S:
        return hit[1]
    role, login, name, device, kind = None, "?", "", "", "computer"
    try:
        proc = await asyncio.create_subprocess_exec(
            "tailscale", "whois", "--json", ip,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), WHOIS_TIMEOUT_S)
        except asyncio.TimeoutError:
            proc.kill()
            raise
        if proc.returncode == 0:
            who = json.loads(out)
            profile, node = who.get("UserProfile") or {}, who.get("Node") or {}
            login = profile.get("LoginName", "?")
            name = profile.get("DisplayName", "")
            device = node.get("ComputedName") or (node.get("Name") or "").split(".")[0]
            # Phones and tablets: the OS Tailscale reports (iPads say "iOS" too)
            os_name = ((node.get("Hostinfo") or {}).get("OS") or "").lower()
            kind = "mobile" if os_name in ("ios", "ipados", "android") else "computer"
            values = {c.get("users") for c in (who.get("CapMap") or {}).get(LAB_CAP) or []
                      if isinstance(c, dict)}
            role = "admin" if "admin" in values else "view" if "view" in values else None
    except (OSError, ValueError, asyncio.TimeoutError) as e:
        log(f"whois {ip} failed: {e}")
    info = {"role": role, "login": login, "name": name, "device": device, "kind": kind}
    cache[ip] = (now, info)
    return info


async def visitor(request: web.Request) -> dict:
    """The visitor as whois() describes it (fixed values in the preview)."""
    app = request.app
    if app["auth"] == "off":                         # preview only (dev/preview.sh)
        return {"role": app["dev_role"], "login": "preview", "name": "Preview visitor",
                "device": "this laptop", "kind": app["dev_kind"]}
    ip = client_ip(request)
    if ip is None:
        return {"role": None, "login": "?", "name": "", "device": "", "kind": "computer"}
    return await whois(app, ip)


async def role_of(request: web.Request) -> tuple:
    who = await visitor(request)
    return who["role"], who["login"]


async def me(request: web.Request) -> web.Response:
    """/me: the visitor's own identity and role, for the home page. Open to every
    visitor (no role needed): it only tells you about yourself."""
    return web.json_response(await visitor(request), headers=NO_CACHE)


@web.middleware
async def role_guard(request: web.Request, handler):
    """Every /users… and /auth request needs a role; the role is kept for the handler."""
    if any(request.path == p or request.path.startswith(p + "/") for p in GUARDED):
        role, login = await role_of(request)
        if role is None:
            log(f"refused {request.path} for {login}")
            raise web.HTTPForbidden(text="403: no role for this lab page (Tailscale policy, ADR 0019)\n")
        request["role"] = role
    return await handler(request)


async def auth(request: web.Request) -> web.Response:
    """Caddy's forward_auth asks here before any /users/ request (ADR 0019).
    Reached only with a role (role_guard answers 403 otherwise)."""
    return web.Response(text="ok\n", headers={"X-Lab-Role": request["role"], **NO_CACHE})


def for_role(data: dict, role: str) -> dict:
    """What the role may see. "view": no keys, no homes, no login addresses,
    no leftover homes or service accounts (removed here, not only hidden)."""
    if role == "admin":
        return {**data, "role": "admin"}
    hosts = {}
    for name, host in (data.get("hosts") or {}).items():
        accounts = []
        for a in host.get("accounts", []):
            a = {k: v for k, v in a.items() if k not in ("keys", "home")}
            if a.get("last_login"):
                a["last_login"] = {"at": a["last_login"].get("at")}
            accounts.append(a)
        hosts[name] = {"accounts": accounts}
    return {**data, "hosts": hosts, "role": "view"}


async def accounts(request: web.Request) -> web.Response:
    """/users/accounts: the accounts on every server, as the visitor's role may see
    them. From the file given with --users (fake data in the preview and the demo;
    the Ansible snapshot later); read on every request."""
    path = request.app["users_file"]
    if not path:
        return web.json_response({"error": "no accounts source (web.py --users FILE)"}, status=404,
                                 headers=NO_CACHE)
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        return web.json_response({"error": f"accounts file: {e}"}, status=500, headers=NO_CACHE)
    return web.json_response(for_role(pending.for_page(data), request["role"]), headers=NO_CACHE)


# ---- Actions on processes and services (ADR 0020), phase 0: simulation ----

async def admin_login(request: web.Request) -> str:
    """The admin's login, or 403. Checked on every action request, not only by hiding buttons."""
    who = await visitor(request)
    if who["role"] != "admin":
        log(f"action refused for {who['login']}: not an admin ({request.method} {request.path})")
        raise web.HTTPForbidden(text="403: admins only (ADR 0020)\n")
    return who["login"]


def agent_named(app: web.Application, name: str):
    agent = next((a for a in app["agents"] if a.name == name), None)
    if agent is None:
        raise web.HTTPBadRequest(text="unknown server\n")
    return agent


async def actions_info(request: web.Request) -> web.Response:
    """What the page may offer: the services on the restart list."""
    await admin_login(request)
    return web.json_response({"simulated": True, "restartable": list(actions.RESTARTABLE),
                              "nice_max": actions.NICE_MAX}, headers=NO_CACHE)


async def processes(request: web.Request) -> web.Response:
    """/processes?server=NAME&user=NAME: one person's processes (simulated in phase 0)."""
    await admin_login(request)
    agent = agent_named(request.app, request.query.get("server", ""))
    user = request.query.get("user", "")
    if user not in actions.people(agent) or user in actions.PROTECTED_USERS:
        raise web.HTTPBadRequest(text="not a person active on this server\n")
    procs = request.app["simulation"].processes(agent.name, user)
    return web.json_response({"server": agent.name, "user": user, "simulated": True,
                              "processes": procs}, headers=NO_CACHE)


async def action(request: web.Request) -> web.Response:
    """POST /action: one action, checked and logged (allowed or refused)."""
    login = await admin_login(request)
    if not actions.same_origin(request) or request.content_type != "application/json":
        log(f"action refused for {login}: not from the lab page (Origin / Content-Type)")
        raise web.HTTPForbidden(text="403: actions only from the lab page\n")
    try:
        body = await request.json()
        agent = agent_named(request.app, str(body.get("server", "")))
        req = actions.check(body, agent)
        result = request.app["simulation"].apply(agent.name, req)
    except (ValueError, AttributeError):
        raise web.HTTPBadRequest(text="JSON object expected\n")
    except actions.ActionError as e:
        log(f"action REFUSED by {login} on {body.get('server')}: {body.get('action')} -> {e}")
        return web.json_response({"ok": False, "message": str(e)}, status=409, headers=NO_CACHE)
    log(f"action by {login} on {agent.name}: {req} -> {result}")
    return web.json_response({"ok": True, "message": result}, headers=NO_CACHE)


# ---- Change requests from the users page (ADR 0019, phase 4) ----

async def requests_admin(request: web.Request, write: bool) -> str:
    """Admin login for the requests routes, or 403. Writes must also come from the lab page."""
    who = await visitor(request)
    if who["role"] != "admin":
        log(f"requests refused for {who['login']}: not an admin ({request.method})")
        raise web.HTTPForbidden(text="403: admins only (ADR 0019)\n")
    if not request.app["requests_file"]:
        raise web.HTTPNotFound(text="no requests file (web.py --requests FILE)\n")
    if write and (not actions.same_origin(request)
                  or (request.method == "POST" and request.content_type != "application/json")):
        log(f"requests refused for {who['login']}: not from the lab page (Origin / Content-Type)")
        raise web.HTTPForbidden(text="403: changes only from the lab page\n")
    return who["login"]


async def requests_list(request: web.Request) -> web.Response:
    """The pending requests, and the bounds the page may offer for limits."""
    await requests_admin(request, write=False)
    return web.json_response({"pending": pending.load(request.app["requests_file"]),
                              "bounds": pending.bounds(request.app["agents"])}, headers=NO_CACHE)


async def requests_add(request: web.Request) -> web.Response:
    """Check one request against users.yml (the accounts file) and the bounds; store it."""
    login = await requests_admin(request, write=True)
    app = request.app
    try:
        body = await request.json()
        with open(app["users_file"]) as f:
            data = json.load(f)
        req = pending.check(body, pending.for_page(data), pending.bounds(app["agents"]))
        entry = pending.add(app["requests_file"], req, login)
    except (ValueError, OSError) as e:
        raise web.HTTPBadRequest(text=f"bad request: {e}\n")
    except pending.RequestError as e:
        log(f"change request REFUSED from {login}: {e}")
        return web.json_response({"ok": False, "message": str(e)}, status=409, headers=NO_CACHE)
    what = "; ".join(f"{c['field']}{' ' + c['machine'] if c.get('machine') else ''}: {c['old']} -> {c['new']}"
                     for c in entry["changes"])
    log(f"change request {entry['id']} from {login}: {entry['kind']} {entry['name']}"
        f"{' key ' + entry['key_fp'] if entry.get('key_fp') else ''}{': ' + what if what else ''}")
    return web.json_response({"ok": True, "message": "Sent: pending until the owner applies it"},
                             headers=NO_CACHE)


async def requests_withdraw(request: web.Request) -> web.Response:
    login = await requests_admin(request, write=True)
    try:
        gone = pending.withdraw(request.app["requests_file"], request.match_info["id"])
    except pending.RequestError as e:
        return web.json_response({"ok": False, "message": str(e)}, status=409, headers=NO_CACHE)
    log(f"change request {gone['id']} withdrawn by {login}")
    return web.json_response({"ok": True, "message": "withdrawn"}, headers=NO_CACHE)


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
    stream = asyncio.current_task()
    app["streams"].add(stream)                     # closed by close_streams on shutdown
    try:
        while True:
            await resp.write(f"data: {json.dumps(snapshot(app))}\n\n".encode())
            await asyncio.sleep(1)
    except ConnectionResetError:                   # page closed
        pass
    # CancelledError (page closed, or shutdown) is NOT caught: swallowing it kept
    # web.py running after SIGTERM until systemd killed it (90 s).
    finally:
        app["streams"].discard(stream)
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


async def close_streams(app: web.Application) -> None:
    """On SIGTERM (systemctl stop, idle exit): end the open /events streams at once.
    They never end by themselves, and aiohttp would wait for them first."""
    for t in list(app["streams"]):
        t.cancel()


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
                   help="accounts shown on /users/ (JSON: dev/mock_users.json with fake data, "
                        "or the Ansible snapshot). Without it /users/ says there is no source")
    p.add_argument("--auth", choices=("tailscale", "off"), default="tailscale",
                   help="who may open /users/: 'tailscale' = the role from `tailscale whois` "
                        "(default; no role = 403), 'off' = everyone gets --dev-role (preview only)")
    p.add_argument("--dev-role", choices=("admin", "view"), default="admin",
                   help="with --auth off: the role every visitor gets (default: %(default)s)")
    p.add_argument("--requests", metavar="FILE",
                   help="where the users page keeps change requests until the owner applies them "
                        "(ADR 0019 phase 4). Without it the page offers no changes")
    p.add_argument("--simulate-actions", action="store_true",
                   help="preview only: admins can stop, kill, renice processes and restart services "
                        "on made-up data (ADR 0020, phase 0). Nothing on any machine changes")
    p.add_argument("--dev-kind", choices=("computer", "mobile"), default="computer",
                   help="with --auth off: the device kind /me reports (default: %(default)s)")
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
    app = web.Application(middlewares=[role_guard])
    app["agents"] = agents
    app["auth"], app["dev_role"], app["dev_kind"] = args.auth, args.dev_role, args.dev_kind
    app["whois_cache"] = {}                                             # ip -> (when, whois info)
    app["pages"] = {"live": page_file,                                  # index.html
                    "home": os.path.join(folder, "home.html"),
                    "users": os.path.join(folder, "users.html")}
    app["users_file"] = os.path.expanduser(args.users) if args.users else None
    app["requests_file"] = os.path.expanduser(args.requests) if args.requests else None
    app["state"] = State()
    app["idle_exit"] = args.idle_exit if args.idle_exit is not None else (60 if sock else 0)
    # Lab site: / home page, /live-view/ the live view, /users/ the accounts.
    # The pages use relative links, so each one finds its data under its own path.
    app.router.add_get("/", page_handler("home"))
    app.router.add_get(LIVE, redirect_to(LIVE + "/"))
    app.router.add_get(LIVE + "/", page_handler("live"))
    # The live view's old address (until 2026-12-14): moved for good, any method.
    app.router.add_route("*", "/liveview", moved("/liveview/", LIVE + "/"))
    app.router.add_route("*", "/liveview/{rest:.*}", moved("/liveview", LIVE))
    app.router.add_get("/users", redirect_to("/users/"))
    app.router.add_get("/users/", page_handler("users"))
    app.router.add_get("/users/users.js", script_handler("users.js"))
    app.router.add_get("/users/accounts", accounts)
    app.router.add_get("/users/events", events)          # online state + who is active now
    app.router.add_get("/users/requests", requests_list)            # change requests (ADR 0019 phase 4)
    app.router.add_post("/users/requests", requests_add)
    app.router.add_delete("/users/requests/{id}", requests_withdraw)
    app.router.add_get("/auth", auth)                    # Caddy forward_auth (ADR 0019)
    app.router.add_get("/me", me)                        # who you are, for the home page
    for prefix in (LIVE, ""):                            # "": the first addresses keep working
        app.router.add_get(f"{prefix}/app.js", script_handler("app.js"))
        app.router.add_get(f"{prefix}/events", events)
        app.router.add_get(f"{prefix}/info", info)
        app.router.add_get(f"{prefix}/graphs", graphs)
        app.router.add_get(f"{prefix}/history", history_view)
    if args.simulate_actions:                            # ADR 0020 phase 0: made-up processes
        app["simulation"] = actions.Simulation()
        app.router.add_get(f"{LIVE}/actions", actions_info)
        app.router.add_get(f"{LIVE}/processes", processes)
        app.router.add_post(f"{LIVE}/action", action)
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
    app["streams"] = set()                                              # open /events tasks
    app.on_startup.append(start_background)
    app.on_shutdown.append(close_streams)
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
