#!/usr/bin/env python3
"""Show the API's running job and waiting line, refreshed every second.

    dev/watch.py          (Ctrl+C to stop)
"""

import sys
import time
from datetime import datetime

from devclient import call


def mmss(seconds: int) -> str:
    return f"{seconds // 60}:{seconds % 60:02d}"


def show() -> None:
    lines = [f"translator-api   {datetime.now():%H:%M:%S}", ""]
    try:
        code, s = call("GET", "/v1/status")
    except ConnectionError:
        lines.append("server not reachable: is dev/serve.sh running?")
    else:
        if code != 200:
            lines.append(f"HTTP {code}: {s}  (old key? restart dev/serve.sh)")
        else:
            r = s["running"]
            if r:
                lines.append(
                    f"RUNNING  {r['client']:<12} {r['video_id']} → {r['target']}   "
                    f"for {mmss(r['seconds'])}, timeout in {mmss(r['timeout_in'])}   id {r['id'][:8]}…"
                )
            else:
                lines.append("RUNNING  nothing (idle)")
            lines.append("")
            lines.append(f"WAITING  {len(s['waiting'])} of max {s['max_waiting']}")
            for w in s["waiting"]:
                lines.append(f"  {w['position']:>2}. {w['client']:<12} id {w['id'][:8]}…")
    # Overwrite in place: cursor to the top left (\033[H), each line followed by
    # "clear to end of line" (\033[K), then clear whatever is below (\033[J).
    # No full-screen clear, so nothing scrolls.
    sys.stdout.write("\033[H" + "".join(line + "\033[K\n" for line in lines) + "\033[J")
    sys.stdout.flush()


if __name__ == "__main__":
    # Alternate screen (\033[?1049h) + hidden cursor (\033[?25l), like top:
    # on exit the normal screen and its scrollback come back unchanged.
    sys.stdout.write("\033[?1049h\033[?25l")
    try:
        while True:
            show()
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        sys.stdout.write("\033[?25h\033[?1049l")
        sys.stdout.flush()
