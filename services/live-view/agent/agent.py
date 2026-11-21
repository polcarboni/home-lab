#!/usr/bin/env python3
"""lab-live agent (ADR 0009): print this machine's usage, one JSON line per second."""
import json
import os
import socket
import sys
import time

import psutil


def read_numbers() -> dict:
    """One snapshot of this machine."""
    temps = [t.current for group in psutil.sensors_temperatures().values() for t in group]
    return {
        "host": socket.gethostname(),
        "cpu": psutil.cpu_percent(),             # % since the last call
        "mem": psutil.virtual_memory().percent,
        "disk": psutil.disk_usage("/").percent,
        "temp": max(temps, default=None),        # hottest sensor
    }


def main() -> None:
    psutil.cpu_percent()                         # first call always gives 0: warm up
    try:
        while True:
            time.sleep(1)
            print(json.dumps(read_numbers()), flush=True)
    except BrokenPipeError:                      # the Pi disconnected
        # Send any leftover output to /dev/null, so Python exits quietly.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    except KeyboardInterrupt:                    # Ctrl+C
        pass


if __name__ == "__main__":
    main()
