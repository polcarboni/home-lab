#!/usr/bin/env python3
"""lab-requests.py — apply the change requests from the lab users page (ADR 0019, phase 4).

Admins send requests from https://lab.polcarboni.dev/users/ ("People" card);
web.py keeps them on the Pi in /var/lib/lab-live-web/requests.json. This
script, run by the owner on the laptop, is the second check:

  1. fetches the pending requests from the Pi (ssh + sudo; the password is
     asked here and passed to sudo only, never stored);
  2. shows each one and asks: y = apply, n = refuse, s = skip (stays pending);
  3. checks it again (roles, UID ranges, dates, SSH key) and writes the
     approved ones into ansible/group_vars/all/users.yml (and keys/NAME.pub
     for a new person). Line edits keep the file's layout; the result is
     compared with the same changes made on the parsed data before saving.
     The old file is kept as users.yml.bak;
  4. removes the applied and refused requests from the Pi's list;
  5. shows the diff and the next step (Ansible dry run). Nothing on the
     machines changes until you run the playbook.

Usage (from ~/home-lab, Tailscale on):
    scripts/lab-requests.py                 # review and apply
    scripts/lab-requests.py --list          # only show them (read-only)
    scripts/lab-requests.py --json          # the raw list, as JSON (read-only)
    scripts/lab-requests.py --host NAME     # another host than raspberrypi
"""
import argparse
import copy
import datetime
import getpass
import json
import os
import re
import shlex
import shutil
import subprocess
import sys

try:
    import yaml
except ImportError:
    sys.exit("PyYAML is needed (sudo apt install python3-yaml)")

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USERS_FILE = os.path.join(REPO, "ansible", "group_vars", "all", "users.yml")
MAIN_VARS = os.path.join(REPO, "ansible", "group_vars", "all", "main.yml")
KEYS_DIR = os.path.join(REPO, "ansible", "keys")
REQUESTS_FILE = "/var/lib/lab-live-web/requests.json"
SSH_TIMEOUT_S = 20
NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,31}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class Refused(Exception):
    """The request can't be applied; the reason is shown, the request stays pending."""


# ---- The Pi -------------------------------------------------------------------

def ssh_sudo(host: str, password: str, command: str) -> subprocess.CompletedProcess:
    """Run `command` as root on host. sudo -S reads the password from stdin; -p '' keeps
    its prompt out of the output."""
    cmd = ["ssh", "-o", "BatchMode=yes", host, f"sudo -S -p '' {command}"]
    try:
        return subprocess.run(cmd, input=password + "\n", capture_output=True, text=True, timeout=SSH_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        sys.exit(f"no answer from {host} in {SSH_TIMEOUT_S} s (Tailscale on?)")


def fetch(host: str, password: str) -> list:
    """The pending list from the Pi. Missing file = nothing pending."""
    r = ssh_sudo(host, password, f"sh -c 'test -f {REQUESTS_FILE} && cat {REQUESTS_FILE} || echo NONE'")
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


# Runs on the Pi as root: drop the given ids, keep the file's owner (web.py's user) and mode.
REMOVE_PY = """
import json, os, sys
p = sys.argv[1]; ids = set(sys.argv[2:])
st = os.stat(p)
with open(p) as f:
    d = json.load(f)
before = len(d["pending"])
d["pending"] = [x for x in d["pending"] if x.get("id") not in ids]
t = p + ".tmp"
with open(t, "w") as f:
    f.write(json.dumps(d, indent=2) + "\\n")
os.chown(t, st.st_uid, st.st_gid)
os.chmod(t, 0o640)
os.replace(t, p)
print(before - len(d["pending"]))
"""


def remove_on_pi(host: str, password: str, ids: list) -> None:
    if not ids:
        return
    r = ssh_sudo(host, password, "python3 -c " + shlex.quote(REMOVE_PY) + " "
                 + " ".join(shlex.quote(x) for x in [REQUESTS_FILE, *ids]))
    if r.returncode != 0:
        print(f"\n!! Could not remove {len(ids)} handled request(s) from the Pi: {r.stderr.strip()[-200:]}")
        print("   They are still pending there: refuse or withdraw them on the page, or run this again.")
        return
    print(f"Removed {r.stdout.strip()} handled request(s) from the Pi's list.")


# ---- Showing ------------------------------------------------------------------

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


def describe(p: dict, i: int, total: int) -> str:
    at = str(p.get("at", "?")).replace("T", " ")
    head = f"NEW PERSON {p.get('name')} ({p.get('role')})" if p.get("kind") == "add" else f"{p.get('name')} ({p.get('role')})"
    lines = [f"{i}/{total}. {head}   [id {p.get('id')}, asked by {p.get('by')}, {at}]"]
    if p.get("kind") == "add":
        lines.append(f"     key: {p.get('key_fp', '?')}")
    for c in p.get("changes", []):
        if p.get("kind") == "add" and c.get("field") == "role":
            continue
        lines.append(f"     {change_text(c)}")
    return "\n".join(lines)


# ---- users.yml: the change on the data, and the same change on the text --------

def ansible_limit(v):
    """Page form {cores, memory_mb} -> users.yml form {cpu_quota: "150%", memory_max: "2048M"}."""
    if not v:
        return None
    out = {}
    if v.get("cores") is not None:
        out["cpu_quota"] = f"{round(float(v['cores']) * 100)}%"
    if v.get("memory_mb") is not None:
        out["memory_max"] = f"{int(v['memory_mb'])}M"
    return out or None


def check_again(p: dict, users: list, roles: dict) -> None:
    """The same rules as web.py, checked here too: the Pi's file is not trusted blindly."""
    name, kind, role = p.get("name", ""), p.get("kind"), p.get("role")
    if kind not in ("add", "change"):
        raise Refused(f"unknown kind {kind!r}")
    if role not in roles:
        raise Refused(f"unknown role {role!r}")
    current = next((u for u in users if u.get("name") == name), None)
    if kind == "add":
        if not NAME_RE.match(name):
            raise Refused(f"bad name {name!r}")
        if current is not None:
            raise Refused(f"{name} is already in users.yml")
        if os.path.exists(os.path.join(KEYS_DIR, f"{name}.pub")):
            raise Refused(f"keys/{name}.pub already exists")
        key = str(p.get("key", ""))
        r = subprocess.run(["ssh-keygen", "-l", "-f", "-"], input=key, capture_output=True, text=True)
        if r.returncode != 0 or "\n" in key.strip():
            raise Refused("the SSH key is not one valid public key")
    else:
        if current is None or current.get("state") == "absent":
            raise Refused(f"{name} is not a person in users.yml (any more)")
        if role != current.get("role") and not (current.get("role") == "member" and role == "admin"):
            raise Refused(f"{current.get('role')} → {role} needs a new UID")
    for c in p.get("changes", []):
        if c.get("field") == "expires_on" and c.get("new") is not None:
            try:
                if not DATE_RE.match(c["new"]) or datetime.date.fromisoformat(c["new"]) < datetime.date.today():
                    raise ValueError
            except ValueError:
                raise Refused(f"end date {c.get('new')!r} is not a date from today on")
    if role == "guest":
        end = next((c["new"] for c in p.get("changes", []) if c.get("field") == "expires_on"), None)
        if not end and not (current or {}).get("expires_on"):
            raise Refused("a guest needs an end date")


def next_uid(users: list, role: str, ranges: dict) -> int:
    low, high = ranges[role]
    used = {int(u["uid"]) for u in users if u.get("uid") is not None}
    for uid in range(low, high + 1):
        if uid not in used:
            return uid
    raise Refused(f"no free UID left for {role} ({low}–{high})")


def apply_data(users: list, p: dict, uid) -> list:
    """The request applied to the parsed list (the reference for the text edit)."""
    users = copy.deepcopy(users)
    if p["kind"] == "add":
        entry = {"name": p["name"], "role": p["role"], "uid": uid}
        users.append(entry)
    else:
        entry = next(u for u in users if u.get("name") == p["name"])
    for c in p.get("changes", []):
        f = c.get("field")
        if f == "role":
            entry["role"] = c["new"]
        elif f == "expires_on":
            if c["new"] is None:
                entry.pop("expires_on", None)
            else:
                entry["expires_on"] = c["new"]
        elif f == "limits":
            lim = dict(entry.get("limits") or {})
            new = ansible_limit(c.get("new"))
            if new is None:
                lim.pop(c["machine"], None)
            else:
                lim[c["machine"]] = new
            if lim:
                entry["limits"] = lim
            else:
                entry.pop("limits", None)
    return users


ENTRY_RE = re.compile(r"""^(\s*)- name:\s*["']?([^"'#\s]+)["']?\s*(#.*)?$""")


def indent_of(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def find_entry(lines: list, name: str):
    """(first line, end line (exclusive, without trailing blanks), field indent) of a person's entry."""
    for i, line in enumerate(lines):
        m = ENTRY_RE.match(line)
        if m and m.group(2) == name:
            base = len(m.group(1))
            j = i + 1
            while j < len(lines) and (not lines[j].strip() or indent_of(lines[j]) > base):
                j += 1
            while j > i + 1 and not lines[j - 1].strip():
                j -= 1
            return i, j, base + 2
    raise Refused(f"{name}: entry not found in the text of users.yml")


def yaml_value(v) -> str:
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{k}: {yaml_value(x)}" for k, x in v.items()) + " }"
    if isinstance(v, int):
        return str(v)
    return json.dumps(str(v))                      # a quoted string: "2027-01-31", "150%"


def set_field(lines: list, start: int, end: int, fi: int, key: str, value) -> list:
    """Replace, add or (value None) remove `key:` in the entry; for limits the nested lines too."""
    pad = " " * fi
    k = next((j for j in range(start + 1, end) if lines[j].startswith(pad + key + ":")), None)
    if k is not None:                              # remove the old one (and nested lines)
        stop = k + 1
        while stop < end and (not lines[stop].strip() or indent_of(lines[stop]) > fi):
            stop += 1
        del lines[k:stop]
        end -= stop - k
        at = k
    else:
        at = end
    if value is None:
        return lines
    if key == "limits":
        new = [f"{pad}limits:"] + [f"{pad}  {host}: {yaml_value(v)}" for host, v in value.items()]
    else:                                          # a role is a plain word, as written by hand
        new = [f"{pad}{key}: {value if key == 'role' else yaml_value(value)}"]
    lines[at:at] = new
    return lines


def apply_text(text: str, before: list, after: list, p: dict) -> str:
    lines = text.split("\n")
    entry = next(u for u in after if u.get("name") == p["name"])
    if p["kind"] == "add":
        first = next((ENTRY_RE.match(x) for x in lines if ENTRY_RE.match(x)), None)
        base = len(first.group(1)) if first else 2
        while lines and not lines[-1].strip():
            lines.pop()
        pad, fi = " " * base, " " * (base + 2)
        block = [f"{pad}- name: {entry['name']}", f"{fi}role: {entry['role']}", f"{fi}uid: {entry['uid']}"]
        if entry.get("expires_on"):
            block.append(f"{fi}expires_on: {yaml_value(entry['expires_on'])}")
        if entry.get("limits"):
            block.append(f"{fi}limits:")
            block += [f"{fi}  {h}: {yaml_value(v)}" for h, v in entry["limits"].items()]
        return "\n".join(lines + block) + "\n"
    old = next(u for u in before if u.get("name") == p["name"])
    for key in ("role", "expires_on", "limits"):
        if old.get(key) != entry.get(key):
            start, end, fi = find_entry(lines, p["name"])
            lines = set_field(lines, start, end, fi, key, entry.get(key))
    return "\n".join(lines)


# ---- Main -----------------------------------------------------------------------

def ask(question: str) -> str:
    while True:
        a = input(question).strip().lower()
        if a in ("y", "n", "s"):
            return a
        print("   y = apply, n = refuse (removed from the list), s = skip (stays pending)")


def review(host: str, password: str, pending: list) -> None:
    with open(MAIN_VARS) as f:
        main_vars = yaml.safe_load(f)
    roles, ranges = main_vars["lab_roles"], main_vars["lab_uid_ranges"]
    with open(USERS_FILE) as f:
        original = f.read()
    text = original
    users = (yaml.safe_load(text) or {}).get("lab_users") or []
    applied, refused, new_keys = [], [], []

    for i, p in enumerate(pending, 1):
        print(describe(p, i, len(pending)))
        try:
            check_again(p, users, roles)
        except Refused as e:
            print(f"   !! cannot be applied: {e}")
            if ask("   Refuse it (n) or keep it pending (s)? [n/s] ") == "n":
                refused.append(p["id"])
            print()
            continue
        answer = ask("   Apply to users.yml? [y/n/s] ")
        if answer == "y":
            try:
                uid = next_uid(users, p["role"], ranges) if p["kind"] == "add" else None
                after = apply_data(users, p, uid)
                new_text = apply_text(text, users, after, p)
                if (yaml.safe_load(new_text) or {}).get("lab_users") != after:
                    raise Refused("the text edit does not give the expected result (users.yml layout?)")
            except Refused as e:
                print(f"   !! not applied: {e} (stays pending)\n")
                continue
            text, users = new_text, after
            applied.append(p["id"])
            if p["kind"] == "add":
                new_keys.append((p["name"], p["key"]))
                print(f"   → added with UID {uid}")
        elif answer == "n":
            refused.append(p["id"])
        print()

    if text != original:
        shutil.copy2(USERS_FILE, USERS_FILE + ".bak")
        with open(USERS_FILE, "w") as f:
            f.write(text)
        for name, key in new_keys:
            path = os.path.join(KEYS_DIR, f"{name}.pub")
            with open(path, "w") as f:
                f.write(key.strip() + "\n")
            os.chmod(path, 0o644)
            print(f"Wrote keys/{name}.pub")
        print(f"\nusers.yml changed (old version: users.yml.bak):\n")
        subprocess.run(["git", "--no-pager", "diff", "--no-index", "--color=always",
                        USERS_FILE + ".bak", USERS_FILE])
    remove_on_pi(host, password, applied + refused)
    print(f"\nApplied {len(applied)}, refused {len(refused)}, "
          f"still pending {len(pending) - len(applied) - len(refused)}.")
    if applied:
        print("Next, nothing has changed on the machines yet:\n"
              "  cd ~/home-lab/ansible && ansible-playbook site.yml --check --diff -K\n"
              "  then without --check, and refresh the page: ansible-playbook users-snapshot.yml -K")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--host", default="raspberrypi", help="where web.py runs (default: %(default)s)")
    ap.add_argument("--list", action="store_true", help="only show the requests (read-only)")
    ap.add_argument("--json", action="store_true", help="print the raw list as JSON (read-only)")
    args = ap.parse_args()
    password = getpass.getpass(f"sudo password on {args.host}: ")
    pending = fetch(args.host, password)
    if args.json:
        print(json.dumps(pending, indent=2))
        return
    if not pending:
        print("No pending requests.")
        return
    if args.list:
        for i, p in enumerate(pending, 1):
            print(describe(p, i, len(pending)) + "\n")
        print("Read-only: nothing was changed.")
        return
    review(args.host, password, pending)


if __name__ == "__main__":
    main()
