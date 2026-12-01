# ADR 0015: Website deployed from its private repository

- **Status:** Accepted (2026-12-01)
- **Date:** 2026-12-01

## Context

The website's content (pages, styles, scripts, the `/tube/` and `/translate/`
pages) moved on 2026-12-01 from this repo into its own **private** repository,
with its Git history. This repo will be published later; the website stays
private. The server side stays here: nginx and its security headers, the
Cloudflare Tunnel ([ADR 0011](0011-public-website-cloudflare-tunnel.md)), the
pol-tube and translate backends ([ADR 0012](0012-public-tube-page.md),
[ADR 0014](0014-public-translate-page.md)), and `ansible/website.yml`, which
builds the site (Eleventy) and copies it to the Pi.

Open question: **which version of the website does a deploy publish?** And
since the build runs on the laptop, which is the Ansible control node (SSH keys
to every host, sudo password typed there), **what may the website repo run
on it?**

## Decision

**A deploy publishes the last pushed version (`main` on GitHub), never the
local working copy.** Trying things out stays local, in the website repo's
own preview.

```
~/website (working copy) ──edit, preview, commit, push──▶ GitHub (private)
                                                              │ read-only deploy key
                                                              ▼
~/.cache/home-lab/website-deploy  ◀──── website.yml: fetch main, build, checks
            │ _site/, tools/tube/, tools/translate/
            ▼
Pi: /var/www/polcarboni.dev/, /srv/tube/public/, /srv/translate/public/
    /var/lib/website/deployed (commit id of what is live)
```

| Part | Choice |
|---|---|
| **Source** | `website_repo` at `website_version` (default `main`), fetched into a clean deploy folder on the laptop (`website_build_dir`); local changes there are thrown away |
| **Access** | A **read-only deploy key** for this one repository (`website_deploy_key`), not the owner's GitHub login: it can't push and can't read other repos |
| **What is live** | The deployed commit id is stored on the Pi (`/var/lib/website/deployed`, outside the web folder). The dry run lists the commits between it and the new version |
| **Unpushed work** | The playbook warns if the working copy (`website_src`) has uncommitted or unpushed changes: they won't go live |
| **Build** | `npm ci --ignore-scripts` (no package install scripts; versions pinned in `package-lock.json`), then Eleventy |
| **Links** | The deploy stops if the built files contain a symbolic link: the copy would follow it on the laptop and could publish a local file |
| **GitHub account** | Two-factor authentication on (requirement, not checked by Ansible) |

## Risks

| Risk | Measure here | Left over |
|---|---|---|
| Code from the repo runs on the laptop (`eleventy.config.js` is JavaScript) | Only pushed commits, listed before applying; one author | Full fix: build in isolation (container, other user) or in CI |
| Package install scripts | `--ignore-scripts`, pinned lock file | A compromised package's main code still runs during the build |
| Whoever can push to `main` decides the next deploy | 2FA, commit list in the dry run | Full fix: deploy only signed tags, checked by the playbook |
| Broad token on the laptop used for deploys | Read-only key for one repo | The owner's own login still exists for daily work |
| Local files published through a link | Symlink check before copying | - |
| Harmful script on the site for visitors | CSP: scripts only from the site itself | A script on the site is allowed by design |

## Alternatives considered

| Option | Why not |
|---|---|
| Deploy the local working copy (as on 2026-12-01) | Unfinished or uncommitted work can go live (it happened once); no way to tell which version is live |
| Build in CI (GitHub Actions), Pi pulls or CI pushes through Tailscale | More moving parts (tokens, a CI identity in the tailnet); good next step, see below |
| Cloudflare Pages / other hosting | The site stays self-hosted on the Pi ([ADR 0011](0011-public-website-cloudflare-tunnel.md)) |
| Owner's `gh` login for the clone | Can write to and read all repos; more than a deploy needs |

## Later

- **Versions:** deploy a chosen tag or commit (`website_version` already
  allows it), **release folders** on the Pi (`releases/<commit>/` + a
  `current` link) for atomic switches, instant rollback and no stale files.
- **Signed tags**, checked before building.
- **Build in CI**, deploy only the finished static files.

## Result (2026-12-01)

Deploy key: reads the website repo, refused for other repos and for pushing.
First deploy from GitHub: `6bdd842` live, recorded on the Pi, identical files
to the previous deploy (all site tasks `ok`); the unpushed commit was reported
and left out; the version file isn't public (`404`); a second dry run says
"same version as live". Runbook section 7.

## Consequences

- Publishing content: commit and **push** in the website repo, then run
  `website.yml` here. Unpushed work is never deployed (the playbook says so).
- The laptop needs the deploy key (`~/.ssh/website-deploy`, never committed)
  and GitHub's host key in `known_hosts`.
- `website_src` (`~/website`) is only used for the warning; deploys don't read it.
- `services/website/`, `services/tube/web/` and `services/translate-web/web/`
  were removed from this repo on 2026-12-01, **including from its history**
  (`git filter-repo --invert-paths`, all branches; backup bundle kept off the
  repo). Lab files and lab commits unchanged (compared with the backup);
  commits that changed both now hold only their lab part here, the website
  part is in the website repo.
- Runbook: [website](../runbooks/website.md), section "Deploy from the website repo".
