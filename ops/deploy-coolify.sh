#!/bin/sh
# PETR: merge the media-hosting PR and deploy the bot (Coolify slot forwarder-bot).
#   sh ops/deploy-coolify.sh 1      (the queue runs it straight from the PR commit)
# Sets the bot's NAS media env (the token is read from the NAS, where formatter-media keeps it,
# and goes through stdin), makes you the /drive admin, merges the PR into main (Coolify builds
# main) and starts the deploy. Run it at home: NAS SSH is LAN-only.
set -eu
pr=${1:?PR number}
app=w3d45hfjgz3tsgsw4vz67gux
coolify="python3 $HOME/calm/projects/p-launchpad/coolify.py"
token=$(/usr/bin/ssh -o ConnectTimeout=10 "${NAS:-calmmage@192.168.1.243}" \
    'sed -n "s/^FORMATTER_MEDIA_TOKEN=//p" ~/formatter-media/media.env')
[ -n "$token" ] || { echo 'No FORMATTER_MEDIA_TOKEN on the NAS (~/formatter-media/media.env)' >&2; exit 1; }
printf %s 'http://100.100.152.42:8091' | $coolify env-set $app NAS_MEDIA_UPLOAD_URL --create
printf %s 'https://home-nas.tail845ace.ts.net/m' | $coolify env-set $app NAS_MEDIA_PUBLIC_BASE --create
printf %s "$token" | $coolify env-set $app NAS_MEDIA_TOKEN --create
printf %s '291560340' | $coolify env-set $app BOTSPOT_ADMINS_STR --create
gh pr merge "$pr" --repo calmmage/formatter-bot --squash --delete-branch
$coolify deploy $app
echo 'Deploy started. In ~3 min send the bot /drive: "not connected" means the bot reaches the NAS.'
