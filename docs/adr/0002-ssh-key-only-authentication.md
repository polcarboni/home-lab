# ADR 0002: Key-only SSH authentication

- **Status:** Accepted (implemented on the Raspberry Pi 5 and Jetson Orin NX).
  Partly superseded: `AllowUsers` by `AllowGroups ssh-users`
  ([ADR 0003](0003-central-user-management-ansible.md)); SSH from the LAN by
  SSH through Tailscale only ([ADR 0005](0005-host-firewall-nftables.md)).
- **Date:** 2026-11-18

## Context

The lab nodes run OpenSSH and, out of the box, accept password logins. On the
Raspberry Pi 5 (Debian 13, OpenSSH 10.0p2), the effective config (`sshd -T`) was:

```
passwordauthentication yes        # set by /etc/ssh/sshd_config.d/50-cloud-init.conf
permitrootlogin without-password
listenaddress 0.0.0.0:22 / [::]:22
(no AllowUsers)
```

and `authorized_keys` was empty, with a backup holding two orphaned keys whose
private halves no longer existed. Every login used a password.

Remote access goes over Tailscale ([ADR 0001](0001-tailscale-for-remote-access.md)),
but sshd listens on all interfaces, so it is also reachable from any device on
the home LAN (IPv4 and IPv6). Any device that can reach port 22 could try to
guess passwords. The Pi has a globally routable IPv6 address. A test from outside
(2026-11-18, with a positive control) showed that the router drops inbound IPv6,
so port 22 is not reachable from the internet. That protection depends on the
router's settings, though, not on the Pi.

## Decision

SSH on lab nodes uses **public-key authentication only**:

- One **Ed25519** key per client machine, protected with a passphrase and cached
  in the desktop's ssh-agent. Keys are never copied between machines.
- Hardening goes in a drop-in, `/etc/ssh/sshd_config.d/10-hardening.conf`:
  `PasswordAuthentication no`, `KbdInteractiveAuthentication no`,
  `PermitRootLogin no`, `AllowUsers polcarboni`.
  The `10-` prefix is deliberate: sshd keeps the first value it reads, so this
  file overrides vendor/cloud-init drop-ins such as `50-cloud-init.conf`.
- Every key in `authorized_keys` must appear in the runbook's
  [authorised-keys table](../runbooks/ssh-access.md#authorised-client-keys).
- sshd keeps listening on all interfaces, so `ssh polcarboni@raspberrypi` works
  both over the LAN and over Tailscale. No client-side config is required.
  *Since 2026-11-20 the firewall allows SSH only through Tailscale (ADR 0005).*

Procedure: [SSH access runbook](../runbooks/ssh-access.md).
Implementation record: [portfolio write-up 01](../portfolio/01-ssh-password-to-key.md).

## Alternatives considered

| Option | Why not (for now) |
|---|---|
| Keep passwords, add fail2ban | Slows down guessing but doesn't remove it; one more daemon to maintain. Keys remove the attack instead of rate-limiting it. |
| Keys + passwords both allowed | Security is only as strong as the weakest method. |
| Bind sshd to the Tailscale interface only | Stronger, but a Tailscale outage at home would mean no SSH without a physical console. Revisit once ACLs and a recovery path are in place. |
| Tailscale SSH (identity via tailnet, no OpenSSH keys) | Attractive, but it ties the only way in to the Tailscale control plane, and the setup must still work over the LAN. Kept as a follow-up from ADR 0001. |
| RSA / ECDSA keys | Ed25519 is shorter, faster and the current OpenSSH default; nothing in the lab needs RSA. |
| SSH certificates (own CA) | Better for many hosts and users; overkill for one admin and three nodes. |
| Hardware keys (`ed25519-sk`, FIDO2) | Best protection for the private key; no hardware token yet. Possible upgrade. |

## Consequences

**Positive**

- Password guessing and credential stuffing over SSH are no longer possible:
  the server only offers `publickey`.
- No root logins; admin work goes through `sudo` and is logged.
- Each login is tied to a specific client key fingerprint in the journal
  (`Accepted publickey … SHA256:…`), so access is traceable and keys can be
  revoked one by one.
- The workflow is unchanged: `ssh polcarboni@raspberrypi`, with the passphrase
  typed once per desktop session.

**Negative / accepted risks**

- **Lockout risk:** losing every authorised key means console or offline
  recovery (see the runbook, "Locked out: recovery").
- Adding a new client needs an already-authorised machine, because
  `ssh-copy-id` no longer works with passwords off.
- `AllowUsers` must be updated for each new SSH account. *Solved by ADR 0003
  (`AllowGroups ssh-users`).*
- sshd is still reachable from every device on the home LAN, and its
  isolation from the internet relies on the router's IPv6 firewall
  (verified 2026-11-18). That's acceptable with key-only auth, but a router
  or ISP change could expose it, so re-check with runbook section 8.
  *Solved by ADR 0005: SSH is accepted only through Tailscale.*

**Follow-ups**

- ✅ Apply the same drop-in to the Jetson Orin NX: done 2026-11-18.
- ✅ Tailscale ACLs for port 22: decided in [ADR 0007](0007-tailscale-access-policy.md):
  port 22 is open to the tailnet, and Linux accounts and keys decide who logs in.
- ✅ Tailscale-only access or Tailscale SSH: the firewall accepts SSH only through
  Tailscale (ADR 0005); Tailscale SSH is not used (ADR 0007).
- Dropped (2026-12-13): a FIDO2 (`ed25519-sk`) hardware key.
