#!/bin/bash
# Home-lab host firewall, iptables-legacy variant (ADR 0005). Managed in the repo.
# Loads /etc/lab-firewall/rules.v4 and rules.v6 into chain LAB-INPUT (mangle table)
# and hooks it in as the first rule of mangle INPUT. Touches nothing else.
#   start | reload : load the rules (atomic per table) and make sure the hook exists
#   stop           : remove the hook and the chain (back to no firewall of our own)
#   test           : check the rule files without loading them
set -euo pipefail
DIR=/etc/lab-firewall

hook() {  # $1 = iptables-legacy or ip6tables-legacy
    "/usr/sbin/$1" -t mangle -C INPUT -j LAB-INPUT 2>/dev/null \
        || "/usr/sbin/$1" -t mangle -I INPUT 1 -j LAB-INPUT
}

case "${1:-}" in
    start|reload)
        /usr/sbin/iptables-legacy-restore --noflush "$DIR/rules.v4"
        /usr/sbin/ip6tables-legacy-restore --noflush "$DIR/rules.v6"
        hook iptables-legacy
        hook ip6tables-legacy
        ;;
    stop)
        for ipt in iptables-legacy ip6tables-legacy; do
            while "/usr/sbin/$ipt" -t mangle -D INPUT -j LAB-INPUT 2>/dev/null; do :; done
            "/usr/sbin/$ipt" -t mangle -F LAB-INPUT 2>/dev/null || true
            "/usr/sbin/$ipt" -t mangle -X LAB-INPUT 2>/dev/null || true
        done
        ;;
    test)
        /usr/sbin/iptables-legacy-restore --test --noflush "$DIR/rules.v4"
        /usr/sbin/ip6tables-legacy-restore --test --noflush "$DIR/rules.v6"
        echo "rules OK"
        ;;
    *)
        echo "usage: $0 start|reload|stop|test" >&2
        exit 2
        ;;
esac
