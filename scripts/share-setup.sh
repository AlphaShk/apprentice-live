#!/bin/bash
# Let teammates reach the service on this Mac (the VM laptop) through SSH port forwarding,
# and nothing else. Run by the owner of this Mac, on this Mac, with sudo:
#
#   sudo scripts/share-setup.sh            show what would be done, change nothing
#   sudo scripts/share-setup.sh --apply    do it
#   sudo scripts/share-setup.sh --check    prove it with a throwaway key (service must be running)
#   sudo scripts/share-setup.sh --remove   undo all of it, Remote Login off
#
# What --apply does:
#   - a hidden account "apprentice-share" that cannot log in: no shell, no home, no password
#     anyone knows, not an administrator;
#   - its keys in a file only root can change (/etc/ssh/apprentice-share.keys); teammates'
#     public keys are added with scripts/share-add-key.sh;
#   - an sshd drop-in that allows SSH for that account only, by key only, and lets it forward
#     exactly one thing: 127.0.0.1:8765, the service. No shell, no other port, no agent, no X11;
#   - Remote Login on.
# The service itself is not changed: through the tunnel it sees loopback, so api.only_local
# stays as it is. Do not add the Tailscale range to APPRENTICE_ALLOW_NETS.
set -euo pipefail

ACCOUNT="apprentice-share"
KEYS="/etc/ssh/apprentice-share.keys"
DROPIN="/etc/ssh/sshd_config.d/200-apprentice-share.conf"
SERVICE_PORT="${APPRENTICE_PORT:-8765}"
MODE="${1:-}"

say() { printf '%s\n' "$*"; }
die() { printf 'share-setup: %s\n' "$*" >&2; exit 1; }

[ "$(uname)" = "Darwin" ] || die "This is for the macOS laptop that runs the VM."
[ "$(id -u)" = "0" ] || die "Run it with sudo: sudo $0 ${MODE}"

dropin_text() {
cat <<EOF
# Written by scripts/share-setup.sh in the Apprentice repository. Remove with --remove.
# Only the forwarding account may use SSH on this Mac, and only with a key.
AllowUsers ${ACCOUNT}
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no

Match User ${ACCOUNT}
    AuthorizedKeysFile ${KEYS}
    AuthenticationMethods publickey
    AllowTcpForwarding local
    PermitOpen 127.0.0.1:${SERVICE_PORT}
    AllowAgentForwarding no
    AllowStreamLocalForwarding no
    X11Forwarding no
    PermitTTY no
    PermitTunnel no
    GatewayPorts no
    ForceCommand /usr/bin/false

# The main sshd_config includes this file near its top: end the Match block here, so that
# the lines after the Include there apply to everyone as before.
Match all
EOF
}

account_exists() { dscl . -read "/Users/${ACCOUNT}" >/dev/null 2>&1; }

plan() {
    say "This would, on this Mac:"
    say "  1. create the hidden account ${ACCOUNT} (no shell, home /var/empty, not an admin)$(account_exists && echo ' -- exists already')"
    say "  2. create ${KEYS} (root only)$( [ -f "$KEYS" ] && echo ' -- exists already, kept')"
    say "  3. write ${DROPIN}:"
    dropin_text | sed 's/^/       /'
    say "  4. check the sshd configuration (sshd -t) and turn Remote Login on"
    say "Nothing was changed. Run again with --apply to do it."
}

apply() {
    if ! account_exists; then
        # A random password nobody learns: password login is off for this account anyway.
        sysadminctl -addUser "$ACCOUNT" -fullName "Apprentice port forwarding" \
            -shell /usr/bin/false -home /var/empty -password "$(openssl rand -base64 24)" >/dev/null 2>&1 \
            || die "Could not create the account ${ACCOUNT} (sysadminctl). Nothing else was changed."
        dscl . -create "/Users/${ACCOUNT}" IsHidden 1
        say "created the hidden account ${ACCOUNT}"
    fi
    if [ ! -f "$KEYS" ]; then
        install -m 644 -o root -g wheel /dev/null "$KEYS"
        say "created ${KEYS} (empty: add keys with scripts/share-add-key.sh)"
    fi
    local tmp; tmp="$(mktemp)"
    dropin_text > "$tmp"
    install -m 644 -o root -g wheel "$tmp" "$DROPIN"; rm -f "$tmp"
    # macOS makes the host keys only on the first connection after Remote Login is on, and
    # sshd -t refuses to check anything without them. Make the missing ones now (same files).
    ssh-keygen -A >/dev/null
    local err
    if ! err="$(sshd -t 2>&1)"; then
        rm -f "$DROPIN"
        die "sshd -t did not accept the configuration: ${err}. ${DROPIN} was removed again."
    fi
    say "wrote ${DROPIN}; sshd -t accepts it"
    # Remote Login: only members of com.apple.access_ssh may log in, on top of AllowUsers.
    dseditgroup -o read com.apple.access_ssh >/dev/null 2>&1 || dseditgroup -o create -q com.apple.access_ssh
    dseditgroup -o edit -a "$ACCOUNT" -t user com.apple.access_ssh
    if systemsetup -setremotelogin on >/dev/null 2>&1; then
        say "Remote Login is on"
    else
        launchctl enable system/com.openssh.sshd 2>/dev/null || true
        launchctl bootstrap system /System/Library/LaunchDaemons/ssh.plist 2>/dev/null || true
        say "Could not switch Remote Login on from here (Terminal may need Full Disk Access)."
        say "Do it by hand: System Settings > General > Sharing > Remote Login."
    fi
    say ""
    say "Effective settings for ${ACCOUNT}:"
    sshd -T -C "user=${ACCOUNT},host=teammate,addr=100.64.0.2" 2>/dev/null \
        | grep -Ei '^(allowusers|passwordauthentication|kbdinteractiveauthentication|authenticationmethods|allowtcpforwarding|permitopen|permittty|forcecommand|authorizedkeysfile) ' | sed 's/^/  /'
    say ""
    say "Next: add each teammate's public key with  sudo scripts/share-add-key.sh '<their key>'"
    say "then prove it with  sudo scripts/share-setup.sh --check  (the service must be running)."
}

check() {
    [ -f "$DROPIN" ] || die "Not set up yet: run --apply first."
    curl -s -m 3 -o /dev/null "http://127.0.0.1:${SERVICE_PORT}/api/state" \
        || die "The service does not answer on ${SERVICE_PORT}: start make serve first."
    dir="$(mktemp -d)"; label="share-check-$$"; pid=""
    # Whatever happens (Ctrl+C included), no throwaway key and no tunnel stay behind.
    cleanup() {
        if [ -n "$pid" ]; then kill "$pid" 2>/dev/null || true; fi
        local t; t="$(mktemp)"
        grep -v " ${label}\$" "$KEYS" > "$t" || true
        install -m 644 -o root -g wheel "$t" "$KEYS"; rm -f "$t"; rm -rf "$dir"
    }
    trap cleanup EXIT
    trap 'exit 130' INT TERM      # end the script on Ctrl+C; the EXIT trap then cleans up once
    ssh-keygen -q -t ed25519 -N '' -C "$label" -f "$dir/key"
    # The same options share-add-key.sh puts in front of a teammate's key.
    printf 'restrict,port-forwarding,permitopen="127.0.0.1:%s" %s\n' "$SERVICE_PORT" "$(cat "$dir/key.pub")" >> "$KEYS"
    local opts=(-i "$dir/key" -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=no
                -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o ExitOnForwardFailure=yes)
    local failed=0
    ssh "${opts[@]}" -N -L "18799:127.0.0.1:${SERVICE_PORT}" "${ACCOUNT}@127.0.0.1" & pid=$!
    sleep 3
    if curl -s -m 5 "http://127.0.0.1:18799/api/state" | grep -q '"guest"'; then
        say "ok    the service answers through the tunnel"
    else
        say "FAIL  the service does not answer through the tunnel"; failed=1
    fi
    kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true; pid=""
    # Port 22 answers with an "SSH-2.0" banner if, and only if, the forward went through.
    ssh "${opts[@]}" -N -L "18798:127.0.0.1:22" "${ACCOUNT}@127.0.0.1" 2>/dev/null & pid=$!
    sleep 3
    if nc -w 3 127.0.0.1 18798 </dev/null 2>/dev/null | grep -q '^SSH-'; then
        say "FAIL  another port could be forwarded"; failed=1
    else
        say "ok    another port cannot be forwarded"
    fi
    kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true; pid=""
    if ssh "${opts[@]}" -T "${ACCOUNT}@127.0.0.1" 'echo SHELL-OPEN' 2>/dev/null | grep -q SHELL-OPEN; then
        say "FAIL  the account can run a command"; failed=1
    else
        say "ok    the account cannot run a command"
    fi
    # What the server offers another account: only "publickey", and AllowUsers names nobody else.
    local other="${SUDO_USER:-root}" offered effective
    offered="$(ssh -v -o BatchMode=yes -o PreferredAuthentications=none -o StrictHostKeyChecking=no \
        -o UserKnownHostsFile=/dev/null -o ConnectTimeout=5 "${other}@127.0.0.1" true 2>&1 \
        | sed -n 's/.*Authentications that can continue: //p' | head -1)" || true   # ssh itself always fails here
    # sshd -T prints keywords in CamelCase on macOS: compare in lower case.
    effective="$(sshd -T -C "user=${other},host=teammate,addr=100.64.0.2" 2>/dev/null | tr '[:upper:]' '[:lower:]')" || true
    if [ "$offered" = "publickey" ] \
       && echo "$effective" | grep -qx "allowusers ${ACCOUNT}" \
       && echo "$effective" | grep -qx "passwordauthentication no" \
       && echo "$effective" | grep -qx "kbdinteractiveauthentication no"; then
        say "ok    no password login, and no account but ${ACCOUNT} may log in"
    else
        say "FAIL  the server offers '${offered}' or allows more than ${ACCOUNT}"; failed=1
    fi
    [ "$failed" = 0 ] && say "share-setup: all checks passed" || die "some checks failed (above)"
}

remote_login_on() { launchctl print system/com.openssh.sshd >/dev/null 2>&1; }

remove() {
    # SSH off first, and checked, while the drop-in still keeps every other account out.
    systemsetup -f -setremotelogin off >/dev/null 2>&1 || true
    if remote_login_on; then
        launchctl disable system/com.openssh.sshd 2>/dev/null || true
        launchctl bootout system/com.openssh.sshd 2>/dev/null || true
    fi
    if remote_login_on; then
        die "Remote Login is still on. Switch it off in System Settings > General > Sharing, then run --remove again. Nothing was removed."
    fi
    pkill -u "$ACCOUNT" 2>/dev/null || true
    rm -f "$DROPIN" "$KEYS"
    dseditgroup -o edit -d "$ACCOUNT" -t user com.apple.access_ssh 2>/dev/null || true
    # dscl, not sysadminctl -deleteUser: that would remove the home, and the home is /var/empty.
    if account_exists; then dscl . -delete "/Users/${ACCOUNT}"; fi
    say "Remote Login is off; removed ${DROPIN}, ${KEYS} and the account ${ACCOUNT}."
}

case "$MODE" in
    "")       plan ;;
    --apply)  apply ;;
    --check)  check ;;
    --remove) remove ;;
    *)        die "unknown option '${MODE}' (none, --apply, --check or --remove)" ;;
esac
