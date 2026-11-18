#!/usr/bin/env bash
# lab-inventory.sh — collect home-lab info for the project context file.
# Works on: Linux laptop (HP ProBook), NVIDIA Jetson (JetPack/L4T), Raspberry Pi 5.
# Read-only: it changes nothing on the system.
#
# Usage:
#   bash lab-inventory.sh > inventory-$(hostname).txt 2>&1
# Some sections need sudo (disk/hardware details); run with sudo for the fullest output.

section() { printf '\n===== %s =====\n' "$1"; }
have()    { command -v "$1" >/dev/null 2>&1; }

section "IDENTITY & OS"
hostnamectl 2>/dev/null || hostname
grep -E '^(PRETTY_NAME|VERSION_ID)=' /etc/os-release
uname -r -m
uptime -p

section "DEVICE MODEL"
# Arm boards (Pi, Jetson) expose the model in the device tree; x86 laptops use DMI.
if [ -r /proc/device-tree/model ]; then
  tr -d '\0' < /proc/device-tree/model; echo
else
  cat /sys/class/dmi/id/sys_vendor /sys/class/dmi/id/product_name /sys/class/dmi/id/product_version 2>/dev/null
fi

section "CPU"
lscpu | grep -E '^(Model name|Architecture|CPU\(s\)|Thread|Core|Socket|CPU max MHz)'

section "MEMORY"
free -h
swapon --show 2>/dev/null

section "STORAGE"
lsblk -o NAME,SIZE,TYPE,TRAN,FSTYPE,MOUNTPOINT,MODEL
df -hT -x tmpfs -x devtmpfs -x squashfs -x overlay 2>/dev/null

section "GPU / ACCELERATORS"
if have lspci; then lspci | grep -iE 'vga|3d|display' ; fi
have nvidia-smi && nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv

section "NETWORK INTERFACES"
ip -br link
ip -br addr
ip route | grep default

section "TAILSCALE"
if have tailscale; then
  tailscale version | head -1
  tailscale status          # peers on your tailnet (hostnames + 100.x IPs)
  tailscale debug prefs 2>/dev/null | grep -E '"(AdvertiseRoutes|ExitNodeID|AdvertiseTags|RunSSH|CorpDNS|ShieldsUp)"'
else
  echo "tailscale not installed"
fi

section "CONTAINERS & VIRTUALIZATION"
have docker  && { docker --version; docker ps --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}' 2>/dev/null; docker compose version 2>/dev/null; }
have podman  && { podman --version; podman ps 2>/dev/null; }
have k3s     && k3s --version | head -1
have kubectl && kubectl get nodes -o wide 2>/dev/null
have virsh   && virsh list --all 2>/dev/null
have pveversion && pveversion

section "RUNNING SERVICES (non-default)"
systemctl list-units --type=service --state=running --no-pager --no-legend \
  | awk '{print $1}' \
  | grep -vE '^(systemd-|dbus|getty|user@|polkit|udisks|accounts-daemon|rtkit|upower|wpa_supplicant|ModemManager|cron|rsyslog|snapd|serial-getty|NetworkManager|avahi|bluetooth|colord|cups|gdm|lightdm|packagekit|switcheroo|thermald|power-profiles|kerneloops|whoopsie|unattended)'

section "LISTENING PORTS"
ss -tulpn 2>/dev/null | awk 'NR==1 || /LISTEN/'

# ---------- Device-specific ----------

if [ -f /etc/nv_tegra_release ]; then
  section "JETSON"
  cat /etc/nv_tegra_release
  dpkg-query -W -f='nvidia-jetpack ${Version}\n' nvidia-jetpack 2>/dev/null || echo "nvidia-jetpack meta-package not installed"
  [ -x /usr/local/cuda/bin/nvcc ] && /usr/local/cuda/bin/nvcc --version | tail -1
  dpkg-query -W -f='${Package} ${Version}\n' 'libcudnn*' 'tensorrt' 'nvidia-container-toolkit' 2>/dev/null
  have nvpmodel && sudo nvpmodel -q 2>/dev/null          # current power mode (e.g. 25W / MAXN)
  have tegrastats && timeout 3 tegrastats --interval 1000 | head -2
  have jetson_release && jetson_release                 # from jtop, if installed
  have ollama && ollama list
fi

if [ -r /proc/device-tree/model ] && grep -qa "Raspberry Pi" /proc/device-tree/model; then
  section "RASPBERRY PI"
  have vcgencmd && { vcgencmd measure_temp; vcgencmd get_throttled; vcgencmd version | head -1; }
  have rpi-eeprom-update && sudo rpi-eeprom-update 2>/dev/null | head -3
  echo "Boot device: $(findmnt -n -o SOURCE /)"
  lsusb 2>/dev/null
fi

if [ -r /sys/class/dmi/id/sys_vendor ] && grep -qi hp /sys/class/dmi/id/sys_vendor; then
  section "LAPTOP"
  ls /sys/class/power_supply/ 2>/dev/null
  cat /sys/class/power_supply/BAT*/capacity 2>/dev/null | sed 's/^/Battery %: /'
  cat /sys/class/power_supply/BAT*/energy_full /sys/class/power_supply/BAT*/energy_full_design 2>/dev/null \
    | paste -sd' ' | awk '{ if ($2) printf "Battery health: %.0f%%\n", $1/$2*100 }'
  have sensors && sensors 2>/dev/null | grep -iE 'package|core 0|fan'
fi

section "DONE"
echo "Review before sharing: remove anything you consider private."
