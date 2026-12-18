#!/bin/bash
# Add a teammate's SSH public key to the forwarding account (see scripts/share-setup.sh).
# Run by the owner of the VM laptop:
#
#   sudo scripts/share-add-key.sh 'ssh-ed25519 AAAA... anything' name-of-teammate
#   sudo scripts/share-add-key.sh --list
#   sudo scripts/share-add-key.sh --remove name-of-teammate
#
# A public key is not a secret; the teammate sends the one line of their ~/.ssh/id_ed25519.pub.
# Each key gets the options that let it forward to the service and do nothing else.
set -euo pipefail

KEYS="/etc/ssh/apprentice-share.keys"
SERVICE_PORT="${APPRENTICE_PORT:-8765}"

die() { printf 'share-add-key: %s\n' "$*" >&2; exit 1; }
[ "$(id -u)" = "0" ] || die "Run it with sudo."
[ -f "$KEYS" ] || die "Not set up yet: sudo scripts/share-setup.sh --apply"

case "${1:-}" in
    "")
        die "Give the teammate's public key, in quotes, or --list, or --remove <name>." ;;
    --list)
        ssh-keygen -l -f "$KEYS" 2>/dev/null || echo "no keys yet" ;;
    --remove)
        name="${2:-}"; [ -n "$name" ] || die "Which name? See --list."
        # The name is the key's last field (its comment): compare it whole, never as a substring.
        count="$(awk -v n="$name" '$NF == n' "$KEYS" | wc -l | tr -d ' ')"
        [ "$count" = "1" ] || die "${count} keys are named '${name}' (need exactly one). See --list."
        tmp="$(mktemp)"
        awk -v n="$name" '$NF != n' "$KEYS" > "$tmp"
        install -m 644 -o root -g wheel "$tmp" "$KEYS"; rm -f "$tmp"
        echo "removed the key named ${name}" ;;
    *)
        line="$1"; name="${2:-}"
        [ -n "$name" ] && [ "${name#* }" = "$name" ] || die "Give a name without spaces after the key: sudo $0 '<key line>' name-of-teammate"
        [ "$(printf '%s' "$line" | wc -l | tr -d ' ')" = "0" ] || die "Give exactly one line."
        set -f; set -- $line; set +f
        case "${1:-}" in
            ssh-ed25519|ssh-rsa|ecdsa-sha2-*|sk-ssh-ed25519@openssh.com|sk-ecdsa-sha2-*) ;;
            *) die "That does not look like a public key line (it should start with ssh-ed25519 or ssh-rsa)." ;;
        esac
        [ -n "${2:-}" ] || die "The key itself is missing after '$1'."
        # Keep type and key; the name given here replaces whatever comment the line had.
        key="$1 $2 $name"
        printf '%s\n' "$key" | ssh-keygen -l -f /dev/stdin >/dev/null 2>&1 || die "ssh-keygen does not accept this key."
        grep -q -F " $2 " "$KEYS" && die "This key is in the list already."
        awk -v n="$name" '$NF == n' "$KEYS" | grep -q . && die "A key named '$name' is in the list already."
        printf 'restrict,port-forwarding,permitopen="127.0.0.1:%s" %s\n' "$SERVICE_PORT" "$key" >> "$KEYS"
        echo "added: $(printf '%s\n' "$key" | ssh-keygen -l -f /dev/stdin)" ;;
esac
