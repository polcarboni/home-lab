"""Process and service actions from the live view, admins only (ADR 0020).

Phase 0: SIMULATION. The processes are made up here, per person the agents
report, and the actions change only this made-up list (nothing on any machine).
web.py offers the routes only with --simulate-actions (dev/preview.sh).

    GET  /live-view/processes?server=NAME&user=NAME   a person's processes
    GET  /live-view/actions                           what the page may offer (restartable services)
    POST /live-view/action  {"server", "action", ...} stop | kill | renice | restart

Every action is checked (role, origin, allow-list, same process) and logged,
allowed or refused, as the real version will be.
"""
import random
import time
from urllib.parse import urlparse

# Services an admin may restart (ADR 0020: a fixed list; config file later).
RESTARTABLE = ("translate-web", "translator-api", "grafana-server", "prometheus")
# Never touched, even if a list above changes by mistake.
PROTECTED_USERS = ("root", "system", "lab-live")
PROTECTED_SERVICES = ("ssh", "sshd", "tailscaled", "caddy", "lab-live-web", "lab-live-agent")
PEOPLE_TYPES = ("ssh", "shell", "processes")          # agent "users" lines that are people
NICE_MAX = 19

# Made-up commands per person (the first ones: what every login has).
FAKE_COMMANDS = ["sshd: {user}@pts/0", "-bash", "python3 train.py --epochs 50", "vim notes.md",
                 "top", "stress-ng --cpu 2 --timeout 10m", "jupyter-lab --no-browser"]


class ActionError(Exception):
    """Refused: the message goes back to the page and into the log."""


class Simulation:
    """Made-up processes per (server, person), changed by the actions."""

    def __init__(self) -> None:
        self.procs: dict = {}                       # (server, user) -> [process dicts]
        self.restarted: dict = {}                   # (server, service) -> time of the last restart

    def processes(self, server: str, user: str) -> list:
        key = (server, user)
        if key not in self.procs:
            rnd = random.Random(f"{server}/{user}")   # same list for the same person, until changed
            now = int(time.time())
            count = rnd.randint(3, len(FAKE_COMMANDS))
            self.procs[key] = [{"pid": rnd.randint(2000, 60000), "user": user,
                                "start": now - rnd.randint(60, 7200),
                                "cmd": FAKE_COMMANDS[i].format(user=user),
                                "cpu_pct": round(rnd.uniform(0, 30 if i >= 2 else 0.5), 1),
                                "mem_mb": round(rnd.uniform(3, 900 if i >= 2 else 15), 1),
                                "nice": 0}
                               for i in range(count)]
        return self.procs[key]

    def find(self, server: str, user: str, pid: int, start: int) -> dict:
        for p in self.processes(server, user):
            if p["pid"] == pid:
                if p["start"] != start:
                    raise ActionError(f"PID {pid} is now another process (start time differs): reload the list")
                return p
        raise ActionError(f"no process {pid} of {user} (it may have ended): reload the list")

    def apply(self, server: str, req: dict) -> str:
        action = req["action"]
        if action == "restart":
            self.restarted[(server, req["service"])] = time.time()
            return f"restarted {req['service']} (simulated)"
        user, pid, start = req["user"], req["pid"], req["start"]
        p = self.find(server, user, pid, start)
        if action in ("stop", "kill"):
            self.procs[(server, user)].remove(p)
            sig = "SIGTERM" if action == "stop" else "SIGKILL"
            return f"{sig} sent to {pid} ({p['cmd']}): ended (simulated)"
        if req["nice"] < p["nice"]:
            raise ActionError(f"{pid} already has nice {p['nice']}: only a higher number (lower priority)")
        p["nice"] = req["nice"]
        return f"priority of {pid} ({p['cmd']}) is now nice {req['nice']} (simulated)"


def people(agent) -> set:
    """The people an agent reports now (its "users" lines that are people)."""
    users = agent.latest.get("users") if agent.online else None
    return {u["name"] for u in users or [] if u.get("type") in PEOPLE_TYPES}


def same_origin(request) -> bool:
    """A POST must come from the lab site's own page: its Origin host = the Host it was sent to.
    Stops another web page from sending an action through an admin's browser."""
    origin = request.headers.get("Origin")
    return bool(origin) and urlparse(origin).netloc == request.host


def check(req: dict, agent) -> dict:
    """The request, cleaned, or ActionError. Only known actions and targets on the allow-list."""
    action = req.get("action")
    if action == "restart":
        service = str(req.get("service", ""))
        if service in PROTECTED_SERVICES or service not in RESTARTABLE:
            raise ActionError(f"service {service!r} is not on the restart list")
        return {"action": action, "service": service}
    if action not in ("stop", "kill", "renice"):
        raise ActionError(f"unknown action {action!r}")
    user = str(req.get("user", ""))
    if user in PROTECTED_USERS or user not in people(agent):
        raise ActionError(f"{user!r} is not a person active on {agent.name}")
    try:
        out = {"action": action, "user": user, "pid": int(req["pid"]), "start": int(req["start"])}
    except (KeyError, TypeError, ValueError):
        raise ActionError("pid and start (numbers) are needed")
    if action == "renice":
        try:
            nice = int(req["nice"])
        except (KeyError, TypeError, ValueError):
            raise ActionError("nice (a number) is needed")
        if not 1 <= nice <= NICE_MAX:
            raise ActionError(f"nice must be 1 … {NICE_MAX} (only lower the priority)")
        out["nice"] = nice
    return out
