# Joining the lab from a phone

For anyone invited to the lab who wants to use it from an **Android phone or
iPhone**. On a phone you can **check the connection and look at the lab's web
pages** (like the live view). There's no terminal (SSH) on a phone: for that,
use a computer ([joining the lab](joining-the-lab.md)).

Takes about 5 minutes. Before you start, the lab owner gives you an **invite to
the lab's network** (an email or a link from Tailscale).

Already joined on your computer? Skip 1 and sign in with the **same account** in 2.

---

## 1. Accept the invite

1. **Open the invite** from the lab owner (on the phone or on a computer).
2. Sign in with a Google, Microsoft, GitHub or Apple account. Use the
   **same account** every time you sign in to Tailscale later.
3. **Accept** the invite.

## 2. Install Tailscale and sign in

| Android | iPhone |
|---|---|
| Open the **Play Store**, search **Tailscale**, install it | Open the **App Store**, search **Tailscale**, install it |

1. Open the Tailscale app → **Get started** / **Log in**. Sign in with the
   account from 1.
2. The phone asks to allow a VPN:

   | Android | iPhone |
   |---|---|
   | "Connection request" → **OK** | "Would like to add VPN configurations" → **Allow**, then confirm with Face ID / code |

3. The switch at the top of the app is **on** (Connected). A small key or
   **VPN** icon appears in the status bar.

The VPN only carries traffic to the lab; the rest of your internet works as before.

## 3. Check that it works

In the Tailscale app, look at the list of devices. You should see:

| Name | What it is |
|---|---|
| `raspberrypi` | The lab's front door: web pages are reached through it |
| `nvidia-jetson-orin-nx` | AI / GPU computer |

Then open the phone's browser and go to:

```
https://lab.polcarboni.dev
```

**Expected:** the lab's home page. Tap **Live view**: one card per lab
computer, with numbers that change every second. The first visit can take a
few seconds.

> If both work, you're done. You can send the lab owner a screenshot of the
> device list and the live view page.

## 4. Good to know

- Tailscale must be **on** whenever you use the lab. You can leave it on all
  the time; it uses little battery.
- **New or lost phone?** Tell the lab owner, so the old device can be removed.
  On the new phone, repeat 2.
- **To leave**, tell the lab owner.

## If it doesn't work

| What you see | Likely cause | Fix |
|---|---|---|
| The lab's computers aren't in the list | Invite not accepted, or signed in with another account | Check 1; sign out and in with the right account |
| The page doesn't load ("site can't be reached") | Tailscale is off | Turn the switch on in the app, then reload |
| Still doesn't load with Tailscale on ("DNS_PROBE_FINISHED_NXDOMAIN" or similar) | The name isn't found through your network | Turn Tailscale off and on again; if it persists, tell the lab owner (the fix is on the lab's side) |
| A card says **offline** | That lab computer is off | Nothing to do on your side; tell the lab owner |
| An old bookmark `http://raspberrypi:8090` doesn't load | That address was closed (the pages are now only at `https://lab.polcarboni.dev`) | Use the new address |

---

_For the lab owner: how to give, check and remove access is in the
[access levels runbook](access-levels.md)._
