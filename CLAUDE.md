# CLAUDE.md

Guidance for Claude Code working in this repository.

## What this repo is

A personal home lab and a **public portfolio** of sysadmin / data / AI-ML work.

| Node | Role |
|---|---|
| HP ProBook 450 G7 (laptop) | Control node: Ansible, builds and deploys |
| Jetson Orin NX 16 GB | AI/ML: GPU containers, AI-based translation service |
| Raspberry Pi 5 | Always-on gateway: reverse proxy (nginx, Caddy), website + Cloudflare Tunnel, lab site, monitoring |

All nodes talk over **Tailscale**; no ports are exposed to the internet (ADR 0001).
SSH is key-only (ADR 0002).

## Layout

- `ansible/`: configuration as code (`site.yml`, `inventory.ini`, `group_vars/`, `templates/`)
- `docs/adr/`: Architecture Decision Records, numbered `NNNN-title.md`
- `docs/runbooks/`: how-to / operations guides
- `docs/portfolio/`: write-ups with real (redacted) command output
- `docs/plans/`: ideas and implementation plans not done yet
- `docs/current-development.md`: what is temporary or under review, and how to undo it
- `hosts/<node>/`: per-node notes
- `services/<name>/`: one folder per service (code, compose file if any, README)
- `tailscale/`: tailnet access policy, redacted (real copy `*.private.hujson`, gitignored)
- `scripts/`: helper scripts

## How work is done here

1. **Decision → ADR.** Anything that chooses between options gets an ADR
   (status: Proposed → Accepted / Superseded). Update the ADR table in `README.md`.
2. **Procedure → runbook.** How to apply, verify, roll back, and recover.
3. **Result → portfolio write-up.** Before/after with real command output.
4. **Automate with Ansible** where possible, so a host can be rebuilt from the repo.
5. **Service added or removed → Services table** in `README.md`, in the same commit.

## Safety rules (changes to remote hosts)

- Changing SSH, firewall or network config: **keep an existing SSH session open**
  to every affected host until the new config is verified from a new session.
- Every change has a written **rollback** step before it is applied.
- Ansible: run `ansible-playbook site.yml --check --diff` first, then apply.
- Validate before reloading (e.g. `sudo sshd -t`, `nft -c -f`).
- Verify with a positive and a negative test (what must work, what must be refused).

## Public repo: redaction policy

Never commit:
- real public IPs / IPv6 prefixes → use `2001:db8::/32` or `203.0.113.x`
- real Tailscale IPs → use `100.64.0.x`; the tailnet name → `tailXXXXXX`
- private keys, tokens, full key fingerprints (truncate them)
- the real user list (`ansible/group_vars/all/users.yml`) and public keys (`ansible/keys/*.pub`)
- user or request identifiers from service logs

`gitleaks` runs as a pre-commit hook. Grep the diff for real addresses before committing.

## Git workflow

- No pull requests: work on a branch (or `main` for small doc changes), merge into
  `main` locally.
- Ask before pushing; show what will be published.
- **One topic per commit.** Split unrelated changes (e.g. a runbook fix, a new
  feature, new plans) into separate commits.
- **Short subjects:** `type: verb + what`, about 50 characters or less.
  Types: `docs:`, `feat:`, `fix:`, `chore:`.
  - Good: `feat: Ansible user management`, `docs: fix SSH runbook details`
  - Too vague: `docs: plans` (added? changed? removed?)
  - Too long: `docs: clarify name resolution and ~/.ssh/config in SSH runbook`
- Put details in the commit body, not the subject, when needed.
