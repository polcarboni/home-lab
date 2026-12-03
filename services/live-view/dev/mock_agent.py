#!/usr/bin/env python3
"""Simulated lab-live agent, for previewing the page without the real servers.

Prints the same messages as agent/agent.py (format v2, one JSON line per
second, "users" refreshed every 5 s), with made-up values that move by
themselves: CPU in waves, memory drifting, on a Jetson GPU bursts with power
and GPU temperature following. Placeholder names and addresses only.

Outages, on a fixed clock schedule (so a reconnect during one stays down):
  raspberrypi            25 s every 150 s, goes silent  -> page: offline, "no answer"
  nvidia-jetson-orin-nx  40 s every 210 s, closes       -> page: offline, "connection closed"
The cycles differ, so sometimes one server is down, sometimes both.

Device info ("info", first line of each connection, as agent.py): fixed
example values. The Jetson's outage acts as a reboot (uptime starts again
after it), the Pi's as a lost network (uptime keeps counting).

    python3 mock_agent.py raspberrypi                  # Pi: no GPU values
    python3 mock_agent.py nvidia-jetson-orin-nx        # Jetson: + GPU, GPU TEMP, POWER
    python3 mock_agent.py raspberrypi --no-outages     # never down

Normally started by preview.sh (one per server, through systemd-socket-activate,
like the real agent).
"""
import json
import math
import os
import random
import sys
import time

FORMAT_VERSION = 2
USERS_REFRESH_S = 5

PROFILES = {
    "raspberrypi": {"cores": 4, "mem_gb": 8, "disk_pct": 31.0, "temp_c": 48.0, "gpu": False,
                    "outage": {"every_s": 150, "for_s": 25, "how": "silent"},
                    "info": {"model": "Raspberry Pi 5 Model B Rev 1.0", "os": "Debian GNU/Linux 13 (trixie)",
                             "kernel": "6.12.47+rpt-rpi-2712", "arch": "aarch64", "cpu_cores": 4,
                             "mem_total_gb": 7.9, "disk_total_gb": 57.6},
                    "services": ["caddy", "nginx", "cloudflared", "prometheus", "grafana-server",
                                 "lab-live-web", "lab-live-agent"]},
    "nvidia-jetson-orin-nx": {"cores": 8, "mem_gb": 16, "disk_pct": 49.0, "temp_c": 44.0, "gpu": True,
                              "outage": {"every_s": 210, "for_s": 40, "how": "close"},
                              "info": {"model": "NVIDIA Jetson Orin NX Engineering Reference Developer Kit",
                                       "os": "Ubuntu 22.04.5 LTS", "kernel": "5.15.148-tegra", "arch": "aarch64",
                                       "cpu_model": "ARMv8 Processor rev 1 (v8l)", "cpu_cores": 8,
                                       "mem_total_gb": 15.3, "disk_total_gb": 232.0, "jetpack": "6.2",
                                       "l4t": "36.4.3", "cuda": "12.6.68",
                                       "module": "NVIDIA Jetson Orin NX (16GB ram)"},
                              "services": ["jtop", "docker", "containerd", "translator-api",
                                           "lab-live-agent"]},
}


def down_for(outage: dict) -> float:
    """Seconds left in the current outage (0 = up). Follows the clock, not the
    process, so a new agent started during an outage is down too."""
    pos = time.time() % outage["every_s"]
    start = outage["every_s"] - outage["for_s"]      # the outage is the end of each cycle
    return outage["every_s"] - pos if pos >= start else 0.0


def wave(t: float, period: float, low: float, high: float) -> float:
    """A smooth value between low and high, repeating every period seconds."""
    return low + (high - low) * (0.5 + 0.5 * math.sin(2 * math.pi * t / period))


class Mock:
    def __init__(self, host: str) -> None:
        self.host, self.p = host, PROFILES[host]
        self.start = time.time()
        self.mem_pct = 30.0
        self.gpu_temp = 40.0
        self.users: list = []
        self.next_users = 0.0

    def values(self) -> dict:
        t = time.time() - self.start
        cpu = wave(t, 40, 3, 70) + random.uniform(-3, 3)
        self.mem_pct = min(85, max(20, self.mem_pct + random.uniform(-0.4, 0.45)))
        out = {"cpu_pct": round(max(0, cpu), 1), "mem_pct": round(self.mem_pct, 1),
               "disk_pct": self.p["disk_pct"],
               "temp_c": round(self.p["temp_c"] + cpu / 5 + random.uniform(-0.3, 0.3), 1)}
        if self.p["gpu"]:
            gpu = 97.0 + random.uniform(-2, 2) if (t % 60) < 20 else random.uniform(0, 3)   # 20 s burst a minute
            self.gpu_temp += (38 + gpu / 4 - self.gpu_temp) * 0.05                            # heats and cools slowly
            out.update(gpu_pct=round(gpu, 1), gpu_temp_c=round(self.gpu_temp, 1),
                       power_w=round(6 + gpu * 0.12 + cpu * 0.03, 2))
        return out

    def users_list(self, cpu: float) -> list:
        now = time.time()
        if now < self.next_users:
            return self.users
        self.next_users = now + USERS_REFRESH_S
        mem_total = self.p["mem_gb"] * 1024

        def line(name, kind, cpu_pct, mem_mb, procs, sessions=0, frm=(), since=None):
            return {"name": name, "type": kind, "sessions": sessions, "from": list(frm), "since": since,
                    "procs": procs, "cpu_pct": round(cpu_pct, 1), "mem_mb": round(mem_mb, 1)}

        people = [line("polcarboni", "ssh", cpu * 0.6, mem_total * 0.05 + random.uniform(-20, 20), 14,
                       sessions=2, frm=["100.64.0.3"], since=int(self.start) - 3600),
                  line("guest1", "shell", random.uniform(0, 2), 120 + random.uniform(-5, 5), 4,
                       sessions=1, since=int(self.start) - 600)]
        services = [line(s, "service", random.uniform(0, 4) if i % 2 == 0 else random.uniform(0, 0.5),
                         random.uniform(20, 300), random.randint(1, 12))
                    for i, s in enumerate(self.p["services"])]
        system = line("system", "system", random.uniform(0.5, 3), mem_total * 0.08, 180)
        self.users = sorted(people, key=lambda e: e["name"]) + sorted(services, key=lambda e: e["name"]) + [system]
        return self.users

    def uptime_s(self) -> int:
        """Pi: up for 3 days and counting. Jetson: since the end of its last outage (= reboot)."""
        if self.p["outage"]["how"] == "close":
            return int(time.time() % self.p["outage"]["every_s"]) + 30   # +30: the boot itself
        return 3 * 86400 + int(time.time() - self.start)

    def message(self, with_info: bool = False) -> dict:
        msg = {"v": FORMAT_VERSION, "host": self.host, "time": int(time.time())}
        msg.update(self.values())
        msg["users"] = self.users_list(msg["cpu_pct"])
        if with_info:
            msg["info"] = dict(self.p["info"], uptime_s=self.uptime_s())
        return msg


def main() -> None:
    args = sys.argv[1:]
    outages = "--no-outages" not in args
    names = [a for a in args if a != "--no-outages"]
    if len(names) != 1 or names[0] not in PROFILES:
        sys.exit(f"usage: mock_agent.py {{{'|'.join(PROFILES)}}} [--no-outages]")
    mock = Mock(names[0])
    outage = mock.p["outage"]
    first = True
    try:
        while True:
            time.sleep(1)
            left = down_for(outage) if outages else 0
            if left and outage["how"] == "silent":
                time.sleep(left)                   # say nothing: the viewer gives up after 5 s
                return                             # then let it reconnect to a fresh agent
            if left:                               # "close": end the connection now; new
                return                             # connections close at once until it's over
            print(json.dumps(mock.message(with_info=first)), flush=True)
            first = False
    except BrokenPipeError:                        # the page's backend disconnected
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())   # exit quietly, as agent.py
    except KeyboardInterrupt:                      # Ctrl+C
        pass


if __name__ == "__main__":
    main()
