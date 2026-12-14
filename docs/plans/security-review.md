# Plan: security review of what's running

_Status: started 2026-11-25. Area 1 done; areas 2–5 📝 planned._

Goal: check everything that already exists, starting from what the internet
can reach and moving inwards. Each finding: explain, fix, positive + negative
test, rollback; checks end up in the matching runbook.

| # | Area | Checks | Status |
|---|---|---|---|
| 1 | **Website responses** | Security headers, server details, hidden files, folder listings, redirects | ✅ 2026-11-25: CSP, Permissions-Policy, HSTS added; redirects fixed ([runbook](../runbooks/website.md), section 5) |
| 2 | **Cloudflare and tunnel** | Account 2FA; SSL/TLS mode and minimum TLS version; which hostnames the tunnel forwards (only the site, catch-all refused); token file permissions on the Pi; HSTS / Always Use HTTPS on `polcarboni.com` | 📝 To do |
| 3 | **Outside view of the network** | Port scan of the home's public IPv4 and the Pi's and Jetson's public IPv6 from outside (mobile data, VPN off); 8090 / 9090 / 3000 blocked on IPv6 | 📝 To do |
| 4 | **The repo** | Secret scan of the **whole git history** (`gitleaks detect`), not only new commits; what the public repo reveals (names, structure) | 📝 To do (with the history rewrite before going public) |
| 5 | **The hosts** | Listening services (`ss -tulnp`) vs the Services table; accounts (`labtest`: the test guest, kept); sudo; SSH; the desktop (lightdm) still running on the Pi; Jetson desktop autologin (✅ off, checked 2026-12-13)| 📝 To do |

Known accepted risk: the tunnel token is a plain file in `ansible/secrets/`
(gitignored), no Ansible Vault yet (see `docs/current-development.md`).
