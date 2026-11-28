# formatter-bot media hosting — your steps

Already done without you: formatter-media runs on home-nas, Tailscale Funnel is on
(`https://home-nas.tail845ace.ts.net/m/…`; your tailnet policy already allowed Funnel), the
token is in calm-keys `meta/formatter-bot`. No sudo on the NAS was needed.

## 1. Deploy the bot (needed for Telegraph media)

```sh
sh ~/calm/projects/w-meta/formatter-bot/ops/deploy-coolify.sh <PR number>
```

Sets the NAS env on the Coolify slot forwarder-bot, makes you the `/drive` admin, merges the PR
into main and deploys. After ~3 min send the bot `/drive`: «Drive: not connected» means the bot
reaches the NAS.

## 2. Google sign-in client (needed for the Drive archive only)

1. https://console.cloud.google.com/auth/clients/create?project=default-434215 → Application
   type **TVs and Limited Input devices**, name `formatter-bot drive` → **Create** →
   **Download JSON**.
2. `sh ~/calm/projects/w-meta/formatter-bot/ops/google-client.sh ~/Downloads/client_secret_*.json`,
   then delete the JSON.
3. https://console.cloud.google.com/auth/audience?project=default-434215 → **Publish app**.
   While the app is in Testing, Google ends the sign-in after 7 days. `drive.file` is not a
   sensitive scope, so publishing needs no Google review.

## 3. Sign in to Drive

Send the bot `/drive login`, open the link it gives, enter the code, choose the 30 TB account.
The bot answers with the account and free space. From then on every hosted photo and video is
also copied to Drive folder `formatter-bot/<YYYY-MM>/`.

## Good to know

- On your own devices with Tailscale on, Chrome may ask once whether telegra.ph may «access
  devices on your local network»: the NAS name resolves to its tailnet address there. Allow it,
  or read in Telegram / Safari. Readers outside the tailnet go through Funnel and never see this.
- Space: the NAS keeps up to 500 GB of hosted media. Past that, or when the volume has under
  200 GB free, the least recently viewed files go first, the biggest first among equals. Pages
  that showed them lose those files; the Drive copy stays.
