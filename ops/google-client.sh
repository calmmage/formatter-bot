#!/bin/sh
# PETR: give the NAS the Google sign-in client for the Drive archive.
#   sh ops/google-client.sh ~/Downloads/client_secret_*.json   (the queue runs it from the PR commit)
# The JSON is the "TVs and Limited Input devices" client from Google Cloud (see ops/PETR.md).
# Values go to calm-keys and to the NAS over ssh stdin; nothing is printed. Delete the JSON after.
set -eu
json=${1:?path to the downloaded client JSON}
nas=${NAS:-calmmage@192.168.1.243}
field() { python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print((d.get("installed") or d.get("web") or d)[sys.argv[2]], end="")' "$json" "$1"; }
for k in client_id client_secret; do
    K=$(echo "GOOGLE_$k" | tr a-z A-Z)
    field $k | env -u CALM_KEYS_SCOPE -u CALM_KEYS_CONSUMER -u CALM_KEYS_INJECTED \
        calm-keys set "$K" --scope meta/formatter-bot --service google-oauth --stdin
    field $k | /usr/bin/ssh "$nas" "cd ~/formatter-media && python3 set_env.py media.env $K"
done
/usr/bin/ssh "$nas" 'cd ~/formatter-media && docker compose up -d --force-recreate 2>&1 | tail -1'
echo "Done. Delete $json, then send the bot: /drive login"
