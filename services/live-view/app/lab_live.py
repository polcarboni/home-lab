#!/usr/bin/env python3
"""lab-live (ADR 0009): live usage of the Pi and the Jetson in the terminal."""
import argparse
import json
import socket
import time

import psutil

from agent import read_numbers                   # the Pi reads its own numbers the same way


def show(n: dict) -> str:
    return (f"{n['host']:<24} cpu {n['cpu']:5.1f} %  mem {n['mem']:5.1f} %  "
            f"disk {n['disk']:5.1f} %  temp {n['temp']} °C")


def main() -> None:
    p = argparse.ArgumentParser(description="Live usage of the lab (ADR 0009)")
    p.add_argument("--jetson", default="nvidia-jetson-orin-nx:8000", metavar="HOST:PORT",
                   help="address of the Jetson agent (default: %(default)s)")
    args = p.parse_args()
    host, _, port = args.jetson.rpartition(":")

    psutil.cpu_percent()                         # warm up, as in the agent
    with socket.create_connection((host, int(port)), timeout=5) as sock:
        try:
            for line in sock.makefile():         # waits for each line from the Jetson (1 per second)
                print(time.strftime("%H:%M:%S"))
                print("  " + show(read_numbers()))
                print("  " + show(json.loads(line)), flush=True)
        except KeyboardInterrupt:
            print("\nstopped")


if __name__ == "__main__":
    main()
