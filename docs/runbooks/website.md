# Runbook: public website (`polcarboni.dev`)

Goal: a public static site served by the Pi through a Cloudflare Tunnel, with
no open port ([ADR 0011](../adr/0011-public-website-cloudflare-tunnel.md)).
`polcarboni.com` redirects to `polcarboni.dev`.

Status: in progress. Step 1 (nginx) done and tested 2026-11-23; next: the tunnel.

## 1. Web server (nginx, loopback only)

Playbook `ansible/website.yml`, inventory group `[website]`
(`website_domain`, `website_listen=127.0.0.1:8080`). Site files:
`services/website/site/`.

From `ansible/` on the laptop:

```bash
ansible-playbook website.yml --check --diff -K   # dry run
ansible-playbook website.yml --diff -K           # apply
```

| Test | On | Command | Expected |
|---|---|---|---|
| ✅ Page served locally | Pi | `curl -s http://127.0.0.1:8080/ \| grep '<h1>'` | `<h1>polcarboni.dev</h1>` |
| ✅ Listens on loopback only | Pi | `sudo ss -ltnp \| grep nginx` | Only `127.0.0.1:8080`, no `0.0.0.0:80` / `[::]:80` |
| ❌ Not reachable from the network | Laptop | `curl -m 5 http://raspberrypi:8080/` | Fails (refused or timeout) |
| ❌ No default site | Laptop | `curl -m 5 http://raspberrypi/` | Fails |

✅ 2026-11-23: all four tests pass; second run `changed=0`.

> **Lesson (first apply):** nginx kept running with Debian's default site on
> `:80` because the reload never happened: the `nginx -t` handler had
> `changed_when: false`, so its `notify` to the reload handler never fired.
> Fix: both handlers `listen: Reload nginx` and run in order. The host
> firewall blocked `:80` from the network the whole time (both laptop tests
> timed out). If nginx ever shows `:80`: `sudo nginx -t && sudo systemctl reload nginx`.

**Rollback:** on the Pi,

```bash
sudo systemctl disable --now nginx
sudo apt purge nginx nginx-common
sudo rm -rf /var/www/polcarboni.dev
```

Then remove `[website]` from the inventory (or revert the commit). Nothing
else depends on nginx yet.
