# Runbook: lab users page (demo)

The lab site's users page, `https://lab.polcarboni.dev/users/`
([ADR 0019](../adr/0019-lab-users-page.md), Proposed). It shows the Linux
accounts of each lab machine. The lab site also gets a home page at `/`, and
the live view moves to `/liveview/`.

**Status:** phase 0, demo. The accounts on the page are **fake**
(`services/live-view/dev/mock_users.json`, yellow "Simulation" banner). Only
the "NOW" column (who is active) is real, from the live view agents. Code on
branch `feat/lab-users`, not merged into `main`.

Why fake: every VPN user can still open every lab page (ADR 0016 phase 1).
Real account data comes only after per-page access (ADR 0019 phases 1–3).

| What | Where |
|---|---|
| Page and data endpoint | `web.py` (same process as the live view), `/users/`, `/users/accounts` |
| Page files on the Pi | `/opt/lab-live/web/home.html`, `users.html`, `users.js` |
| Demo data on the Pi | `/etc/lab-live/users-demo.json` (copy of `mock_users.json`) |
| Switch | `lab_live_users_demo` in `ansible/live-view.yml` (`true` = demo data, `false` = none) |
| Deploy | `ansible-playbook live-view.yml --tags viewer -K` |

Nothing in SSH, the firewall, Tailscale or Caddy changes. Caddy already sends
every path except `css/`, `js/`, `img/` to `web.py`.

## 1. Preview on the laptop (fake agents too)

```bash
cd ~/home-lab
services/live-view/dev/preview.sh
```

Open `http://127.0.0.1:8090/`. The preview passes `--users dev/mock_users.json`
to `web.py` and rebuilds `users.js` on every change of `web/src/users.ts`.

## 2. Deploy (from the branch)

Rollback first: [section 4](#4-revert).

```bash
cd ~/home-lab
git switch feat/lab-users
git status --short            # nothing staged or modified in services/ or ansible/
cd ansible
ansible-playbook live-view.yml --tags viewer --check --diff -K
```

Expected in the dry run (Pi only; the page is built on the laptop first):

| Task | Expected |
|---|---|
| `Viewer program` | `changed`: `web.py` (new routes) |
| `Web page (skeleton + built logic)` | `changed`: `index.html` (menu), `home.html`, `users.html`, `users.js` (new) |
| `Users page demo data` | `changed`: `/etc/lab-live/users-demo.json` (new) |
| `Web page service` | `changed`: `ExecStart=… web.py --users /etc/lab-live/users-demo.json` |
| `No users page demo data` | `skipping` |
| Everything else | `ok` |

Then apply:

```bash
ansible-playbook live-view.yml --tags viewer -K
```

The page restarts only if someone is watching it; otherwise the next visit
starts the new version.

## 3. Verify

### On the Pi (read-only)

```bash
ssh raspberrypi
systemctl cat lab-live-web.service | grep ExecStart
ls -l /opt/lab-live/web/ /etc/lab-live/users-demo.json
```

Expected: `ExecStart=… web.py --users /etc/lab-live/users-demo.json`; the web
folder holds `app.js`, `home.html`, `index.html`, `users.html`, `users.js`;
the demo file exists (`-rw-r--r-- root root`).

### From the laptop (Tailscale on)

```bash
L=https://lab.polcarboni.dev
for p in / /liveview/ /users/ /users/accounts /users/users.js /liveview/app.js /info /users/nothing; do
  printf '%-18s ' "$p"; curl -s -o /dev/null -w '%{http_code}\n' "$L$p"
done
curl -s -o /dev/null -w '%{http_code} -> %{redirect_url}\n' $L/liveview
curl -s $L/users/accounts | python3 -c 'import sys, json; d = json.load(sys.stdin); print(d["source"], list(d["hosts"]))'
```

| Test | Expected | Kind |
|---|---|---|
| `/`, `/liveview/`, `/users/` | `200` | positive |
| `/users/accounts`, `/users/users.js`, `/liveview/app.js` | `200` | positive |
| `/info` (old address of the live view) | `200` | positive: old addresses still work |
| `/liveview` (no slash) | `302 -> …/liveview/` | positive |
| `/users/nothing` | `404` | negative: only known paths |
| Accounts | `simulation ['raspberrypi', 'nvidia-jetson-orin-nx']` | positive: **fake** data |

### In the browser

| Page | Expected |
|---|---|
| `/` | Two cards: Live view, Users |
| `/liveview/` | The live view as before; menu has "Users" |
| `/users/` | Yellow "Simulation" banner; one card per machine with a green LED; the fake accounts; "NOW" shows the **real** activity (your own SSH session as `polcarboni`) |
| Phone, Tailscale **off** | Not reachable (as for the whole lab site) |

## 4. Revert

Two ways. Neither touches SSH, the firewall or Tailscale.

### A. Back to `main` completely

```bash
cd ~/home-lab
git switch main
cd ansible
ansible-playbook live-view.yml --tags viewer --check --diff -K   # web.py, index.html, service file go back
ansible-playbook live-view.yml --tags viewer -K
ssh raspberrypi 'sudo rm -f /opt/lab-live/web/home.html /opt/lab-live/web/users.html /opt/lab-live/web/users.js /etc/lab-live/users-demo.json'
```

`main`'s playbook doesn't know the new files, so the last line removes them
(harmless if left: nothing uses them).

Check: `https://lab.polcarboni.dev/` shows the live view again;
`/users/` → `404`; `systemctl cat lab-live-web.service | grep ExecStart` has no
`--users`.

### B. Keep the new pages, drop the demo data (stay on the branch)

Set `lab_live_users_demo: false` in `ansible/live-view.yml`, then dry run and
apply as in section 2. The demo file and the `--users` option are removed;
`/users/` says "No accounts: no accounts source (web.py --users FILE)".

## 5. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `/users/` says "users.js not built yet" | Build step skipped or failed | Run `npm run build` in `services/live-view/web`, deploy again |
| "No accounts: no accounts source" | `web.py` started without `--users` | Check `ExecStart`; `systemctl daemon-reload` happens in the playbook; the page process picks up the new `ExecStart` at its next start (it exits 60 s after the last viewer) |
| Cards stay grey ("waiting for the live stream") | `/users/events` not answering | `journalctl -u lab-live-web -n 30` on the Pi |
| Home page shows unstyled | The website's look missing | See the [lab site runbook](lab-site.md) |

## Resource limits: check on the Jetson

Per-user limits (ADR 0019) use the same mechanism as today's guest limits: a
systemd drop-in per user slice. These checks were run on 2026-12-04 over SSH,
as the admin user, with **temporary** limits that end with each test
(`systemd-run --scope`); nothing was written to disk.

### Read-only: is it there?

```bash
stat -fc %T /sys/fs/cgroup
cat /sys/fs/cgroup/cgroup.controllers
cat /proc/self/cgroup
systemctl show user-1000.slice -p MemoryMax -p MemorySwapMax -p CPUQuotaPerSecUSec -p TasksMax
ls /etc/systemd/system/ | grep 'user-.*slice'
swapon --show
cat /sys/fs/cgroup/user.slice/user-1000.slice/user@1000.service/cgroup.controllers
```

```
cgroup2fs
cpuset cpu io memory hugetlb pids
0::/user.slice/user-1000.slice/session-3.scope
CPUQuotaPerSecUSec=infinity
MemoryMax=infinity
MemorySwapMax=infinity
TasksMax=40561
user-5101.slice.d                  # a guest's limits, written by Ansible
NAME       TYPE        SIZE USED PRIO
/dev/zram0 partition 977.7M   0B    5
…                                  # 8 zram devices, 7.6 GiB swap in total
memory pids                        # delegated to the user's own systemd
```

The guest slice: `CPUQuotaPerSecUSec=500ms` (= 50 %), `MemoryMax=2147483648` (2 GiB).

### CPU: 4 busy processes, 50 % together

```bash
systemd-run --user --scope -p CPUQuota=50% -- timeout 20 sh -c 'for i in 1 2 3 4; do yes > /dev/null & done; wait'
```

`top` in a second session: the four `yes` at 12.7 + 12.7 + 11.8 + 10.8 % =
**48 %**, machine 92 % idle. The limit covers **all** of a user's processes
together. `CPUQuota` counts per core: 100 % = one of the Jetson's 8 cores.

If the CPU limit doesn't apply with `--user` (the user manager isn't given the
`cpu` controller, see `memory pids` above), run it through the system manager:
`sudo systemd-run --scope --uid=polcarboni -p CPUQuota=50% -- …`.

### Memory: 300 MB limit

```bash
systemd-run --user --scope -p MemoryMax=300M -p MemorySwapMax=0 -- python3 -c "
a = []
for i in range(20):
    a.append(bytearray(50 * 1024 * 1024))
    print(len(a) * 50, 'MB', flush=True)
"
```

```
50 MB
…
250 MB
Killed
```

### GPU memory under a 1.5 GB limit

```bash
systemd-run --user --scope -p MemoryMax=1500M -p MemorySwapMax=0 -- ~/.venv/yolo/bin/python -c "
import torch
x = []
for i in range(12):
    x.append(torch.empty(256 * 1024 * 1024, dtype=torch.uint8, device='cuda'))
    torch.cuda.synchronize()
    print((i + 1) * 256, 'MB on GPU', flush=True)
"
```

```
256 MB on GPU
512 MB on GPU
768 MB on GPU
1024 MB on GPU
Killed
```

### Who killed them

```bash
sudo dmesg | grep -i "memory cgroup out of memory" | tail -3
```

```
Memory cgroup out of memory: Killed process … (python3) total-vm:326484kB, anon-rss:306220kB, … UID:1000 …
Memory cgroup out of memory: Killed process … (python) total-vm:18745320kB, anon-rss:1643944kB, … UID:1000 …
```

Both kills came from the memory limit. The GPU buffers appear as normal
process memory (`anon-rss` ≈ 1.57 GB), because the Jetson's GPU uses the same
RAM: **`MemoryMax` caps RAM and GPU memory together.** PyTorch with CUDA
takes about 0.5 GB before any model.

| Finding | Consequence |
|---|---|
| CPU, memory, processes can be capped per user | Defaults per role, overrides per user and machine (ADR 0019) |
| GPU memory counts toward `MemoryMax` | No separate GPU limit needed; GPU users need ≥ 2 GB |
| zram swap (7.6 GiB) | Always set `MemorySwapMax`, or the memory limit is soft |
| GPU compute can't be split per user | GPU access stays yes/no (`gpu` capability) |
| The locked account `user` is still in `video` and `render` | Cleanup follow-up |
