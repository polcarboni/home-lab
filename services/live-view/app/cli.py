#!/usr/bin/env python3
"""lab-live (ADR 0009): live usage of the lab servers in the terminal.

Reads the list of agents from /etc/lab-live/agents.json (written by Ansible),
or from --agent options for tests. Prints every machine once per second;
an unreachable machine shows "offline" and comes back by itself.
"""
import argparse
import asyncio
import sys
import time

from agents import Agent, from_args, from_config

DEFAULT_CONFIG = "/etc/lab-live/agents.json"


def fmt(n: dict, key: str, unit: str, width: int = 5) -> str:
    """One value, or "-" if the agent left it out."""
    v = n.get(key)
    return f"{v:{width}.1f} {unit}" if isinstance(v, (int, float)) else f"{'-':>{width}} {unit}"


def show(a: Agent) -> str:
    if not a.online:
        return f"{a.name:<24} offline {time.time() - a.since:4.0f} s  ({a.error})"
    n = a.latest
    line = (f"{a.name:<24} cpu {fmt(n, 'cpu_pct', '%')}  mem {fmt(n, 'mem_pct', '%')}  "
            f"disk {fmt(n, 'disk_pct', '%')}  temp {fmt(n, 'temp_c', '°C')}")
    if "gpu_pct" in n:
        line += (f"  gpu {fmt(n, 'gpu_pct', '%')}  gpu temp {fmt(n, 'gpu_temp_c', '°C')}"
                 f"  power {fmt(n, 'power_w', 'W')}")
    return line


async def main(agents: list) -> None:
    for a in agents:
        asyncio.create_task(a.run())
    await asyncio.sleep(1.5)                    # give the first lines time to arrive
    while True:                                 # own 1 s clock: a slow machine can't hold up the others
        print(time.strftime("%H:%M:%S"))
        for a in agents:
            print("  " + show(a))
        print(flush=True)
        await asyncio.sleep(1)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Live usage of the lab servers (ADR 0009)")
    p.add_argument("--agent", action="append", default=[], metavar="NAME=HOST:PORT",
                   help="watch this agent instead of the config file (repeat for more)")
    p.add_argument("--config", default=DEFAULT_CONFIG,
                   help="list of agents (default: %(default)s)")
    args = p.parse_args()
    try:
        agents = from_args(args.agent) if args.agent else from_config(args.config)
    except (OSError, ValueError, KeyError) as e:
        sys.exit(f"lab-live: can't read the list of agents: {e}\n"
                 f"(use --agent NAME=HOST:PORT to test without {args.config})")
    try:
        asyncio.run(main(agents))
    except KeyboardInterrupt:
        print("stopped")
