#!/usr/bin/env python3
"""lab-live (ADR 0009): live usage of the Pi and the Jetson in the terminal."""
import argparse
import json
import socket
import time

from agent import read_all, start_collectors     # the Pi reads its own numbers the same way


def fmt(n: dict, key: str, unit: str, width: int = 5) -> str:
    """One value, or "-" if the agent left it out (message format v1)."""
    v = n.get(key)
    return f"{v:{width}.1f} {unit}" if isinstance(v, (int, float)) else f"{'-':>{width}} {unit}"


def show(n: dict) -> str:
    line = (f"{n.get('host', '?'):<24} cpu {fmt(n, 'cpu_pct', '%')}  mem {fmt(n, 'mem_pct', '%')}  "
            f"disk {fmt(n, 'disk_pct', '%')}  temp {fmt(n, 'temp_c', '°C')}")
    if "gpu_pct" in n:
        line += (f"  gpu {fmt(n, 'gpu_pct', '%')}  gpu temp {fmt(n, 'gpu_temp_c', '°C')}"
                 f"  power {fmt(n, 'power_w', 'W')}")
    return line


def main() -> None:
    p = argparse.ArgumentParser(description="Live usage of the lab (ADR 0009)")
    p.add_argument("--jetson", default="nvidia-jetson-orin-nx:8000", metavar="HOST:PORT",
                   help="address of the Jetson agent (default: %(default)s)")
    args = p.parse_args()
    host, _, port = args.jetson.rpartition(":")

    own = start_collectors()                     # warms up psutil, as in the agent
    with socket.create_connection((host, int(port)), timeout=5) as sock:
        try:
            for line in sock.makefile():         # waits for each line from the Jetson (1 per second)
                print(time.strftime("%H:%M:%S"))
                print("  " + show(read_all(own)))
                print("  " + show(json.loads(line)), flush=True)
        except KeyboardInterrupt:
            print("\nstopped")


if __name__ == "__main__":
    main()
