"""lab-live (ADR 0009): keep the latest values of every agent.

One asyncio task per machine: connect, read one JSON line per second,
reconnect every few seconds when the machine is off or unreachable.
Used by cli.py now and by web.py later.
"""
import asyncio
import json
import time
from dataclasses import dataclass, field

FORMAT_VERSION = 2      # message format the viewer understands (see agent.py)
RETRY_S = 5             # wait between connection attempts
STALE_S = 5             # no line for this long = treat the machine as offline


@dataclass
class Agent:
    name: str
    host: str
    port: int
    latest: dict = field(default_factory=dict)   # last message; empty = no data yet
    online: bool = False
    since: float = field(default_factory=time.time)   # when `online` last changed
    error: str = "not connected yet"

    def _set_online(self, online: bool, error: str = "") -> None:
        if online != self.online:
            self.online, self.since = online, time.time()
        self.error = error
        if not online:
            self.latest = {}

    async def run(self) -> None:
        """Forever: connect, read lines, reconnect after a failure."""
        while True:
            try:
                reader, writer = await asyncio.wait_for(
                    asyncio.open_connection(self.host, self.port), timeout=RETRY_S)
                try:
                    while True:
                        line = await asyncio.wait_for(reader.readline(), timeout=STALE_S)
                        if not line:                         # agent closed the connection
                            raise ConnectionError("connection closed")
                        msg = json.loads(line)
                        if msg.get("v") != FORMAT_VERSION:
                            raise ValueError(f"unknown message format {msg.get('v')!r}")
                        self.latest = msg
                        self._set_online(True)
                finally:
                    writer.close()
            except asyncio.TimeoutError:
                self._set_online(False, "no answer")
            except (OSError, ConnectionError, ValueError) as e:  # refused, unreachable, bad data
                self._set_online(False, str(e) or type(e).__name__)
            await asyncio.sleep(RETRY_S)


def parse_address(address: str) -> tuple:
    """'HOST:PORT' -> (host, port)."""
    host, sep, port = address.rpartition(":")
    if not sep or not host or not port.isdigit():
        raise ValueError(f"address must be HOST:PORT, got {address!r}")
    return host, int(port)


def from_config(path: str) -> list:
    """agents.json (written by Ansible): {"agents": [{"name": ..., "address": "HOST:PORT"}]}."""
    with open(path) as f:
        entries = json.load(f)["agents"]
    return [Agent(e["name"], *parse_address(e["address"])) for e in entries]


def from_args(specs: list) -> list:
    """--agent NAME=HOST:PORT, for tests."""
    agents = []
    for spec in specs:
        name, sep, address = spec.partition("=")
        if not sep or not name:
            raise ValueError(f"--agent must be NAME=HOST:PORT, got {spec!r}")
        agents.append(Agent(name, *parse_address(address)))
    return agents
