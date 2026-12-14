# Current development

What is temporary or accepted for now, and when to look at it again.
Remove an entry once it's settled.

_Last updated: 2026-12-14_

## Open for now (accepted risks)

| Since | What | Why it's OK for now | Revisit when |
|---|---|---|---|
| 2026-11-23 | **No Ansible Vault.** Secrets live unencrypted outside the repo: on the laptop the Cloudflare Tunnel token, the translator API key (`ansible/secrets/`, gitignored) and the website deploy key (`~/.ssh/website-deploy`); on the Pi the Cloudflare DNS token for Caddy (placed by hand) | Only on the owner's machines, never committed (gitignore + gitleaks) | Before anyone else runs the playbooks: 📝 Ansible Vault ([plan](plans/ansible-vault.md)) |
| 2026-11-21 | **Port 22 open to every tailnet user** ([ADR 0007](adr/0007-tailscale-access-policy.md)): Linux alone decides who gets a shell | Ease of use; only trusted people and short-term visitors. Limiting it with `group:ssh-users`: considered, not planned (2026-12-13) | Before inviting anyone not trusted who stays |
| 2026-11-19 | **Test guest `labtest`** on both nodes (expired 2026-12-09, kept) | Used to test guest access and change requests; can't log in after its end date | When a guest test is needed again: extend it ([runbook](runbooks/user-management.md)) |
