#!/usr/bin/env python3
"""lab-live agent (ADR 0009): print this machine's usage, one JSON line per second.

Message format v1: one flat JSON object per line, unit in the field name.
Only "v" and "host" are always there; a collector that fails leaves its
fields out, and the viewer shows "-" for them.
"""
import json
import os
import socket
import sys
import time

import psutil

FORMAT_VERSION = 1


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

    def close(self) -> None:
        self.j.close()


def start_collectors() -> list:
    collectors = []
    for cls in (Base, Jetson):
        try:
            collectors.append(cls())
        except Exception as e:                   # e.g. no jtop on the Pi: skip it
            log(f"collector {cls.__name__} not used: {type(e).__name__}: {e}")
    return collectors


_last_error: dict = {}                          # collector name -> last error text


def read_all(collectors: list) -> dict:
    """One snapshot of this machine, in message format v1."""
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
    collectors = start_collectors()
    try:
        while True:
            time.sleep(1)
            print(json.dumps(read_all(collectors)), flush=True)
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
