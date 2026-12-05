#!/usr/bin/env python3
"""lab-requests.py — the change requests waiting on the lab users page (ADR 0019, phase 4).

Admins send requests from https://lab.polcarboni.dev/users/ ("People" card);
web.py keeps them on the Pi in /var/lib/lab-live-web/requests.json until the
owner applies them to users.yml and runs Ansible.

Piece 1 (this version): READ-ONLY. Fetches the file from the Pi over SSH
(sudo, password asked here and sent to sudo only, never stored) and shows
each request. Writes nothing, on the Pi or here.

Usage (from the laptop, Tailscale on):
    scripts/lab-requests.py                 # show the pending requests
    scripts/lab-requests.py --json          # the raw file, as JSON
    scripts/lab-requests.py --host NAME     # another host than raspberrypi
"""
import argparse
import getpass
import json
import subprocess
import sys

REQUESTS_FILE = "/var/lib/lab-live-web/requests.json"
SSH_TIMEOUT_S = 20


def fetch(host: str) -> list:
    """The pending list from the Pi. sudo -S reads the password from stdin (no terminal
    needed); -p '' keeps its prompt out of the output. Missing file = nothing pending."""
    password = getpass.getpass(f"sudo password on {host}: ")
    cmd = ["ssh", "-o", "BatchMode=yes", host,
           f"sudo -S -p '' sh -c 'test -f {REQUESTS_FILE} && cat {REQUESTS_FILE} || echo NONE'"]
    try:
        r = subprocess.run(cmd, input=password + "\n", capture_output=True, text=True, timeout=SSH_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        sys.exit(f"no answer from {host} in {SSH_TIMEOUT_S} s (Tailscale on?)")
    if r.returncode != 0:
        err = r.stderr.strip().splitlines()
        sys.exit(f"could not read the requests on {host}: {err[-1] if err else f'exit {r.returncode}'}")
    if r.stdout.strip() == "NONE":
        return []
    try:
        data = json.loads(r.stdout)
    except ValueError as e:
        sys.exit(f"{REQUESTS_FILE} on {host} is not valid JSON: {e}")
    pending = data.get("pending") if isinstance(data, dict) else None
    if not isinstance(pending, list):
        sys.exit(f"{REQUESTS_FILE} on {host}: no 'pending' list")
    return pending


def limit_text(v) -> str:
    if not v:
        return "role default"
    parts = []
    if v.get("cores") is not None:
        parts.append(f"{v['cores']:g} cores")
    if v.get("memory_mb") is not None:
        parts.append(f"{v['memory_mb'] / 1024:g} GB")
    return " · ".join(parts) or "role default"


def change_text(c: dict) -> str:
    field = c.get("field")
    if field == "limits":
        return f"limits on {c.get('machine')}: {limit_text(c.get('old'))} → {limit_text(c.get('new'))}"
    name = "end date" if field == "expires_on" else field
    old = "none" if c.get("old") is None else c.get("old")
    new = "none" if c.get("new") is None else c.get("new")
    return f"{name}: {old} → {new}"


def show(pending: list) -> None:
    if not pending:
        print("No pending requests.")
        return
    print(f"{len(pending)} pending request{'s' if len(pending) != 1 else ''}:\n")
    for i, p in enumerate(pending, 1):
        at = str(p.get("at", "?")).replace("T", " ")
        if p.get("kind") == "add":
            head = f"NEW PERSON {p.get('name')} ({p.get('role')})"
        else:
            head = f"{p.get('name')} ({p.get('role')})"
        print(f"{i}. {head}   [id {p.get('id')}, asked by {p.get('by')}, {at}]")
        if p.get("kind") == "add":
            print(f"     key: {p.get('key_fp', '?')}")
        for c in p.get("changes", []):
            if p.get("kind") == "add" and c.get("field") == "role":
                continue                                  # already in the title
            print(f"     {change_text(c)}")
        print()
    print("Read-only: nothing was changed. Applying requests to users.yml comes in the next version.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--host", default="raspberrypi", help="where web.py runs (default: %(default)s)")
    ap.add_argument("--json", action="store_true", help="print the raw list as JSON")
    args = ap.parse_args()
    pending = fetch(args.host)
    if args.json:
        print(json.dumps(pending, indent=2))
    else:
        show(pending)


if __name__ == "__main__":
    main()
