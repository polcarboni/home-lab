# Portfolio write-ups

Case studies from building the lab. Each one covers the problem, what I did, real
command output from both sides, and the result.

| # | Write-up | Topics |
|---|---|---|
| 01 | [From password to key-only SSH on the Raspberry Pi](01-ssh-password-to-key.md) | OpenSSH, Ed25519, sshd hardening, Tailscale |
| 02 | [Users and groups as code: Ansible across the Pi and the Jetson](02-users-groups-ansible.md) | Ansible, Linux groups, sshd `AllowGroups`, sudoers, systemd slices |
| 03 | [Testing the access policy as a visitor: "hidden" wasn't hidden](03-tailscale-visitor-test.md) | Tailscale grants and policy tests, peer visibility, Windows SmartScreen / Smart App Control |
| 04 | [Why `loginctl` failed inside a systemd sandbox](04-live-view-users-sandbox.md) | systemd sandboxing, `DynamicUser`, D-Bus, `systemd-run`, narrowing down a cause |
| 05 | [A VPN-only HTTPS site for the lab: lab.polcarboni.dev](05-lab-site.md) | Caddy, Let's Encrypt DNS-01, Cloudflare API token, nftables, browser caching, split DNS |
| 06 | [Allowing WebAssembly on one page, not the whole site](06-csp-webassembly.md) | Content Security Policy, `wasm-unsafe-eval`, nginx `add_header` inheritance, Jinja macros |
| 07 | [Account changes from a web page, without giving the page root](07-account-change-requests.md) | Request / review / apply, Ansible, systemd slice limits, YAML line edits |
