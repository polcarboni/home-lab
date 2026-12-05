#!/usr/bin/env python3
"""Read-only snapshot of the Linux accounts on this machine, as JSON (ADR 0019).

Run by ansible/users-snapshot.yml as root on every lab machine; the playbook
puts the results of all machines into /etc/lab-live/accounts.json on the Pi,
for the lab users page. Reads only: /etc/passwd, /etc/group, /etc/shadow,
/var/log/lastlog, ~/.ssh/authorized_keys (through ssh-keygen -l), home folders
(stat, du), and the user slices' limits (systemctl show). Changes nothing.

    lab-users-snapshot.py --groups ssh-users,lab-admins,... [--services lab-live,caddy]

Also runs without root (for a quick look on the laptop): then shadow, other
people's keys and homes are missing, and the output says so ("partial").
"""
import argparse
import datetime
import grp
import json
import os
import platform
import pwd
import socket
import sqlite3
import struct
import subprocess

PEOPLE_UIDS = range(1000, 60000)            # adduser range up to nobody (65534 excluded)
NOLOGIN = ("/usr/sbin/nologin", "/sbin/nologin", "/bin/false", "/usr/bin/false")
LASTLOG = "/var/log/lastlog"
# One record per UID: time, line, host. The time is 4 bytes on x86 (glibc keeps
# 32 bits there for compatibility: 292-byte records) and 8 bytes on 64-bit ARM
# (the Pi, the Jetson: 296-byte records; checked against the file size,
# (highest UID + 1) x 296).
LASTLOG_RECORD = struct.Struct("=i32s256s" if platform.machine() in ("x86_64", "i386", "i686")
                               else "=q32s256s")
LASTLOG2 = "/var/lib/lastlog/lastlog2.db"    # newer systems (util-linux lastlog2, SQLite)
NOT_HOMES = {"lost+found"}
DU_TIMEOUT_S = 60


def shadow() -> dict:
    """name -> account expiry in days since 1970 (None = never). {} without root."""
    out = {}
    try:
        with open("/etc/shadow") as f:
            for line in f:
                p = line.rstrip("\n").split(":")
                if len(p) >= 8:
                    out[p[0]] = int(p[7]) if p[7] else None
    except PermissionError:
        pass
    return out


def last_login(uid: int, name: str):
    """{"at": ISO time, "from": host}, or None (never, or no record).
    lastlog2 (SQLite) if the system has it, else the classic /var/log/lastlog."""
    if os.path.isfile(LASTLOG2):
        try:
            db = sqlite3.connect(f"file:{LASTLOG2}?mode=ro", uri=True)
            row = db.execute("SELECT Time, RemoteHost FROM Lastlog2 WHERE Name = ?", (name,)).fetchone()
            db.close()
        except sqlite3.Error:
            row = None
        if not row or not row[0]:
            return None
        at = datetime.datetime.fromtimestamp(row[0]).strftime("%Y-%m-%dT%H:%M:%S")
        return {"at": at, "from": row[1] or ""}
    try:
        with open(LASTLOG, "rb") as f:
            f.seek(uid * LASTLOG_RECORD.size)
            raw = f.read(LASTLOG_RECORD.size)
    except OSError:
        return None
    if len(raw) < LASTLOG_RECORD.size:
        return None
    t, _line, host = LASTLOG_RECORD.unpack(raw)
    # 0 = never logged in. Outside 2000 … tomorrow = a misread record: better
    # "never" than a wrong date.
    if not 946684800 <= t <= datetime.datetime.now().timestamp() + 86400:
        return None
    at = datetime.datetime.fromtimestamp(t).strftime("%Y-%m-%dT%H:%M:%S")
    return {"at": at, "from": host.split(b"\0", 1)[0].decode(errors="replace")}


def keys(home: str) -> list:
    """Fingerprints of ~/.ssh/authorized_keys, truncated (never the full fingerprint)."""
    path = os.path.join(home, ".ssh", "authorized_keys")
    if not os.path.isfile(path):
        return []
    try:
        out = subprocess.run(["ssh-keygen", "-l", "-f", path], capture_output=True, text=True,
                             timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    result = []
    for line in out.splitlines():
        # "256 SHA256:abcdef… comment words (ED25519)"
        parts = line.split()
        if len(parts) < 3 or not parts[1].startswith("SHA256:"):
            continue
        kind = parts[-1].strip("()") if parts[-1].startswith("(") else "?"
        comment = " ".join(parts[2:-1]) if kind != "?" else " ".join(parts[2:])
        result.append({"type": kind, "fp": parts[1][:13] + "…", "comment": comment})
    return result


def home_info(path: str):
    """{"mode": "0700", "size_mb": n} or None. size_mb is None if du takes too long."""
    try:
        mode = f"{os.stat(path).st_mode & 0o7777:04o}"
    except OSError:
        return None
    try:
        out = subprocess.run(["du", "-smx", path], capture_output=True, text=True,
                             timeout=DU_TIMEOUT_S).stdout
        size = int(out.split()[0]) if out else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        size = None
    return {"mode": mode, "size_mb": size}


def slice_limits(uid: int) -> dict:
    """The user slice's CPU and memory limits in force: {"cores": 0.5, "memory_mb": 2048};
    None = no limit."""
    try:
        out = subprocess.run(["systemctl", "show", f"user-{uid}.slice",
                              "-p", "CPUQuotaPerSecUSec", "-p", "MemoryMax"],
                             capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return {"cores": None, "memory_mb": None}
    props = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    cores = None
    cpu = props.get("CPUQuotaPerSecUSec", "infinity")
    if cpu != "infinity":                                    # "500ms", "2s", "1.500s"
        if cpu.endswith("ms"):
            cores = float(cpu[:-2]) / 1000
        elif cpu.endswith("s"):
            cores = float(cpu[:-1])
    mem = props.get("MemoryMax", "infinity")
    memory_mb = int(mem) // (1024 * 1024) if mem.isdigit() else None
    return {"cores": cores, "memory_mb": memory_mb}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--groups", default="", help="the lab's capability groups, comma separated")
    p.add_argument("--services", default="", help="system accounts to list as services, comma separated")
    args = p.parse_args()
    lab_groups = [g for g in args.groups.split(",") if g]
    services = [s for s in args.services.split(",") if s]

    members = {}                                             # group -> set of names
    for g in lab_groups:
        try:
            members[g] = set(grp.getgrnam(g).gr_mem)
        except KeyError:
            members[g] = set()
    expiry = shadow()
    today = (datetime.date.today() - datetime.date(1970, 1, 1)).days

    accounts, service_accounts, homes_in_use = [], [], set()
    for u in sorted(pwd.getpwall(), key=lambda u: u.pw_uid):
        homes_in_use.add(os.path.realpath(u.pw_dir))
        if u.pw_uid not in PEOPLE_UIDS:
            if u.pw_name in services:
                service_accounts.append({"name": u.pw_name, "note": "system account"})
            continue
        if u.pw_shell in NOLOGIN:
            service_accounts.append({"name": u.pw_name, "uid": str(u.pw_uid), "note": "no login"})
            continue
        exp = expiry.get(u.pw_name)
        # Locked the lab's way (user-management runbook): usermod -L -e 1 (expired 1970-01-02)
        locked = exp is not None and exp <= 1
        expires_on = None
        if exp is not None and not locked:
            expires_on = (datetime.date(1970, 1, 1) + datetime.timedelta(days=exp)).isoformat()
        try:
            primary = grp.getgrgid(u.pw_gid).gr_name
        except KeyError:
            primary = ""
        accounts.append({
            "name": u.pw_name,
            "uid": u.pw_uid,
            "shell": u.pw_shell,
            "locked": locked,
            "expired": exp is not None and not locked and exp < today,
            "expires_on": expires_on,
            "groups": [g for g in lab_groups if u.pw_name in members[g] or g == primary],
            "keys": keys(u.pw_dir),
            "last_login": last_login(u.pw_uid, u.pw_name),
            "home": home_info(u.pw_dir),
            "limits": slice_limits(u.pw_uid),
        })

    leftover = []
    if os.path.isdir("/home"):
        for entry in sorted(os.scandir("/home"), key=lambda e: e.name):
            if (entry.is_dir(follow_symlinks=False) and entry.name not in NOT_HOMES
                    and os.path.realpath(entry.path) not in homes_in_use):
                info = home_info(entry.path) or {}
                leftover.append({"name": entry.name, "uid": entry.stat(follow_symlinks=False).st_uid,
                                 "size_mb": info.get("size_mb")})

    print(json.dumps({
        "hostname": socket.gethostname(),
        "partial": os.geteuid() != 0,                        # without root: no shadow, keys, homes
        "accounts": accounts,
        "leftover_homes": leftover,
        "service_accounts": service_accounts,
    }))


if __name__ == "__main__":
    main()
