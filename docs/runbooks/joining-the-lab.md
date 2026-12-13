# Joining the lab

For anyone who has been invited to the lab (friends, family, guests).
You don't need to be technical. Windows and Linux are both covered.

> **On a phone?** Use [joining the lab from a phone](joining-the-lab-phone.md)
> (check the connection and open the web pages; no SSH).

## What you can get

| Level | What you get | What you need |
|---|---|---|
| **1. Public** | The public website, [polcarboni.dev](https://polcarboni.dev) | Nothing |
| **2. VPN** | The lab site: live view of the lab's computers, graphs, users page | **Part 1** of this guide (about 5 minutes) |
| **3. SSH** | A terminal on the lab's computers | Part 1 **and** Part 2, only if the lab owner offered you an account |

Most people only need **Part 1**.

Before you start, the lab owner gives you:

- an **invite to the lab's network** (an email or a link from Tailscale)
- for SSH only: your **user name** on the lab (e.g. `anna`)

---

## Part 1: Join the VPN (Tailscale)

The lab can't be reached from the internet. The VPN (Tailscale) is the only
way in. It only carries traffic to the lab; the rest of your internet works as
before.

### 1.1 Accept the invite

1. **Open the invite** from the lab owner.
2. Sign in with a Google, Microsoft, GitHub or Apple account. Use the
   **same account** every time you sign in to Tailscale later.
3. **Accept** the invite.

### 1.2 Install Tailscale and sign in

**Windows**

1. Download Tailscale from <https://tailscale.com/download/windows> and install it.
2. A Tailscale icon appears near the clock (bottom right; it may be hidden
   under the small `^` arrow).
3. Click the icon → **Log in…**. A browser window opens: sign in with the
   account from 1.1.

**Linux**

Open a terminal and run, one at a time:

```bash
curl -fsSL https://tailscale.com/install.sh | sh
```

```bash
sudo tailscale up
```

`tailscale up` prints a link. Open it in a browser and sign in with the
account from 1.1. The terminal says `Success.` when you're connected.

### 1.3 Check that it works

| Windows | Linux |
|---|---|
| Click the Tailscale icon → **Network devices** | Run `tailscale status` |

You should see the lab's computers:

| Name | What it is |
|---|---|
| `raspberrypi` | The lab's front door: web pages are reached through it |
| `nvidia-jetson-orin-nx` | AI / GPU computer |

Then test the connection. Open **PowerShell** (Windows) or a terminal (Linux):

```
tailscale ping raspberrypi
```

**Expected:** a line like `pong from raspberrypi (…) via … in 25ms`.

### 1.4 Open the lab's web pages

Open your normal browser and go to:

```
https://lab.polcarboni.dev
```

**Expected:** the lab's home page. **Live view** shows one card per lab
computer, with numbers that change every second. The first visit can take a
few seconds.

> Tailscale must be **on** whenever you use the lab. You can leave it on all
> the time.

### 1.5 Send a check report to the lab owner (Windows)

This lets the lab owner see that everything works for you, without you typing
any commands.

1. Open the link the lab owner sends you. It downloads a **ZIP** file.
   If the browser warns "isn't commonly downloaded": **⋯** → **Keep**.
   Right-click the ZIP → **Extract All** → **Extract**.
2. Make sure Tailscale is **on**, then **double-click** `lab-check.cmd` in the
   extracted folder. If Windows stops it:
   - "Windows protected your PC" (*Windows ha protetto il PC*):
     **More info** → **Run anyway** (*Ulteriori informazioni* → *Esegui comunque*).
   - "Smart App Control blocked…" (*Controllo intelligente delle app*):
     **right-click** `lab-check.cmd` → **Run as administrator**
     (*Esegui come amministratore*) → **Yes**.
     Don't turn Smart App Control off: it can't be turned back on.
3. A black window shows the checks (about one minute). It doesn't change
   anything on your computer.
4. At the end a folder opens with the report selected: a file on your Desktop
   called `lab-check-<your computer>-<date>.txt`.
5. **Send that file** to the lab owner (email or chat), then press any key to
   close the window.

Some lines say **FAIL**? Send the file anyway: it shows the lab owner what to fix.

---

## Part 2: SSH access (only if you were offered an account)

You log in with an **SSH key**, not a password. A key comes in two halves:

| File | What it is | Share it? |
|---|---|---|
| `id_ed25519.pub` | **Public** key: like a lock you give to the lab | ✅ yes, send it to the lab owner |
| `id_ed25519` | **Private** key: the only key that opens that lock | ❌ **never**, it stays on your computer |

### 2.1 Open a terminal

| Windows | Linux |
|---|---|
| Start menu → type `PowerShell` → open **Windows PowerShell** | Open **Terminal** |

Check that SSH is installed:

```
ssh -V
```

**Expected:** something like `OpenSSH_9.5p1 …`.

If it's missing:

| Windows | Linux |
|---|---|
| Settings → System → Optional features → add **OpenSSH Client** | `sudo apt install openssh-client` (Debian/Ubuntu) |

### 2.2 Create the key

The command is the same on Windows and Linux:

```
ssh-keygen -t ed25519 -C "anna@laptop"
```

Replace `anna@laptop` with your name and device. It's only a label.

| It asks | What to do |
|---|---|
| `Enter file in which to save the key` | Press **Enter** (keeps the default) |
| `Enter passphrase` | Type a passphrase and press Enter. Nothing appears while you type; that's normal. It protects the key if your computer is ever lost |
| `Enter same passphrase again` | Type it again |

If it says the file **already exists**, you already have a key. Answer `n`
and use the existing one.

### 2.3 Send the public key to the lab owner

Show it on screen:

| Windows (PowerShell) | Linux |
|---|---|
| `type $env:USERPROFILE\.ssh\id_ed25519.pub` | `cat ~/.ssh/id_ed25519.pub` |

It's **one line** that starts with `ssh-ed25519 AAAA…` and ends with your label
(`anna@laptop`). Copy the whole line and send it to the lab owner (chat or
email are fine: a public key isn't secret).

**Never send the file without `.pub`.**

Then wait until the lab owner says your account is ready.

### 2.4 Connect

```
ssh anna@raspberrypi
```

Use **your** user name. If the short name doesn't work, use the full name the
Tailscale app shows next to the computer (like `raspberrypi.tailXXXXXX.ts.net`).

The first time, it asks:

```
The authenticity of host '…' can't be established.
ED25519 key fingerprint is SHA256:…
Are you sure you want to continue connecting (yes/no/[fingerprint])?
```

This is normal the first time. The lab owner can confirm the fingerprint if you
want to be sure. Type `yes`, then your **passphrase** from 2.2.

You're in when the prompt shows something like `anna@raspberrypi:~$`. Type
`exit` to leave. The same works for `nvidia-jetson-orin-nx`.

---

## If it doesn't work

| Message | Likely cause | Fix |
|---|---|---|
| `Could not resolve hostname` | Tailscale is off, or the name is wrong | Turn Tailscale on; try the full name from the app |
| `tailscale ping` gets no `pong` | That lab computer is offline | Check the Tailscale app; ask the lab owner |
| `Connection timed out` | That lab computer is offline, or you're not on the VPN | Turn Tailscale on; ask the lab owner |
| `Permission denied (publickey)` | No SSH account yet, wrong user name, or a different key | Check the user name; ask the lab owner if the key was added |
| `Enter passphrase` keeps failing | Wrong passphrase | If it's forgotten, make a new key (2.2) and send the new `.pub` |
| Windows: `ssh` is not recognized | OpenSSH Client not installed | See 2.1 |

## Good to know

- **Lost or new computer?** Tell the lab owner, so the old device and key can
  be removed. On the new computer, repeat Part 1 (and Part 2 with a new key).
- **Guest accounts** have an end date, can't use tunnels or port forwarding, and
  have limited CPU and memory.
- **To leave**, tell the lab owner. Your access is removed on every lab
  computer at once.

---

_For the lab owner: how to give, check and remove each level is in the
[access levels runbook](access-levels.md)._
