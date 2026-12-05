"""Change requests from the users page, admins only (ADR 0019, phase 4).

The page never changes an account. An admin's request is checked here and kept
as PENDING in one JSON file (web.py --requests FILE). The owner later fetches
the requests on the laptop, writes them into users.yml and runs Ansible: the
second check for every change.

    GET    /users/requests        the pending list + the bounds the page may offer
    POST   /users/requests        one request (below)
    DELETE /users/requests/{id}   withdraw one

One request = one person, all of its changes together:
    {"kind": "change", "name": "anna", "role": "guest", "expires_on": "2027-01-31",
     "limits": {"raspberrypi": {"cores": 1, "memory_mb": 2048}, "nvidia-jetson-orin-nx": null}}
    {"kind": "add", "name": "bob", "role": "guest", "expires_on": "2027-01-31",
     "key": "ssh-ed25519 AAAA… bob@laptop", "limits": {...}}
Fields left out stay as they are; limits null = the role's default. A newer
request for the same person replaces the older one.
"""
import base64
import datetime
import hashlib
import json
import os
import re
import secrets
import time

MAX_PENDING = 100                    # in the file
MAX_DAYS_AHEAD = 366                 # guest end date
MEMORY_MIN_MB = 512
MEMORY_MIN_GPU_MB = 2048             # PyTorch + CUDA needs ~0.5 GB before any model (ADR 0019)
MEMORY_RESERVE_MB = 1024             # left to the system
NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,31}$")                  # a Linux user name
RESERVED = {"root", "admin", "lab-live", "caddy", "nobody", "daemon", "ubuntu", "pi", "system"}
KEY_TYPES = ("ssh-ed25519", "sk-ssh-ed25519@openssh.com", "ecdsa-sha2-nistp256", "ssh-rsa")
KEY_MAX = 4096


class RequestError(Exception):
    """Refused: the message goes back to the page and into the log."""


def load(path: str) -> list:
    try:
        with open(path) as f:
            data = json.load(f)
    except FileNotFoundError:
        return []
    return data.get("pending", []) if isinstance(data, dict) else []


def save(path: str, pending: list) -> None:
    """Write the whole file at once (a crash never leaves half a file)."""
    tmp = f"{path}.tmp"
    with open(tmp, "w") as f:
        json.dump({"pending": pending}, f, indent=2)
        f.write("\n")
    os.chmod(tmp, 0o640)
    os.replace(tmp, path)


def bounds(agents) -> dict:
    """Per machine: what the limits may be, from the agent's device info (cores, RAM)."""
    out = {}
    for a in agents:
        cores, mem_gb = a.info.get("cpu_cores"), a.info.get("mem_total_gb")
        if cores and mem_gb:
            out[a.name] = {"cores_max": cores, "memory_mb_max": int(mem_gb * 1024) - MEMORY_RESERVE_MB}
    return out


def _date(value) -> str:
    try:
        day = datetime.date.fromisoformat(str(value))
    except ValueError:
        raise RequestError(f"end date {value!r} is not a date (YYYY-MM-DD)")
    today = datetime.date.today()
    if not today <= day <= today + datetime.timedelta(days=MAX_DAYS_AHEAD):
        raise RequestError(f"end date must be from today to {MAX_DAYS_AHEAD} days ahead")
    return day.isoformat()


def _one_limit(value, machine: str, limits_bounds: dict, gpu: bool):
    if value is None:
        return None                                   # back to the role's default
    if not isinstance(value, dict):
        raise RequestError("limits: {cores, memory_mb} or null")
    b = limits_bounds.get(machine)
    if b is None:
        raise RequestError(f"limits: {machine} not known yet (its agent has not sent its device info)")
    out = {}
    try:
        if value.get("cores") is not None:
            cores = round(float(value["cores"]), 1)
            if not 0.5 <= cores <= b["cores_max"]:
                raise RequestError(f"{machine}: cores from 0.5 to {b['cores_max']}")
            out["cores"] = cores
        if value.get("memory_mb") is not None:
            mem = int(value["memory_mb"])
            low = MEMORY_MIN_GPU_MB if gpu else MEMORY_MIN_MB
            if not low <= mem <= b["memory_mb_max"]:
                raise RequestError(f"{machine}: memory from {low / 1024:g} to {b['memory_mb_max'] / 1024:.1f} GB"
                                   + (" (GPU access needs 2 GB)" if gpu else ""))
            out["memory_mb"] = mem
    except (TypeError, ValueError):
        raise RequestError(f"{machine}: limits must be numbers")
    return out or None                                # nothing given = default


def key_fingerprint(key: str) -> str:
    """'ED25519 SHA256:abcdef…' of an OpenSSH public key line, or RequestError."""
    parts = key.strip().split()
    if len(key) > KEY_MAX or len(parts) < 2 or parts[0] not in KEY_TYPES:
        raise RequestError(f"SSH key: one line, starting with {', '.join(KEY_TYPES[:1] + KEY_TYPES[2:])}")
    try:
        blob = base64.b64decode(parts[1], validate=True)
    except ValueError:
        raise RequestError("SSH key: the middle part is not valid base64")
    if not blob[4:4 + len(parts[0])] == parts[0].encode():
        raise RequestError("SSH key: type and content do not match")
    fp = base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")
    kind = parts[0].replace("ssh-", "").split("@")[0].upper()
    return f"{kind} SHA256:{fp[:8]}…"


def page_limits(ansible: dict) -> dict:
    """users.yml limits ({host: {cpu_quota: "150%", memory_max: "4G"}}) as the page uses them
    ({host: {cores: 1.5, memory_mb: 4096}}). Unknown or broken values are left out."""
    out = {}
    for host, v in (ansible or {}).items():
        if not isinstance(v, dict):
            continue
        entry = {}
        try:
            if v.get("cpu_quota") is not None:
                entry["cores"] = round(float(str(v["cpu_quota"]).rstrip("%")) / 100, 2)
            mem = v.get("memory_max")
            if mem is not None:
                text = str(mem).strip().upper()
                unit = {"K": 1 / 1024, "M": 1, "G": 1024, "T": 1024 * 1024}.get(text[-1:])
                entry["memory_mb"] = int(float(text[:-1]) * unit) if unit else int(int(text) / 2**20)
        except ValueError:
            continue
        if entry:
            out[host] = entry
    return out


def for_page(accounts: dict) -> dict:
    """The accounts data with every wanted person's limits in the page's form."""
    desired = [dict(w, limits=page_limits(w["limits"])) if w.get("limits") else w
               for w in accounts.get("desired", [])]
    return {**accounts, "desired": desired}


def role_move_ok(old: str, new: str) -> bool:
    """Role changes that keep the UID and need no end date removed. Members (5001–5099)
    and guests (5101–5199) have their own UID ranges (lab_uid_ranges): moving between
    them would change the UID and the file ownership. Admin has no range, so member →
    admin keeps the UID; guest → admin is refused too, because the playbook never
    removes an end date (that would also undo manual locks, usermod -L -e 1)."""
    return new == old or (old == "member" and new == "admin")


def check(req, accounts: dict, limits_bounds: dict) -> dict:
    """The request, checked and described as a list of changes (old -> new), or RequestError."""
    if not isinstance(req, dict) or req.get("kind") not in ("change", "add"):
        raise RequestError("kind must be 'change' or 'add'")
    roles = accounts.get("roles", {})
    people = {w["name"]: w for w in accounts.get("desired", [])}
    name = str(req.get("name", "")).strip()
    adding = req["kind"] == "add"
    if adding:
        if not NAME_RE.match(name) or name in RESERVED:
            raise RequestError("name: 2–32 characters, lower-case letters, digits and -, starting with a letter")
        if name in people:
            raise RequestError(f"{name} is already in users.yml" +
                               (" (removed: ask the owner)" if people[name].get("state") == "absent" else ""))
        current = {}
    else:
        if name not in people or people[name].get("state") == "absent":
            raise RequestError(f"{name!r} is not a person in users.yml")
        current = people[name]

    changes = []
    role = req.get("role", current.get("role"))
    if role not in roles:
        raise RequestError(f"unknown role {role!r}")
    if role != current.get("role"):
        if not adding and not role_move_ok(current.get("role"), role):
            raise RequestError(f"{name}: {current.get('role')} → {role} needs a new UID (each role has its own "
                               "UID range): remove the person and add them again")
        changes.append({"field": "role", "old": current.get("role"), "new": role})

    old_date = current.get("expires_on")
    if role == "guest":
        date = req.get("expires_on") or old_date
        if not date:
            raise RequestError("a guest needs an end date")
        date = _date(date) if date != old_date else date
        if date != old_date:
            changes.append({"field": "expires_on", "old": old_date, "new": date})
    elif old_date:                                     # no longer a guest: no end date
        changes.append({"field": "expires_on", "old": old_date, "new": None})

    gpu = "gpu" in roles.get(role, [])
    limits = req.get("limits") or {}
    if not isinstance(limits, dict):
        raise RequestError("limits: one entry per machine")
    for machine, value in limits.items():
        if machine not in accounts.get("hosts", {}):
            raise RequestError(f"unknown machine {machine!r}")
        new = _one_limit(value, machine, limits_bounds, gpu)
        old = (current.get("limits") or {}).get(machine)
        if new != old:
            changes.append({"field": "limits", "machine": machine, "old": old, "new": new})

    out = {"kind": req["kind"], "name": name, "role": role, "changes": changes}
    if adding:
        key = str(req.get("key", "")).strip()
        out["key"], out["key_fp"] = key, key_fingerprint(key)
    elif not changes:
        raise RequestError("nothing to change")
    return out


def add(path: str, request: dict, by: str) -> dict:
    """Store it; it replaces an older pending request for the same person."""
    pending = [p for p in load(path) if p["name"] != request["name"]]
    if len(pending) >= MAX_PENDING:
        raise RequestError(f"too many pending requests ({MAX_PENDING} at most): ask the owner to apply them")
    entry = {"id": secrets.token_hex(4), "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "by": by, **request}
    save(path, pending + [entry])
    return entry


def withdraw(path: str, request_id: str) -> dict:
    pending = load(path)
    gone = next((p for p in pending if p["id"] == request_id), None)
    if gone is None:
        raise RequestError("no such pending request (already applied or withdrawn?)")
    save(path, [p for p in pending if p["id"] != request_id])
    return gone
