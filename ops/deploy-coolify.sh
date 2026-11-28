#!/bin/sh
# PETR: merge the media-hosting PR and deploy the bot (Coolify slot forwarder-bot).
#   sh ~/calm/projects/w-meta/formatter-bot/ops/deploy-coolify.sh <PR number>
# Sets the bot's NAS media env (token from calm-keys, via stdin), makes you the /drive admin,
# merges the PR into main (Coolify builds main) and starts the deploy.
set -eu
pr=${1:?PR number}
app=w3d45hfjgz3tsgsw4vz67gux
coolify="python3 $HOME/calm/projects/p-launchpad/coolify.py"
token=$(env -u CALM_KEYS_SCOPE -u CALM_KEYS_CONSUMER -u CALM_KEYS_INJECTED \
    calm-keys --quiet get FORMATTER_MEDIA_TOKEN --scope meta/formatter-bot --print --stdout-ok)
printf %s 'http://100.100.152.42:8091' | $coolify env-set $app NAS_MEDIA_UPLOAD_URL
printf %s 'https://home-nas.tail845ace.ts.net/m' | $coolify env-set $app NAS_MEDIA_PUBLIC_BASE
printf %s "$token" | $coolify env-set $app NAS_MEDIA_TOKEN
printf %s '291560340' | $coolify env-set $app BOTSPOT_ADMINS_STR
gh pr merge "$pr" --repo calmmage/formatter-bot --squash --delete-branch
$coolify deploy $app
echo 'Deploy started. In ~3 min send the bot /drive: "not connected" means the bot reaches the NAS.'
