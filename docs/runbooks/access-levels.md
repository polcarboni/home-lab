# Runbook: give, check and remove access (owner)

How the lab owner gives someone a level of access, checks that it works and
takes it away again. The model is in
[ADR 0006](../adr/0006-access-levels.md). The newcomer's side is in
[joining the lab](joining-the-lab.md).

| Level | What the person gets | What the owner does |
|---|---|---|
| 1. Public | The public website `polcarboni.dev` | Nothing |
| 2. VPN | The lab site `lab.polcarboni.dev` (live view, graphs, users page) | Invite to the tailnet |
| 3. SSH | A shell on the Pi and the Jetson | Level 2 + a Linux account with Ansible |

---

## 1. Before you invite someone

| Check | Why |
|---|---|
| Is the person trusted, or a short-term visitor? | Every tailnet user can reach port 22 on the lab nodes (Linux decides who logs in). Kept this way for ease of use ([ADR 0007](../adr/0007-tailscale-access-policy.md)) |
| Visitor? Note the date to remove them | Visitors are removed from the tailnet after their test (section 5) |
| Do they need a shell, or just the web services? | Give level 3 only if they need a shell |
| Tailscale plan user limit | Check it in the admin console before inviting more people |

If the person is **not** trusted and would stay: first limit `:22` to SSH
users ([Tailscale policy runbook](tailscale-access-policy.md), section 6).

With the [Tailscale access policy](tailscale-access-policy.md) (applied 2026-11-21),
invited people see and reach only the Pi and the Jetson, not personal devices.

---

## 2. Give level 2 (VPN)

1. Open the Tailscale admin console → **Users** → **Invite users**.
2. Enter the person's email (or create an invite link) and send it.
3. Send them the guide: [joining the lab](joining-the-lab.md), Part 1.
4. When they say they're in, check that their device appears:

```bash
tailscale status
```

**Expected:** a new line with their device and their login (e.g. `anna@`).

### Check level 2

Windows users can run [`lab-check.cmd`](../../scripts/windows/lab-check.cmd)
and send you the report ([joining the lab](joining-the-lab.md), section 1.5;
[how to read it](../../scripts/windows/README.md); 📝 it doesn't check the lab
site yet). Or by hand:

| Test | From | Command | Expected |
|---|---|---|---|
| ✅ The VPN works | Their device | `tailscale ping raspberrypi` | `pong from raspberrypi …` |
| ❌ No shell without an account | Their device | `ssh anna@raspberrypi` | `Permission denied (publickey)` |
| ✅ Lab site | Their browser | `https://lab.polcarboni.dev` | The home page opens, no certificate warning; **Live view** shows live numbers |
| ❌ Personal devices hidden | Their device | `tailscale status` | Only the Pi and the Jetson (and their own devices) |

---

## 3. Give level 3 (SSH)

Only after level 2 works.

1. Ask the person for their **public** key (one line starting with
   `ssh-ed25519`). They create it with [joining the lab](joining-the-lab.md), Part 2.
2. Add the account with Ansible: [user management runbook, section 6](user-management.md#6-add-a-user)
   (key → `ansible/keys/<name>.pub`, entry with the role in `users.yml`,
   dry run, apply).
3. Tell them the account is ready and their user name.

### Check level 3

| Test | From | Command | Expected |
|---|---|---|---|
| ✅ Login works | Their device | `ssh anna@raspberrypi` | Prompt `anna@raspberrypi:~$` |
| ✅ Same on the Jetson | Their device | `ssh anna@nvidia-jetson-orin-nx` | Prompt on the Jetson |
| ❌ No sudo (member, guest) | Their session | `id` | Groups listed **without** `lab-admins` |
| ❌ No tunnels (guest) | Their device | `ssh -L 8080:localhost:80 anna@raspberrypi` | `channel … open failed: administratively prohibited` when used |

---

## 4. Check that the lab itself is not public

Do this after any change to the network. (The public website goes out through
the Cloudflare Tunnel, not through an open port: [website runbook](website.md).)

| Test | From | Command | Expected |
|---|---|---|---|
| ❌ Names don't resolve without the VPN | Laptop with Tailscale off (`sudo tailscale down`) | `ssh raspberrypi` | `Could not resolve hostname` |
| ❌ No SSH from the home Wi-Fi | Laptop on the home Wi-Fi, Tailscale off | `ssh polcarboni@<Pi's Wi-Fi address>` | Times out ([ADR 0005](../adr/0005-host-firewall-nftables.md)) |
| ✅ Back on the VPN | Laptop | `sudo tailscale up`, then `ssh raspberrypi` | Login works |

`sudo tailscale down` closes all your SSH sessions to the lab. That's expected.
`sudo tailscale up` brings the connection back.

---

## 5. Remove access

| To remove | Do this | Effect |
|---|---|---|
| Level 3 only (keep the VPN) | [User management, section 7](user-management.md#7-remove-a-user): `state: absent` → apply | Account and key gone on every node; web services still work |
| Levels 2 and 3 (leaves the lab) | Section 7 above, **then** admin console → **Users** → the person → **Remove user** | Their devices leave the tailnet; nothing in the lab is reachable any more |
| A lost device only | Admin console → **Machines** → the device → **Remove**; if it had an SSH key, remove that key (user management, section 6) | The person keeps access from their other devices |

### Check the removal

| Test | From | Expected |
|---|---|---|
| ❌ `ssh <name>@raspberrypi` | Their device | `Permission denied` (level 3 removed) or `Could not resolve hostname` (levels 2–3 removed) |
| ❌ Their device in `tailscale status` | Laptop | Not listed (levels 2–3 removed) |
