# Windows lab check

[`lab-check.cmd`](lab-check.cmd): a check for **invited people on Windows**.
They double-click it; it tests their access to the lab and saves a report on
their Desktop, which they send back to the owner. No typing, nothing is changed
on their computer. Admin rights are only needed if Smart App Control blocks it
(see below).

Tested 2026-11-22 on Windows 11 Pro (a visitor's PC): 13 OK.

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
| Web port 443 on the Pi | OK, reachable (the lab site, since 2026-12-02) | Level 2 web access. 📝 The script still calls a closed port "expected" and doesn't open the lab site page itself |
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

Send them the **ZIP link** (public gist, always the latest version). The
browser downloads it directly: no save dialog, nothing to rename.

<https://gist.github.com/polcarboni/0d1a79fb03cd0c62b3dce2ac8bddc447/archive/HEAD.zip>

They right-click the ZIP → **Extract All**, then open `lab-check.cmd` in the
extracted folder.

The plain-text link also works, but saving it is error-prone:

<https://gist.githubusercontent.com/polcarboni/0d1a79fb03cd0c62b3dce2ac8bddc447/raw/lab-check.cmd>

GitHub serves it as plain text, so Windows may save it as `lab-check.cmd.txt`
**even with "All files" selected** (seen 2026-11-22, Edge). Windows hides the
extension, so the file *looks* right but opens in Notepad. Fixes: type the
name **with quotes**, `"lab-check.cmd"`, in the save dialog, or show extensions
(Explorer: **View → Show → File name extensions**) and rename it.
Don't attach the file: email services block `.cmd`, even inside a `.zip`.

After changing the script, update the gist (same link):

```bash
gh gist edit 0d1a79fb03cd0c62b3dce2ac8bddc447 scripts/windows/lab-check.cmd --filename lab-check.cmd
```

On first run, Windows may warn or block (Italian labels in brackets):

| Warning | What to click |
|---|---|
| Browser: "isn't commonly downloaded" | **⋯** → **Keep** |
| "Windows protected your PC" (SmartScreen) [*Windows ha protetto il PC*] | **More info** → **Run anyway** [*Ulteriori informazioni* → *Esegui comunque*] |
| "Open File - Security Warning" [*Apri file - Avviso di sicurezza*] | **Run** [*Esegui*] |
| **Smart App Control** blocked it [*Controllo intelligente delle app*] (Windows 11) | No "Run anyway" button. **Right-click** `lab-check.cmd` → **Run as administrator** [*Esegui come amministratore*] → **Yes** |

Smart App Control: tested 2026-11-22 on a visitor's Windows 11 PC,
where *Run as administrator* worked. The person must click **Yes** on the
admin prompt, so this needs an account with admin rights. If the prompt asks
for another account's password instead, the report is saved on *that*
account's Desktop.
**Never tell people to turn Smart App Control off:** on Windows 11 it can't
be turned back on without reinstalling Windows.

## Privacy

The report contains the person's device names, Tailscale addresses and login.
**Never commit reports.** For a portfolio write-up, redact them (addresses →
`100.64.0.x`, tailnet → `tailXXXXXX`, logins and device names removed).
