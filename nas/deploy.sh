#!/bin/sh
# Deploy formatter-media to home-nas and publish its read-only port through Tailscale Funnel.
#   nas/deploy.sh [calmmage@192.168.1.243]
# Needs the NAS on the LAN (SSH is LAN-only) and FORMATTER_MEDIA_TOKEN in calm-keys
# (scope meta/formatter-bot). The token travels over ssh stdin, never argv or logs.
set -eu
cd "$(dirname "$0")"
nas=${1:-calmmage@192.168.1.243}
ssh_() { /usr/bin/ssh -o ConnectTimeout=10 "$nas" "$@"; }

token=$(env -u CALM_KEYS_SCOPE -u CALM_KEYS_CONSUMER -u CALM_KEYS_INJECTED \
    calm-keys --quiet get FORMATTER_MEDIA_TOKEN --scope meta/formatter-bot --print --stdout-ok 2>/dev/null || true)
[ -n "$token" ] || { echo 'FORMATTER_MEDIA_TOKEN missing in calm-keys meta/formatter-bot' >&2; exit 1; }

ssh_ 'mkdir -p ~/formatter-media && mkdir -p /volume1/docker/formatter-media'
for f in Dockerfile compose.yaml media_store.py set_env.py; do ssh_ "cat > ~/formatter-media/$f" < "$f"; done

# Config: tailnet IP for the write port; token in media.env (600). Google client: ops/google-client.sh.
ssh_ 'cd ~/formatter-media && umask 077 && printf "FORMATTER_MEDIA_TAILNET_IP=%s\n" "$(docker exec tailscale tailscale ip -4)" > .env'
printf '%s' "$token" | ssh_ 'cd ~/formatter-media && python3 set_env.py media.env FORMATTER_MEDIA_TOKEN'

ssh_ 'cd ~/formatter-media && docker compose up -d --build 2>&1 | tail -3'
ssh_ 'docker exec tailscale tailscale funnel --bg --set-path /m http://127.0.0.1:8092 >/dev/null && docker exec tailscale tailscale funnel status'
sleep 3
ip=$(ssh_ 'docker exec tailscale tailscale ip -4')
printf 'header = "Authorization: Bearer %s"\n' "$token" | curl -sf -K - "http://$ip:8091/health" && echo
