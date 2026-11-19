# Joining the lab: connect in 2 steps

For anyone who has been given access to the lab (friends, family, guests).
It takes about 10 minutes, and you don't need to be technical.

| Step | What | Why |
|---|---|---|
| 1 | Join the **VPN** (Tailscale) | The lab isn't reachable from the internet. The VPN is the only way in |
| 2 | Create an **SSH key** and send the public half to the lab owner | It's your personal "key" to log in. There are no passwords |

Before you start, the lab owner gives you:

- a **Tailscale invite link**
- your **user name** on the lab (e.g. `anna`)

---

## Step 1: Join the VPN (Tailscale)

### 1.1 Install Tailscale

| Your computer | How |
|---|---|
| Windows / macOS | Download it from <https://tailscale.com/download> and install it |
| Linux | `curl -fsSL https://tailscale.com/install.sh \| sh` |

### 1.2 Sign in and accept the invite

1. **Open the invite link** from the lab owner.
2. Sign in with a Google, Microsoft, GitHub or Apple account. This creates your
   own free Tailscale account.
3. **Accept** the invite. The lab's computers now appear in your Tailscale app.

On Linux, start Tailscale and sign in once with:

```bash
sudo tailscale up
```

### 1.3 Check that it works

Open the Tailscale app (or run `tailscale status` in a terminal). You should
see the lab's computers, e.g.:

| Name | What it is |
|---|---|
| `raspberrypi` | Raspberry Pi: always on |
| `nvidia-jetson-orin-nx` | Jetson: AI / GPU work |

Next to each name, the app shows a **full name** like
`raspberrypi.tailXXXXXX.ts.net` and an address starting with `100.`. You'll use
the full name in Step 2. Click the name to copy it.

> Tailscale must be **on** whenever you want to connect. You can leave it on;
> it only carries traffic to the lab.

---

## Step 2: Create an SSH key and connect

An SSH key comes in two halves:

| File | What it is | Share it? |
|---|---|---|
| `id_ed25519.pub` | **Public** key: like a lock you give to the lab | ✅ yes, send it to the lab owner |
| `id_ed25519` | **Private** key: the only key that opens that lock | ❌ **never**, it stays on your computer |

### 2.1 Create the key

Open a terminal: **PowerShell** on Windows, **Terminal** on macOS and Linux.
The command is the same everywhere:

```bash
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

### 2.2 Send the public key to the lab owner

Show it on screen:

| Windows (PowerShell) | macOS / Linux |
|---|---|
| `type $env:USERPROFILE\.ssh\id_ed25519.pub` | `cat ~/.ssh/id_ed25519.pub` |

It's **one line** that starts with `ssh-ed25519 AAAA…`. Copy the whole line and
send it to the lab owner (chat or email are fine: a public key isn't secret).

**Only send the line that ends in your label** (`anna@laptop`). Never send the
file without `.pub`.

Then wait until the lab owner says your account is ready.

### 2.3 Connect

```bash
ssh anna@raspberrypi.tailXXXXXX.ts.net
```

Use **your** user name and the **full name** from Step 1.3.

The first time, it asks:

```
The authenticity of host '…' can't be established.
ED25519 key fingerprint is SHA256:…
Are you sure you want to continue connecting (yes/no/[fingerprint])?
```

This is normal the first time. The lab owner can confirm the fingerprint if you
want to be sure. Type `yes`, then your **passphrase** from 2.1.

You're in when the prompt shows something like `anna@raspberrypi:~$`. Type
`exit` to leave.

---

## If it doesn't work

| Message | Likely cause | Fix |
|---|---|---|
| `Could not resolve hostname` | Tailscale is off, or the name is wrong | Turn Tailscale on; copy the full name from the app |
| `Connection timed out` | That lab computer is offline or not shared with you | Check the Tailscale app; ask the lab owner |
| `Permission denied (publickey)` | Account not ready yet, wrong user name, or a different key | Check the user name; ask the lab owner if the key was added |
| `Enter passphrase` keeps failing | Wrong passphrase | If it's forgotten, make a new key (2.1) and send the new `.pub` |

## Good to know

- **Lost or new computer?** Make a new key on the new computer and send the new
  `.pub`. Tell the lab owner, so the old key can be removed.
- **Guest accounts** have an end date, can't use tunnels or port forwarding, and
  have limited CPU and memory.
- To leave, tell the lab owner. Your account and key are removed on every lab
  computer at once.

---

_For the lab owner: how to add the person is in the
[user management runbook](user-management.md#6-add-a-user) (key →
`ansible/keys/<name>.pub`, entry in `users.yml`, apply)._
