# Deploy — formatter-bot (`@calmmage_Forwarder_bot`)

## Bot (Coolify on `hetzner-helsinki`)

- Branch: `main` (single branch).
- Remote: `origin` (`git@github.com:calmmage/formatter-bot.git`; mirror `calm` at `git@github.com:calmmage/formatter-bot-sync.git`).
- Where: Coolify (`https://new-c.calmmage.com`), app slot `forwarder-bot`, UUID `w3d45hfjgz3tsgsw4vz67gux`.
- How:
  1. Commit and push `main` (`git push origin main && git push calm main`).
  2. Push triggers the Coolify webhook automatically. To trigger manually:
     `python3 ~/calm/projects/p-launchpad/coolify.py deploy w3d45hfjgz3tsgsw4vz67gux`
- Check:
  - Latest deployment commit matches `git rev-parse HEAD` and `status == "finished"`:
    `python3 ~/calm/projects/p-launchpad/coolify.py raw GET "/api/v1/deployments/applications/w3d45hfjgz3tsgsw4vz67gux?take=1"`
  - Logs show startup with `Bot url: https://t.me/calmmage_Forwarder_bot`:
    `python3 ~/calm/projects/p-launchpad/coolify.py raw GET /api/v1/applications/w3d45hfjgz3tsgsw4vz67gux/logs`

## Media host (`formatter-media` on `home-nas`)

- Where: `home-nas` (`calmmage@192.168.1.243`, container `formatter-media`, Tailscale Funnel `https://home-nas.tail845ace.ts.net/m/`).
- How: `sh nas/deploy.sh` (from a host on the home LAN).
- Check:
  - Write API health over tailnet: `http://100.100.152.42:8091/health` (with `Authorization: Bearer $FORMATTER_MEDIA_TOKEN`) returns `{"ok": true, ...}`.
  - Public Funnel: `curl -sS -o /dev/null -w "%{http_code}\n" https://home-nas.tail845ace.ts.net/m/nonexistent.jpg` returns `404` (not `502`).
