#!/usr/bin/env python3
"""lab-live agent (ADR 0009): print this machine's usage, one JSON line per second.

Message format v2: one flat JSON object per line, unit in the field name,
plus a "users" list (who is active, see the Users collector; new in v2).
Only "v" and "host" are always there; a collector that fails leaves its
fields out, and the viewer shows "-" for them.

"info" (optional, still v2): what the device is (model, OS, kernel, totals,
uptime; on a Jetson also JetPack, L4T, CUDA). Read once per connection and
sent in the first line only, and again if a collector starts later and adds
to it (jtop not ready at boot). Older viewers ignore it.
"""
import grp
import json
import os
import platform
import socket
import subprocess
import sys
import time

import psutil

FORMAT_VERSION = 2


def log(msg: str) -> None:
    """stderr goes to the journal (stdout is the connection to the viewer)."""
    print(f"lab-live-agent: {msg}", file=sys.stderr, flush=True)


class Base:
    """Every machine: CPU, memory, disk, hottest temperature (psutil)."""

    def __init__(self) -> None:
        psutil.cpu_percent()                     # first call always gives 0: warm up

    def read(self) -> dict:
        temps = [t.current for group in psutil.sensors_temperatures().values() for t in group]
        out = {
            "cpu_pct": psutil.cpu_percent(),     # % since the last call
            "mem_pct": psutil.virtual_memory().percent,
            "disk_pct": psutil.disk_usage("/").percent,
        }
        if temps:
            out["temp_c"] = round(max(temps), 1)
        return out

    def close(self) -> None:
        pass


class Jetson:
    """Jetson only: GPU load, GPU temperature, total power (jtop, jetson-stats 4.3).

    Needs read access to jtop's socket (group "jtop"). On other machines
    the import fails and the agent simply runs without this collector.
    """

    def __init__(self) -> None:
        from jtop import jtop                    # ImportError where jetson-stats isn't installed
        self.j = jtop()
        self.j.start()                           # background thread, keeps .stats up to date

    def read(self) -> dict:
        if not self.j.is_alive():
            raise RuntimeError("lost the connection to the jtop service")
        s = self.j.stats
        return {
            "gpu_pct": round(s["GPU"], 1),
            "gpu_temp_c": round(s["Temp gpu"], 1),
            "power_w": round(s["Power TOT"] / 1000, 2),   # jtop reports mW
        }

    def info(self) -> dict:
        """JetPack, L4T, CUDA, module name (jtop's board info; missing keys are left out)."""
        board = self.j.board or {}
        hw, libs = board.get("hardware", {}), board.get("libraries", {})
        out = {}
        for key, value in (("jetpack", hw.get("Jetpack")), ("l4t", hw.get("L4T")),
                           ("cuda", libs.get("CUDA")), ("module", hw.get("Module"))):
            if value and str(value).upper() != "MISSING":
                out[key] = str(value)
        return out

    def close(self) -> None:
        self.j.close()


class Users:
    """Who is active, and what their processes use (field "users", format v2).

    One entry per person (member of ssh-users, or logged in), one per
    systemd service (from the process's cgroup, e.g. "cloudflared"), and one
    "system" entry for everything else (kernel, systemd itself, sessions of
    non-people such as the desktop login screen).
    Sessions come from loginctl (works on every host; psutil.users() is
    empty on Debian trixie). Read every REFRESH_S seconds, not every second.
    """

    REFRESH_S = 5
    PEOPLE_GROUP = "ssh-users"

    def __init__(self) -> None:
        self.cores = psutil.cpu_count() or 1
        self.next_read = 0.0
        self.last: list = []
        self.read()                              # fails here (= collector not used) if loginctl is missing

    @staticmethod
    def loginctl(*args: str) -> str:
        """Run loginctl; on failure the error says why (its own message, for the journal)."""
        r = subprocess.run(["loginctl", "--no-pager", *args], capture_output=True, text=True, timeout=5)
        if r.returncode != 0:
            raise RuntimeError(f"loginctl {args[0]} failed ({r.returncode}): {r.stderr.strip()}")
        return r.stdout

    def sessions(self) -> list:
        """Login sessions of people: [{name, remote, host, leader}], Class=user only."""
        ids = [line.split()[0] for line in self.loginctl("list-sessions", "--no-legend").splitlines()
               if line.strip()]
        if not ids:
            return []
        out = self.loginctl("show-session", *ids,
                            "-p", "Name", "-p", "Class", "-p", "Remote", "-p", "RemoteHost", "-p", "Leader")
        result = []
        for block in out.strip().split("\n\n"):  # one block per session
            p = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
            if p.get("Class") == "user":         # not greeters, not the per-user "manager"
                result.append({"name": p["Name"], "remote": p.get("Remote") == "yes",
                               "host": p.get("RemoteHost", ""), "leader": int(p.get("Leader", "0"))})
        return result

    @staticmethod
    def service(pid: int) -> str:
        """The systemd service a process belongs to ("" = none).

        From /proc/PID/cgroup (cgroup v2, one line "0::/path"), e.g.
        /system.slice/cloudflared.service -> "cloudflared";
        a template instance lab-live-agent@3-….service -> "lab-live-agent".
        """
        try:
            with open(f"/proc/{pid}/cgroup") as f:
                path = f.readline().strip().split("::", 1)[-1]
        except OSError:                          # process gone, or not readable
            return ""
        for part in reversed(path.split("/")):
            if part.endswith(".service"):
                return part[: -len(".service")].split("@", 1)[0]
        return ""

    def read(self) -> dict:
        now = time.monotonic()
        if now < self.next_read:
            return {"users": self.last}          # between refreshes: the last list
        self.next_read = now + self.REFRESH_S

        sessions = self.sessions()
        try:
            people = set(grp.getgrnam(self.PEOPLE_GROUP).gr_mem)
        except KeyError:                         # group missing (e.g. a machine not set up by Ansible)
            people = set()
        people |= {s["name"] for s in sessions}  # logged in = a person, group or not

        lines: dict = {}                         # line name -> entry
        def line(name: str, kind: str) -> dict:
            return lines.setdefault(name, {"name": name, "type": kind, "sessions": 0, "from": [],
                                           "since": None, "procs": 0, "cpu_pct": 0.0, "mem_mb": 0.0})

        # Processes: CPU and memory per Linux user. process_iter keeps the
        # Process objects, so cpu_percent is measured since the last refresh.
        for proc in psutil.process_iter(["uids", "username", "cpu_percent", "memory_info"]):
            info = proc.info
            if info["uids"] is None or info["memory_info"] is None:
                continue                         # process gone or not readable
            name = info["username"] or str(info["uids"].real)
            if name in people:                   # a person's process, wherever it runs
                e = line(name, "processes")
            elif unit := self.service(proc.pid):
                e = line(unit, "service")
            else:
                e = line("system", "system")
            e["procs"] += 1
            e["cpu_pct"] += (info["cpu_percent"] or 0.0) / self.cores   # % of the whole machine
            e["mem_mb"] += info["memory_info"].rss / 2**20

        # Sessions: turn a person's "processes" line into "ssh" / "shell".
        for s in sessions:
            e = line(s["name"], "processes")
            e["sessions"] += 1
            if s["remote"]:
                e["type"] = "ssh"
                if s["host"] and s["host"] not in e["from"]:
                    e["from"].append(s["host"])  # the viewer turns addresses into device names
            elif e["type"] != "ssh":
                e["type"] = "shell"
            try:
                started = int(psutil.Process(s["leader"]).create_time())
                e["since"] = started if e["since"] is None else min(e["since"], started)
            except psutil.Error:
                pass

        for e in lines.values():
            e["cpu_pct"], e["mem_mb"] = round(e["cpu_pct"], 1), round(e["mem_mb"], 1)
        # People first, then services, then "system"; by name inside each
        # group, so rows don't jump around between refreshes.
        group = {"service": 1, "system": 2}
        self.last = sorted(lines.values(), key=lambda e: (group.get(e["type"], 0), e["name"]))
        return {"users": self.last}


RETRY_S = 30                                    # try a collector that failed to start again after this long


def read_text(path: str) -> str:
    """A small system file's text, "" if it isn't there or readable."""
    try:
        with open(path) as f:
            return f.read().replace("\x00", "").strip()   # device-tree strings end in NUL
    except OSError:
        return ""


def device_info(collectors: list) -> dict:
    """What this device is. Read once per connection (see the module text).

    uptime_s comes from CLOCK_BOOTTIME (seconds since boot, also counts
    suspend), not from the wall clock: a Jetson's wall clock is wrong for a
    while after boot (no battery clock). The viewer turns it into "up since"
    with its own clock.
    """
    os_release = dict(line.split("=", 1) for line in read_text("/etc/os-release").splitlines() if "=" in line)
    cpu_model = next((line.split(":", 1)[1].strip() for line in read_text("/proc/cpuinfo").splitlines()
                      if line.startswith("model name")), "")
    vendor, product = read_text("/sys/class/dmi/id/sys_vendor"), read_text("/sys/class/dmi/id/product_name")
    model = (read_text("/proc/device-tree/model")                         # Pi, Jetson
             or (product if product.startswith(vendor) else f"{vendor} {product}".strip()))   # PCs
    info = {
        "model": model,
        "os": os_release.get("PRETTY_NAME", "").strip('"'),
        "kernel": platform.release(),
        "arch": platform.machine(),
        "cpu_model": cpu_model,
        "cpu_cores": psutil.cpu_count() or 0,
        "mem_total_gb": round(psutil.virtual_memory().total / 2**30, 1),
        "disk_total_gb": round(psutil.disk_usage("/").total / 2**30, 1),
        "uptime_s": int(time.clock_gettime(time.CLOCK_BOOTTIME)),
    }
    for c in collectors:                         # collectors that know more add it (Jetson)
        if hasattr(c, "info"):
            try:
                info.update(c.info())
            except Exception as e:
                log(f"collector {type(c).__name__}: no device info: {type(e).__name__}: {e}")
    return {k: v for k, v in info.items() if v not in ("", None)}


def start_collectors(classes: list, collectors: list) -> list:
    """Start each class into collectors; return the ones to try again later.

    ImportError = the library isn't installed here (no jtop on the Pi): never
    retried. Any other error may pass (e.g. at boot the agent can start before
    the jtop service): retried every RETRY_S seconds.
    """
    retry = []
    for cls in classes:
        try:
            collectors.append(cls())
            if cls in _failed_start:
                log(f"collector {cls.__name__} started")
        except ImportError as e:
            log(f"collector {cls.__name__} not used: {type(e).__name__}: {e}")
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
            if _failed_start.get(cls) != err:   # log once, not every RETRY_S
                log(f"collector {cls.__name__} not started, retrying every {RETRY_S} s: {err}")
            _failed_start[cls] = err
            retry.append(cls)
    return retry


_failed_start: dict = {}                        # collector class -> last start error


_last_error: dict = {}                          # collector name -> last error text


def read_all(collectors: list) -> dict:
    """One snapshot of this machine, in message format v2."""
    msg = {"v": FORMAT_VERSION, "host": socket.gethostname().lower(), "time": int(time.time())}
    for c in collectors:
        name = type(c).__name__
        try:
            msg.update(c.read())
            if _last_error.pop(name, None):
                log(f"collector {name} works again")
        except Exception as e:                   # leave this collector's fields out
            err = f"{type(e).__name__}: {e}"
            if _last_error.get(name) != err:     # log once, not every second
                log(f"collector {name} failed: {err}")
                _last_error[name] = err
    return msg


def main() -> None:
    collectors: list = []
    retry = start_collectors([Base, Jetson, Users], collectors)
    next_retry = time.monotonic() + RETRY_S
    send_info = True                             # device info: in the first line only
    try:
        while True:
            time.sleep(1)
            if retry and time.monotonic() >= next_retry:
                before = len(collectors)
                retry = start_collectors(retry, collectors)
                next_retry = time.monotonic() + RETRY_S
                send_info = send_info or len(collectors) > before   # a late collector may add info
            msg = read_all(collectors)
            if send_info:
                msg["info"] = device_info(collectors)
                send_info = False
            print(json.dumps(msg), flush=True)
    except BrokenPipeError:                      # the viewer disconnected
        # Send any leftover output to /dev/null, so Python exits quietly.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    except KeyboardInterrupt:                    # Ctrl+C
        pass
    finally:
        for c in collectors:
            c.close()


if __name__ == "__main__":
    main()
