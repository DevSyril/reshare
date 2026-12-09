#!/usr/bin/env bash
# connectiy.sh - Partage de connexion internet WiFi sous Linux (style Connectify)
#
# Reshare une connexion WiFi existante sur la MEME carte (concurrence AP+STA)
# Necessite un chipset qui supporte AP+STA simultane (Intel, ath10k, mt76...).
#
# Usage (en sudo) :
#   ./connectiy.sh check    verifie le materiel et les outils
#   ./connectiy.sh start    demarre le point d'acces
#   ./connectiy.sh stop     arrete et nettoie tout
#   ./connectiy.sh status   etat actuel

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

CONFIG_FILE="${CONNECTIY_CONF:-}"
if [ "${1:-}" = "-c" ]; then
    [ -n "${2:-}" ] || { echo "Erreur : l'option -c attend un chemin de configuration." >&2; exit 1; }
    CONFIG_FILE="$2"
    shift 2
fi

if [ -n "$CONFIG_FILE" ]; then
    if [ ! -f "$CONFIG_FILE" ]; then
        echo "Erreur : fichier de configuration $CONFIG_FILE introuvable." >&2
        exit 1
    fi
else
    for f in "$SCRIPT_DIR/connectiy.conf" /etc/connectiy.conf; do
        if [ -f "$f" ]; then CONFIG_FILE="$f"; break; fi
    done
fi

if [ -z "$CONFIG_FILE" ]; then
    echo "Erreur : fichier de configuration connectiy.conf introuvable (cherche dans $SCRIPT_DIR et /etc)." >&2
    exit 1
fi

# shellcheck disable=SC1090
. "$CONFIG_FILE"

RUN_DIR="${CONNECTIY_RUN_DIR:-/run/connectiy}"
HOSTAPD_CONF="$RUN_DIR/hostapd.conf"
DNSMASQ_CONF="$RUN_DIR/dnsmasq.conf"
STATE_FILE="$RUN_DIR/state"

RED='\033[1;31m'; GREEN='\033[1;32m'; YELLOW='\033[1;33m'; NC='\033[0m'

die() { echo -e "${RED}Erreur : $*${NC}" >&2; exit 1; }
warn() { echo -e "${YELLOW}Attention : $*${NC}" >&2; }
ok()   { echo -e "${GREEN}$*${NC}"; }

require_root() {
    [ "$(id -u)" -eq 0 ] || die "Il faut lancer ce script en sudo."
}

need_cmds() {
    local missing=0 c
    for c in "$@"; do
        if ! command -v "$c" >/dev/null 2>&1; then
            echo "Outils manquant : $c" >&2
            missing=1
        fi
    done
    [ "$missing" -eq 0 ] || die "Installez les dependances : sudo apt install hostapd dnsmasq iw iptables"
}

detect_wan() {
    if [ "$WAN_INTERFACE" != "auto" ]; then
        echo "$WAN_INTERFACE"
        return 0
    fi
    local wan
    wan="$(ip route show default 2>/dev/null | sed -n 's/.*dev \([^ ]*\).*/\1/p' | head -n1)"
    if [ -n "$wan" ]; then
        echo "$wan"
        return 0
    fi
    return 1
}

iface_exists() { [ -d "/sys/class/net/$1" ]; }

phy_of() { basename "$(readlink -f "/sys/class/net/$1/phy80211")"; }

# Retourne "<canal> <freq MHz>" de l'interface STA (ex: "6 2437")
sta_channel() {
    iw dev "$1" info 2>/dev/null | sed -n 's/.*channel \([0-9]*\) (\([0-9]*\) MHz).*/\1 \2/p' | head -n1
}

# Test concret du support AP+STA : creation d'une interface virtuelle AP.
# NB: iw exige le type "__ap" (le type "ap" est bloque volontairement par iw).
probe_ap_sta() {
    local phy="$1" probe="connectiy_probe" out
    out="$(iw phy "$phy" interface add "$probe" type __ap 2>&1)"
    if [ $? -eq 0 ]; then
        iw dev "$probe" del >/dev/null 2>&1
        return 0
    fi
    echo "$out" | tr -d '\n'
    return 1
}

# MAC de l'interface AP : derivee de celle du WAN, bit "localement administree"
# positionne, pour ne pas entrer en conflit avec l'interface STA.
ap_mac_for() {
    local base first rest last mac
    base="$(cat "/sys/class/net/$1/address")"
    first=$(( 0x${base%%:*} | 0x02 ))
    rest="${base#*:}"
    mac="$(printf '%02x' "$first"):$rest"
    if [ "$mac" = "$base" ]; then
        last=$(( 0x${base##*:} ^ 0x01 ))
        mac="${base%:*}:$(printf '%02x' "$last")"
    fi
    echo "$mac"
}

# Regles pare-feu : NAT + autorisation du relais (necessaire si la politique
# FORWARD est DROP, ce que fait Docker). Specs identiques pour ajout/suppression.
# Avec "all" en 2e argument, inclut aussi les regles optionnelles (pour la
# suppression, quel que soit le reglage actuel de la config).
fw_rules() {
    local wan="$1"
    if [ "${FIX_TTL:-no}" = "yes" ] || [ "${2:-}" = "all" ]; then
        # Le routeur amont envoie des paquets avec TTL=1 : on le remet a 64
        # avant le relais, sinon le noyau les jette au lieu de les transmettre.
        echo "mangle PREROUTING -i $wan -m comment --comment connectiy -j TTL --ttl-set 64"
    fi
    printf '%s\n' \
        "nat POSTROUTING -o $wan -m comment --comment connectiy -j MASQUERADE" \
        "filter FORWARD -i $AP_INTERFACE -o $wan -m comment --comment connectiy -j ACCEPT" \
        "filter FORWARD -i $wan -o $AP_INTERFACE -m conntrack --ctstate RELATED,ESTABLISHED -m comment --comment connectiy -j ACCEPT"
}

fw_add() {
    local table chain spec
    while read -r table chain spec; do
        # shellcheck disable=SC2086
        iptables -t "$table" -C "$chain" $spec 2>/dev/null && continue
        if [ "$chain" = "FORWARD" ]; then
            # shellcheck disable=SC2086
            iptables -t "$table" -I "$chain" 1 $spec || return 1
        else
            # shellcheck disable=SC2086
            iptables -t "$table" -A "$chain" $spec || return 1
        fi
    done < <(fw_rules "$1")
}

fw_del() {
    local table chain spec removed=0
    while read -r table chain spec; do
        # shellcheck disable=SC2086
        while iptables -t "$table" -D "$chain" $spec 2>/dev/null; do removed=1; done
    done < <(fw_rules "$1" all)
    [ "$removed" -eq 1 ]
}

build_hostapd_conf() {
    local hw_mode="$1" chan="$2"
    {
        echo "interface=$AP_INTERFACE"
        echo "driver=nl80211"
        echo "ssid=$SSID"
        echo "hw_mode=$hw_mode"
        echo "channel=$chan"
        echo "ieee80211n=1"
        [ "$hw_mode" = "a" ] && echo "ieee80211ac=1"
        echo "wpa=2"
        echo "wpa_passphrase=$WPA_PASSPHRASE"
        echo "wpa_key_mgmt=WPA-PSK"
        echo "rsn_pairwise=CCMP"
        echo "auth_algs=1"
        echo "wmm_enabled=1"
    } > "$HOSTAPD_CONF"
}

build_dnsmasq_conf() {
    {
        echo "interface=$AP_INTERFACE"
        echo "bind-interfaces"
        echo "dhcp-leasefile=$RUN_DIR/leases"
        echo "dhcp-range=$DHCP_START,$DHCP_END,$DHCP_LEASE"
        echo "dhcp-option=3,$AP_IP"
        echo "dhcp-option=6,$DNS_SERVERS"
        echo "no-resolv"
        echo "$DNS_SERVERS" | tr ',' '\n' | sed 's/^/server=/'
    } > "$DNSMASQ_CONF"
}

cmd_check() {
    require_root
    echo "== Verification materiel =="
    need_cmds iw hostapd dnsmasq iptables ip

    local wan phy
    wan="$(detect_wan)" || die "Aucune route par defaut : la machine est-elle connectee a internet ?"
    echo "Interface internet (WAN) : $wan"
    if ! iface_exists "$wan"; then
        die "L'interface '$wan' n'existe pas. Corrigez WAN_INTERFACE dans $CONFIG_FILE."
    fi

    phy="$(phy_of "$wan")"
    echo "Prise radio (phy)          : $phy"
    local ch
    ch="$(sta_channel "$wan")"
    if [ -n "$ch" ]; then
        echo "Canal actuel de la liaison : ${ch%% *} (${ch##* } MHz)"
    fi

    if probe_ap_sta "$phy"; then
        ok "Concurrence AP+STA          : SUPPORTEE (reshare possible sur cette carte)"
    else
        warn "Concurrence AP+STA          : NON SUPPORTEE - ce chipset ne peut pas reshare sa propre connexion WiFi."
        exit 1
    fi

    ok "Outils requis               : presents"
    echo "== Ok, pret. Lancez : sudo ./connectiy.sh start =="
}

cmd_start() {
    require_root
    need_cmds iw hostapd dnsmasq iptables ip

    if [ -f "$STATE_FILE" ]; then
        die "Le point d'acces semble deja actif (fichier $STATE_FILE present). Arretez d'abord : ./connectiy.sh stop"
    fi

    local wan phy
    wan="$(detect_wan)" || die "Aucune route par defaut : la machine est-elle connectee a internet ?"
    if [ "$wan" = "$AP_INTERFACE" ]; then
        die "WAN_INTERFACE et AP_INTERFACE ne peuvent pas etre identiques."
    fi
    if ! iface_exists "$wan"; then
        die "L'interface WAN '$wan' n'existe pas."
    fi
    phy="$(phy_of "$wan")"
    echo "Interface internet : $wan (phy $phy)"

    # 1) Interface virtuelle du point d'acces
    local created=0
    if iface_exists "$AP_INTERFACE"; then
        warn "L'interface '$AP_INTERFACE' existait deja, elle est reutilisee."
    else
        if ! iw phy "$phy" interface add "$AP_INTERFACE" type __ap >/dev/null 2>&1; then
            die "Echec de la creation de l'interface AP sur $phy. Chipset sans support AP+STA simultane ? Voir : ./connectiy.sh check"
        fi
        created=1
    fi

    # Nettoyage automatique en cas d'erreur en cours de route
    local cleanup_done=0 fwd_old
    fwd_old="$(cat /proc/sys/net/ipv4/ip_forward)"
    cleanup() {
        [ "$cleanup_done" -eq 1 ] && return
        cleanup_done=1
        [ -f "$RUN_DIR/hostapd.pid" ] && kill "$(cat "$RUN_DIR/hostapd.pid")" 2>/dev/null
        [ -f "$RUN_DIR/dnsmasq.pid" ] && kill "$(cat "$RUN_DIR/dnsmasq.pid")" 2>/dev/null
        fw_del "$wan"
        sysctl -q -w "net.ipv4.ip_forward=$fwd_old"
        [ "$created" -eq 1 ] && ip link del "$AP_INTERFACE" 2>/dev/null
        rm -rf "$RUN_DIR"
    }
    trap cleanup EXIT

    # 2) Ne laisse pas NetworkManager s'occuper de l'interface AP
    if command -v nmcli >/dev/null 2>&1; then
        nmcli device set "$AP_INTERFACE" managed no >/dev/null 2>&1 || true
    fi

    # 3) Canal / mode radio : on suit la liaison STA (obligatoire sur 1 seule phy)
    local hw_mode="g" chan_num="$CHANNEL"
    local ch freq
    read -r ch freq <<<"$(sta_channel "$wan")"
    if [ -n "$freq" ] && [ "$CHANNEL" = "auto" ]; then
        chan_num="$ch"
        [ "$freq" -ge 4900 ] && hw_mode="a"
        echo "Canal point d'acces : $chan_num (${hw_mode} band, suit la liaison internet)"
    elif [ "$CHANNEL" = "auto" ]; then
        warn "Canal STA introuvable, utilisation du canal 6 (2.4 GHz)."
        chan_num=6
    fi

    # 4) MAC distincte + config IP de l'interface AP
    local ap_mac
    ap_mac="$(ap_mac_for "$wan")"
    ip link set "$AP_INTERFACE" down 2>/dev/null
    ip link set dev "$AP_INTERFACE" address "$ap_mac" || die "Impossible de changer la MAC de $AP_INTERFACE"
    ip link set "$AP_INTERFACE" up || die "Impossible d'activer $AP_INTERFACE"
    ip addr flush dev "$AP_INTERFACE"
    ip addr add "$AP_IP/$AP_NETMASK" dev "$AP_INTERFACE" || die "Configuration IP impossible sur $AP_INTERFACE"

    # 5) Forwarding + NAT
    local fwd_new
    sysctl -q -w net.ipv4.ip_forward=1
    fwd_new="$(cat /proc/sys/net/ipv4/ip_forward)"
    fw_add "$wan" || die "Impossible d'ajouter les regles pare-feu (NAT/FORWARD)."

    # 6) Configs hostapd + dnsmasq
    mkdir -p "$RUN_DIR"
    build_hostapd_conf "$hw_mode" "$chan_num"
    build_dnsmasq_conf

    # 7) Demarrage
    dnsmasq --conf-file="$DNSMASQ_CONF" --pid-file="$RUN_DIR/dnsmasq.pid" || die "Echec du demarrage de dnsmasq."
    hostapd -B -P "$RUN_DIR/hostapd.pid" -f "$RUN_DIR/hostapd.log" "$HOSTAPD_CONF" || die "Echec du demarrage de hostapd."

    sleep 1
    if [ ! -f "$RUN_DIR/hostapd.pid" ] || [ ! -d "/proc/$(cat "$RUN_DIR/hostapd.pid")" ]; then
        echo "--- journal hostapd ---" >&2
        tail -n 20 "$RUN_DIR/hostapd.log" 2>/dev/null >&2
        die "hostapd s'est arrete immediatement (voir le journal ci-dessus)."
    fi

    # 8) Etat persiste pour un stop propre
    {
        echo "WAN_IFACE=$wan"
        echo "CREATED_IFACE=$created"
        echo "IP_FORWARD_OLD=$fwd_old"
        echo "IP_FORWARD_NEW=$fwd_new"
    } > "$STATE_FILE"
    trap - EXIT

    echo
    ok "Point d'acces demarre :"
    echo "  SSID        : $SSID"
    echo "  Mot de passe: $WPA_PASSPHRASE"
    echo "  Interface   : $AP_INTERFACE ($AP_IP/$AP_NETMASK)"
    echo "  Antenne     : $phy - canal ${chan_num}"
    echo "  Bande passante partagee via : $wan"
    [ "${FIX_TTL:-no}" = "yes" ] && echo "  Correction TTL : active (paquets entrants remis a TTL 64)"
    echo
    echo "Arret avec   : sudo ./connectiy.sh stop"
}

cmd_stop() {
    require_root
    if [ ! -f "$STATE_FILE" ]; then
        echo "Rien a arreter (pas de point d'acces Connectiy actif)."
        exit 0
    fi
    # shellcheck disable=SC1091
    . "$STATE_FILE"

    [ -f "$RUN_DIR/hostapd.pid" ] && kill "$(cat "$RUN_DIR/hostapd.pid")" 2>/dev/null && echo "hostapd arrete"
    [ -f "$RUN_DIR/dnsmasq.pid" ] && kill "$(cat "$RUN_DIR/dnsmasq.pid")" 2>/dev/null && echo "dnsmasq arrete"
    ip addr flush dev "$AP_INTERFACE" 2>/dev/null
    if [ "${CREATED_IFACE:-0}" = "1" ]; then
        ip link del "$AP_INTERFACE" 2>/dev/null && echo "Interface $AP_INTERFACE supprimee"
    else
        ip link set "$AP_INTERFACE" down 2>/dev/null && echo "Interface $AP_INTERFACE desactivee (preexistante)"
    fi
    fw_del "$WAN_IFACE" && echo "Regles pare-feu (NAT/FORWARD) supprimees"
    if [ -n "${IP_FORWARD_OLD:-}" ]; then
        sysctl -q -w "net.ipv4.ip_forward=$IP_FORWARD_OLD"
    fi
    rm -rf "$RUN_DIR"
    ok "Point d'acces arrete et reseau restaure."
}

cmd_status() {
    echo "== Etat Connectiy =="
    if [ -f "$STATE_FILE" ]; then
        # shellcheck disable=SC1091
        . "$STATE_FILE"
        echo "  Etat       : actif"
        echo "  SSID       : $SSID"
        echo "  Interface  : $AP_INTERFACE (WAN = $WAN_IFACE)"
        [ -d "/sys/class/net/$AP_INTERFACE" ] && echo "  lien AP    : up" || echo "  lien AP    : absent"
        [ -f "$RUN_DIR/hostapd.pid" ] && [ -d "/proc/$(cat "$RUN_DIR/hostapd.pid")" ] \
            && echo "  hostapd    : en cours" || echo "  hostapd    : arrete"
        [ -f "$RUN_DIR/dnsmasq.pid" ] && [ -d "/proc/$(cat "$RUN_DIR/dnsmasq.pid")" ] \
            && echo "  dnsmasq    : en cours" || echo "  dnsmasq    : arrete"
    else
        echo "  Etat       : inactif"
        [ -d "/sys/class/net/$AP_INTERFACE" ] && warn "  ($AP_INTERFACE existe encore - lancez ./connectiy.sh stop pour nettoyer)"
    fi
}

# Etat lisible par une machine (utilise par l'interface graphique).
# Ne demande pas root. Format : STATE=..., WAN=..., CLIENT=<mac> <ip|-> <nom|->
cmd_status_machine() {
    if [ ! -f "$STATE_FILE" ]; then
        echo "STATE=inactive"
        return 0
    fi
    local WAN_IFACE=""
    # shellcheck disable=SC1090
    . "$STATE_FILE"
    echo "STATE=active"
    echo "WAN=$WAN_IFACE"
    local mac ip name lease_mac lease_ip lease_name _exp _id
    iw dev "$AP_INTERFACE" station dump 2>/dev/null \
        | sed -n 's/^Station \([0-9a-fA-F:]*\) .*/\1/p' \
        | while read -r mac; do
            ip="-"; name="-"
            if [ -f "$RUN_DIR/leases" ]; then
                while read -r _exp lease_mac lease_ip lease_name _id; do
                    if [ "${lease_mac,,}" = "${mac,,}" ]; then
                        ip="$lease_ip"
                        [ "$lease_name" != "*" ] && [ -n "$lease_name" ] && name="$lease_name"
                    fi
                done < "$RUN_DIR/leases"
            fi
            echo "CLIENT=$mac $ip $name"
        done
    return 0
}

case "${1:-}" in
    start)  cmd_start ;;
    stop)   cmd_stop ;;
    status)
        if [ "${2:-}" = "--machine" ]; then cmd_status_machine; else cmd_status; fi ;;
    check)  cmd_check ;;
    *)
        echo "Usage: sudo $0 [-c CONFIG] {start|stop|status [--machine]|check}" >&2
        exit 1
        ;;
esac