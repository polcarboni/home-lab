# Runbook: package updates (automatic and by hand)

Goal: Debian / Ubuntu updates install by themselves every night; everything
else is updated by hand, one host at a time, when the owner chooses
([ADR 0010](../adr/0010-automatic-updates.md)).

Status: automatic updates applied on the Pi and the Jetson 2026-11-23
(first as security only, then with normal Debian / Ubuntu updates);
notice in Grafana applied 2026-11-23. `upgrade.yml` tested 2026-11-23: Pi
35 packages installed (0 removed, checks OK, no reboot required), Jetson
`--check` (nothing pending). First automatic runs checked 2026-11-25 (section 3,
check 5): Pi 06:00 on 2026-11-24 and 2026-11-25, nothing to install; Jetson
(off since 2026-11-23 night) caught up 15 minutes after start-up, installed
`tzdata`, "All upgrades installed", no errors.

Reading the log: a run that stops after `Initial whitelist` with no end line
is normal. It's started by `apt-daily.service` (package list refresh, random
time of day), not the 06:00 install job. The install job's runs end with
`No packages found …` or `All upgrades installed`. A host that was off at
06:00 catches up soon after it starts (the timer is persistent).

## 1. How it works

```
Every night ~06:00 (systemd timer apt-daily-upgrade, catches up after the host was off)
  unattended-upgrades on each host
    Debian / Ubuntu (security + normal)    → installed automatically
    Raspberry Pi kernel/firmware, NVIDIA,
    Grafana, Docker, ROS                   → left waiting
    reboot                                 → never

Every 15 min: prometheus-node-exporter-apt.timer
    → pending updates per source + "reboot required" → Prometheus → Grafana "Lab updates"

When the owner chooses: ansible-playbook upgrade.yml (from the laptop)
    → shows the list → asks → backs up /etc → installs → checks → (reboot if asked)
```

| File in the repo | What it is |
|---|---|
| `ansible/updates.yml` | **Sets up** the automatic part (run once, and again after a config change) |
| `ansible/templates/20auto-upgrades.j2` | `/etc/apt/apt.conf.d/20auto-upgrades`: turns on the nightly run |
| `ansible/templates/52lab-unattended-upgrades.j2` | `/etc/apt/apt.conf.d/52lab-unattended-upgrades`: allowed sources, no reboot, no removals, no mail |
| `ansible/upgrade.yml` | **Runs** an update by hand |
| `ansible/files/grafana/dashboards/lab-updates.json` | Grafana dashboard "Lab updates" (installed by `monitoring.yml`) |

## 2. Set up or change the automatic part

```bash
cd ~/home-lab/ansible
ansible-playbook updates.yml --check --diff -K
ansible-playbook updates.yml --diff -K
```

**Expected:** `failed=0`; a second dry run reports `changed=0`.

## 3. Check

Run on each host (`ssh -t <host> "..."` from the laptop works too):

| # | Command | Expected |
|---|---|---|
| ✅ 1 | `sudo unattended-upgrade --dry-run --debug 2>&1 \| grep 'Allowed origins'` | Pi: `Debian-Security`, `trixie-updates`, `trixie` (label `Debian`). Jetson: `jammy-security`, `jammy-updates` |
| ❌ 2 | Same command | **No** `Raspberry Pi Foundation`, `Nvidia`, `UbuntuESM`, Grafana, Docker, ROS |
| ✅ 3 | `systemctl cat apt-daily-upgrade.timer \| grep -E 'OnCalendar\|Persistent'` | `6:00`, `Persistent=true` |
| ✅ 4 | `curl -s localhost:9100/metrics \| grep -E '^(apt_upgrades_pending\|node_reboot_required)'` | One line per source with pending updates, and `node_reboot_required 0` or `1` |
| ✅ 5 | The morning after: `sudo tail -20 /var/log/unattended-upgrades/unattended-upgrades.log` | `Packages that will be upgraded: ...` and `All upgrades installed` |
| ✅ 6 | Grafana: `http://<pi-tailscale-ip>:3000/d/lab-updates` | "Automatic (next night)" back to 0 after the nightly run |

## 4. Every day: nothing to do

Look at the **"Lab updates"** dashboard now and then:

| Panel | Meaning | What to do |
|---|---|---|
| Automatic (next night) | Debian / Ubuntu updates waiting for tonight | Nothing. Above 0 during the day is normal |
| By hand (upgrade.yml) | Outside sources waiting for you | When it's high, or about once a month: section 5 |
| Reboot required: Yes | A kernel (or, on the Jetson, a library) was updated | Reboot when you can watch: section 6 |

## 5. Update by hand (`upgrade.yml`)

One host at a time, from the laptop:

```bash
cd ~/home-lab/ansible
ansible-playbook upgrade.yml --limit raspberrypi -K
```

What happens:

1. Refreshes the package lists.
2. Jetson: finds the NVIDIA packages that have an update and **holds** them for this run.
3. Shows **what would change**: `To install or upgrade` (old → new version) and **`To REMOVE`**.
4. Asks: `Install these on raspberrypi? Type yes to continue`.
   **Read `To REMOVE`**: if it isn't empty, type `no` and look first.
5. On `yes`: backs up `/etc` to `/root/etc-before-<date>.tgz`, installs (`apt full-upgrade`,
   keeps your config files on conflicts).
6. Releases the NVIDIA holds (also when something failed).
7. Checks: no half-installed package (`dpkg --audit`); `ssh`, `tailscaled`, `lab-firewall` active.
8. Says `reboot required: YES / no`.

Anything other than `yes` stops with "nothing was installed". Without
`--limit` it does the Pi, then the Jetson, asking for each; a `no` stops both.

| Option | Effect |
|---|---|
| `--check` | Only steps 1–3 (look, don't ask, don't install) |
| `-e reboot=true` | After step 8: if a reboot is required, reboots, waits up to 15 min for SSH, checks the services again |
| `-e include_nvidia=true` | Jetson: NVIDIA packages are updated too. **Read NVIDIA's release notes for the new Jetson Linux version first**; keep a way to reflash the Jetson |

## 6. Reboot

By hand, while you can watch it come back:

```bash
ssh raspberrypi 'sudo reboot'
# after 1–2 minutes:
ssh raspberrypi 'systemctl is-active ssh tailscaled lab-firewall'
```

or `ansible-playbook upgrade.yml --limit raspberrypi -K -e reboot=true`
(nothing to install → goes straight to the reboot check).

Expected after the reboot: `active` three times; Grafana "Reboot required: No".

## 7. Rollback

| What | How |
|---|---|
| Stop the automatic updates | On the host: `sudo rm /etc/apt/apt.conf.d/20auto-upgrades /etc/apt/apt.conf.d/52lab-unattended-upgrades` (the next `updates.yml` run puts them back: remove the play first) |
| Remove completely | `sudo apt purge unattended-upgrades prometheus-node-exporter-collectors` |
| Back to "security only" | Remove the `-updates` and plain `${distro_codename}` lines from `52lab-unattended-upgrades.j2`, re-run `updates.yml` |
| A package update broke something | No one-step undo. See what changed: `/var/log/apt/history.log`; install the old version if apt still has it: `apt policy <pkg>`, `sudo apt install <pkg>=<old-version>`; config from `/root/etc-before-<date>.tgz` |
| New kernel doesn't boot | Pi: the old kernel stays installed (unused kernels are never removed automatically); boot it from the boot media. Jetson: NVIDIA packages only change with `include_nvidia=true` |

## 8. Problems

| Symptom | Cause / fix |
|---|---|
| NVIDIA packages still held after `upgrade.yml` (`apt-mark showhold` lists them) | The run was stopped hard (Ctrl+C). Safe; release: `sudo apt-mark unhold $(apt-mark showhold)` (check the list first: only NVIDIA packages you didn't hold yourself) |
| `dpkg --audit` check fails | An install was interrupted: `sudo dpkg --configure -a`, then run `upgrade.yml` again |
| "Automatic" panel doesn't go to 0 | `sudo tail -50 /var/log/unattended-upgrades/unattended-upgrades.log`; packages with a config-file question are skipped on purpose (update them with `upgrade.yml`) |
| No data for a host in Grafana | Host off, or `systemctl status prometheus-node-exporter-apt.timer` |
| Pi shows "Reboot required: No" after a libc / OpenSSL update | Expected: Debian only flags kernel updates (ADR 0010). Reboot after big library updates anyway |
