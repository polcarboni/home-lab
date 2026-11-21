# Windows lab check

[`lab-check.cmd`](lab-check.cmd): a check for **invited people on Windows**.
They double-click it; it tests their access to the lab and saves a report on
their Desktop, which they send back to the owner. No typing, no admin rights,
nothing is changed on their computer.

The person's steps are in [joining the lab](../../docs/runbooks/joining-the-lab.md),
section 1.5.

## What it checks

| Check | Expected for a VPN user (level 2) | Proves |
|---|---|---|
| Tailscale installed, connected | OK, logged in as their account | They joined the tailnet |
| Lab computers `raspberrypi`, `nvidia-jetson-orin-nx` | OK, visible and online | Invite + tags work |
| Other people's devices | OK, **none visible** | The access policy hides the owner's devices ([ADR 0007](../../docs/adr/0007-tailscale-access-policy.md)) |
| Name lookup | OK | MagicDNS works on their PC |
| Tailscale ping | OK, direct or relayed (DERP) | The path; relayed = works, but slower |
| SSH port 22 on both | OK, reachable | The policy allows `:22` for everyone |
| Web port 443 on the Pi | INFO until the web pages exist | Later: level 2 web access |
| SSH login | OK, **refused without an account** (or logged in, with one) | Linux decides who gets a shell |

Statuses: **OK** as expected, **CHECK** look at it, **FAIL** something's wrong,
**INFO** nothing to judge yet. The *Details* part of the report has the raw output
(`tailscale status`, `ping`, `netcheck`, `ssh`).

## Settings

At the top of the PowerShell part of the file:

| Setting | Default | Change when |
|---|---|---|
| `$SshUser` | `''` (no account) | The person has an SSH account: set their user name before sending them the file |
| `$LabNodes`, `$Gateway` | Pi and Jetson | Lab computers are renamed or added |

## How the person gets it

Send them this link (public gist, always the latest version):

<https://gist.githubusercontent.com/polcarboni/0d1a79fb03cd0c62b3dce2ac8bddc447/raw/lab-check.cmd>

The browser shows the text: they save it with **right-click on the link → Save
link as…**, or **Ctrl+S** on the page, keeping the name `lab-check.cmd`
(Edge: *Save as type* → **All files**, so it doesn't become `.txt`).
Don't attach the file: email services block `.cmd`, even inside a `.zip`.

After changing the script, update the gist (same link):

```bash
gh gist edit 0d1a79fb03cd0c62b3dce2ac8bddc447 scripts/windows/lab-check.cmd --filename lab-check.cmd
```

On first run, Windows may warn:

| Warning | What to click |
|---|---|
| Browser: "isn't commonly downloaded" | **⋯** → **Keep** |
| "Windows protected your PC" (SmartScreen) | **More info** → **Run anyway** |

## Privacy

The report contains the person's device names, Tailscale addresses and login.
**Never commit reports.** For a portfolio write-up, redact them (addresses →
`100.64.0.x`, tailnet → `tailXXXXXX`, logins and device names removed).
