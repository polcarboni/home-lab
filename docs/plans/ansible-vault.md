# Plan: Ansible Vault for the sudo password (and other secrets)

Status: idea, not started. Needs an ADR before any change.

## Goal

Run playbooks **without `-K`**, so a deploy can also be started from the phone
through a Claude Code session running on the laptop. Today every run needs the
sudo password typed at the laptop (sudo asks for it on the Pi and the Jetson
since 2026-11-19).

## How it would work

- Nothing changes on the nodes: `sudo` still asks for a password. Ansible
  sends it automatically instead of me typing it after `-K`.
- **Secret 1, the sudo password:** the variable `ansible_become_password`, in
  `ansible/group_vars/all/vault.yml`, encrypted with `ansible-vault` (AES-256).
  Ansible decrypts it in memory at run time; the plain text is never on disk.
- **Secret 2, the vault password** (the key for secret 1). Where to keep it:

  | Option | Prompt? | Notes |
  |---|---|---|
  | `--ask-vault-pass` | every run | no better than `-K` |
  | file `~/.ansible/vault-pass` (mode 600) | none | plain text on disk (weakest) |
  | **laptop keyring** (GNOME Keyring) via a small `vault_password_file` script (`secret-tool lookup ...`) | none | encrypted on disk, unlocked by the desktop login. **Preferred.** |

- Works only on the laptop: the encrypted file, the vault key and the SSH key
  to the nodes are all there. From the phone only through a session running on
  the laptop.

## Conditions to use it from the phone

- Laptop on and not asleep.
- Logged into the laptop desktop after the last reboot (unlocks the keyring).
- Claude Code session (Remote Control) running on the laptop.
- Tailscale up on the laptop.

## Trade-off (the real decision)

- Today: root on a node needs the laptop **and** me (the password).
- With the vault: root needs only the **logged-in laptop**. Anything running as
  my user (a bad package, malware, an AI agent) can get root on the Pi **and**
  the Jetson, e.g. `ansible raspberrypi -b -m shell -a "<command>"`.
- Manual `ssh` + `sudo` on a node still asks for the password.

Vault itself is the standard Ansible tool for secrets and good practice; the
choice is whether unattended root is acceptable.

## Do it well

1. Vault key in the keyring, not in a file.
2. Long random vault password (30+ characters).
3. Ideally a **different sudo password per node**, so one leak doesn't open both.
4. Committing the encrypted `vault.yml` is common practice with a strong vault
   password; keeping it gitignored is a bit more careful (public repo: offline
   guessing is possible). Decide in the ADR.
5. Also move `ansible/secrets/cloudflared-token` (plain text today) into the vault.

## Lower-risk alternative (for website edits only)

Deploy the site files **without sudo**: a `deploy` group owns
`/var/www/<website_domain>/`, and a small `website-content.yml` copies the
files without `become`. A compromised laptop could then change only the
website, not get root. Full playbook runs keep `-K`.

## Steps (when started)

1. ADR: vault vs content deploy without sudo; where the key lives; commit or not.
2. Create the vault and the keyring script; set `vault_password_file` in `ansible.cfg`.
3. Dry run without `-K`: `ansible-playbook website.yml --check --diff`.
4. Positive test: the playbook runs with no prompt. Negative test: with the
   keyring locked (or the script failing) the run stops; manual `sudo` on a
   node still asks for the password.
5. Rollback: remove `vault_password_file` from `ansible.cfg` and go back to `-K`.
6. Runbook and portfolio write-up.

## Related idea (not decided)

Website preview from the phone: `tailscale serve --bg 8081` on the laptop
shares the local preview with my tailnet only (not the internet; no funnel,
ADR 0001). The live policy lets only my own devices reach the laptop.
Rollback: `tailscale serve reset`. Needs a short ADR too.
