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

Add a person from the terminal, without the page (no Pi, no password needed):
    scripts/lab-requests.py --add           # asks name, role, key, days; ? = help
    scripts/lab-requests.py --add anna      # asks role, key, days (again after a typo)
    scripts/lab-requests.py --add bob --role guest --key bob.pub --days 30
--key takes a .pub file or the pasted key line. --role admin asks to type the
name again. A question stops the script after 3 wrong answers (? = help). The same checks and the same
edits as for a page request: next free UID for the role, end date = today +
DAYS (required for guests, at most 366), the diff is shown before anything is
written.
"""
import argparse
import copy
import datetime
import difflib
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
MAX_DAYS = 366                       # guest end date at most this far ahead (as on the page)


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
        save(text, new_keys)
        print(f"\nusers.yml changed (old version: users.yml.bak):\n")
        subprocess.run(["git", "--no-pager", "diff", "--no-index", "--color=always",
                        USERS_FILE + ".bak", USERS_FILE])
    remove_on_pi(host, password, applied + refused)
    print(f"\nApplied {len(applied)}, refused {len(refused)}, "
          f"still pending {len(pending) - len(applied) - len(refused)}.")
    if applied:
        print(NEXT_STEPS)


NEXT_STEPS = ("Next, nothing has changed on the machines yet:\n"
              "  cd ~/home-lab/ansible && ansible-playbook site.yml --check --diff -K\n"
              "  then without --check, and refresh the page: ansible-playbook users-snapshot.yml -K")


def save(text: str, new_keys: list) -> None:
    """Write users.yml (old one kept as users.yml.bak) and keys/NAME.pub for new people."""
    shutil.copy2(USERS_FILE, USERS_FILE + ".bak")
    with open(USERS_FILE, "w") as f:
        f.write(text)
    for name, key in new_keys:
        path = os.path.join(KEYS_DIR, f"{name}.pub")
        with open(path, "w") as f:
            f.write(key.strip() + "\n")
        os.chmod(path, 0o644)
        print(f"Wrote keys/{name}.pub")


KEY_PREFIXES = ("ssh-", "sk-", "ecdsa-")


def read_key(value: str) -> str:
    """A pasted key line, or the path of a .pub file. ValueError if it isn't one valid public key."""
    value = value.strip()
    if value.startswith(KEY_PREFIXES):
        key = value
    else:
        try:
            with open(os.path.expanduser(value)) as f:
                key = f.read().strip()
        except OSError as e:
            raise ValueError(f"not a key and not a readable file ({e.strerror})")
    r = subprocess.run(["ssh-keygen", "-l", "-f", "-"], input=key, capture_output=True, text=True)
    if r.returncode != 0 or "\n" in key:
        raise ValueError("not one valid public key (one line starting with ssh-ed25519 …)")
    return key


ADD_ROLES = ("member", "guest", "admin")


def parse_role(value: str) -> str:
    if value.strip() not in ADD_ROLES:
        raise ValueError("member, guest or admin")
    return value.strip()


def parse_days(value: str, required: bool):
    value = value.strip()
    if not value and not required:
        return None
    if not value.isdigit() or not 1 <= int(value) <= MAX_DAYS:
        raise ValueError(f"a number from 1 to {MAX_DAYS}" + ("" if required else ", or empty for no end date"))
    return int(value)


def one_of(options, message: str):
    """A parse function for ask_until(): the answer must be one of options."""
    def parse(value: str) -> str:
        if value.strip() not in options:
            raise ValueError(message)
        return value.strip()
    return parse


MAX_TRIES = 3                        # wrong answers to one question before the script stops


def ask_until(question: str, parse, help_text: str):
    """Ask again until parse() accepts the answer; stop after MAX_TRIES wrong answers.
    '?' or 'help' shows help_text and doesn't count as a wrong answer."""
    wrong = 0
    while True:
        try:
            answer = input(question)
        except EOFError:
            sys.exit("\nno answer: nothing written")
        if answer.strip().lower() in ("?", "help", "--help", "-h"):
            print("  " + help_text.replace("\n", "\n  "))
            continue
        try:
            return parse(answer)
        except ValueError as e:
            wrong += 1
            if wrong >= MAX_TRIES:
                sys.exit(f"  {e}\n{MAX_TRIES} wrong answers: stopped, nothing written")
            print(f"  {e}   (? = help, {MAX_TRIES - wrong} {'try' if MAX_TRIES - wrong == 1 else 'tries'} left)")


HELP_NAME = "The Linux user name: lowercase letters, digits and -, starting with a letter (e.g. anna)."
HELP_ROLE = ("member: trusted, real work: GPU, shared folder, containers; no sudo.\n"
             "guest:  short visit: no tunnels, 50% CPU, 2 GB memory, the account ends on a date.\n"
             "admin:  full control of every machine (sudo, docker): only for someone you trust\n"
             "        as much as yourself. Asks for an extra confirmation.")
HELP_KEY = ("The person's PUBLIC key: one line starting with ssh-ed25519, from their\n"
            "~/.ssh/id_ed25519.pub. Paste the line, or give the path of the .pub file they sent.")
HELP_DAYS = (f"How many days from today the account works (1–{MAX_DAYS}); then it is disabled.\n"
             "Required for guests; for members, empty = no end date.")


def add_local(name: str, role, key_value, days) -> None:
    """--add: the owner's own 'add' request, from the terminal. Same checks and edits as review().
    What is missing from the command line is asked, one question at a time."""
    with open(MAIN_VARS) as f:
        main_vars = yaml.safe_load(f)
    roles, ranges = main_vars["lab_roles"], main_vars["lab_uid_ranges"]
    with open(USERS_FILE) as f:
        text = f.read()
    users = (yaml.safe_load(text) or {}).get("lab_users") or []
    def parse_name(value: str) -> str:
        value = value.strip()
        if not NAME_RE.match(value):
            raise ValueError("lowercase letters, digits and -, starting with a letter")
        if any(u.get("name") == value for u in users):
            raise ValueError(f"{value} is already in users.yml")
        return value

    asking = not name or role is None or key_value is None
    if asking:
        print("Adding a person. Type ? at any question for help.")
    if not name:
        name = ask_until("Name: ", parse_name, HELP_NAME)
    else:
        try:                                       # before any question: no point answering them
            parse_name(name)
        except ValueError as e:
            sys.exit(f"cannot add {name}: {e}")
    if role is None:
        role = ask_until("Role [member/guest/admin]: ", parse_role, HELP_ROLE)
    if key_value is None:
        key = ask_until("Public key (paste the line, or a .pub file): ", read_key, HELP_KEY)
    else:
        try:
            key = read_key(key_value)
        except ValueError as e:
            sys.exit(f"--key: {e}")
    if days is None and (role == "guest" or asking):
        days = ask_until(f"Days until the account ends (1–{MAX_DAYS}"
                         + ("): " if role == "guest" else ", empty = no end date): "),
                         lambda v: parse_days(v, required=role == "guest"), HELP_DAYS)

    p = {"kind": "add", "name": name, "role": role, "key": key,
         "changes": [{"field": "role", "old": None, "new": role}]}
    end = None
    if days is not None:
        if not 1 <= days <= MAX_DAYS:
            sys.exit(f"--days must be 1–{MAX_DAYS}")
        end = (datetime.date.today() + datetime.timedelta(days=days)).isoformat()
        p["changes"].append({"field": "expires_on", "old": None, "new": end})
    try:
        check_again(p, users, roles)
        # admin has no UID range of its own: a new admin takes the member range, as a
        # member promoted to admin on the page keeps its member UID.
        uid = next_uid(users, "member" if role == "admin" else role, ranges)
        after = apply_data(users, p, uid)
        new_text = apply_text(text, users, after, p)
        if (yaml.safe_load(new_text) or {}).get("lab_users") != after:
            raise Refused("the text edit does not give the expected result (users.yml layout?)")
    except Refused as e:
        sys.exit(f"cannot add {name}: {e}")

    fp = subprocess.run(["ssh-keygen", "-l", "-f", "-"], input=key, capture_output=True, text=True).stdout.strip()
    print(f"New person: {name}, {role}, UID {uid} (next free)"
          + (f", ends {end} (in {days} day{'' if days == 1 else 's'})" if end else ", no end date"))
    print(f"Key: {fp}")
    print("     compare this fingerprint with the one the person sees (ssh-keygen -lf their .pub)\n")
    added = [x for x in difflib.unified_diff(text.splitlines(), new_text.splitlines(), lineterm="", n=0)
             if x.startswith("+") and not x.startswith("+++")]
    print("users.yml would get:\n" + "\n".join(added) + "\n")
    if role == "admin":
        print("!! ADMIN: sudo and docker on every machine, the same power as you.\n"
              "   sudo will ask for their own password, which a new account doesn't have:\n"
              "   set it on each machine (sudo passwd NAME). docker works without it.\n"
              "   The lab pages' admin role is separate: group:admins in the Tailscale policy.\n")
        a = ask_until(f"Type the name again to confirm ({name}), or n to cancel: ",
                      one_of((name, "n"), f"type {name} or n"),
                      "Typing the name makes an admin harder to add by mistake.")
        a = "y" if a == name else "n"
    else:
        a = ask_until(f"Write users.yml and keys/{name}.pub? [y/n] ",
                      one_of(("y", "n"), "y or n"),
                      "y = write the two files (nothing changes on the machines yet), n = cancel.")
    if a == "n":
        print("Nothing written.")
        return
    save(new_text, [(name, key)])
    print("Wrote users.yml (old version: users.yml.bak)\n")
    print(NEXT_STEPS)


def main() -> None:
    ap = argparse.ArgumentParser(
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Lab people in users.yml, two ways (nothing changes on the machines until\n"
                    "you run the Ansible playbook):\n"
                    "  - no arguments: review the change requests sent from the lab users page\n"
                    "    (asks for the Pi's sudo password);\n"
                    "  - --add NAME: add a person from the terminal (no Pi, no password).",
        epilog="examples:\n"
               "  scripts/lab-requests.py                      review the page's requests\n"
               "  scripts/lab-requests.py --list               only show them\n"
               "  scripts/lab-requests.py --add                asks name, role, key and days (? = help)\n"
               "  scripts/lab-requests.py --add anna           asks role, key and days\n"
               "  scripts/lab-requests.py --add bob --role guest --days 30 \\\n"
               "      --key 'ssh-ed25519 AAAA… bob@laptop'     all in one line (or --key bob.pub)")
    ap.add_argument("--host", default="raspberrypi", help="where web.py runs (default: %(default)s)")
    ap.add_argument("--list", action="store_true", help="only show the page's requests (read-only)")
    ap.add_argument("--json", action="store_true", help="print the page's requests as JSON (read-only)")
    ap.add_argument("--add", metavar="NAME", nargs="?", const="",
                    help="add a person from the terminal; what is missing is asked (also the name)")
    ap.add_argument("--role", choices=ADD_ROLES, help="with --add (admin: asks for an extra confirmation)")
    ap.add_argument("--key", metavar="KEY", help="with --add: the pasted public key line, or a .pub file")
    ap.add_argument("--days", type=int, help=f"with --add: account ends in DAYS (1–{MAX_DAYS}); required for guests")
    args = ap.parse_args()
    if args.add is not None:
        add_local(args.add, args.role, args.key, args.days)
        return
    if args.role or args.key or args.days is not None:
        ap.error("--role, --key and --days go with --add")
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
