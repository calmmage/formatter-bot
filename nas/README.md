# formatter-media

Media store behind formatter-bot's Telegraph pages. One process (`media_store.py`) on home-nas.
Deploy: `nas/deploy.sh` (LAN + calm-keys); Google client: `ops/google-client.sh`.

## HTTP API
Keys are `<sha256 of the content>.<jpg|png|webp|gif|mp4|webm>`.

**Write, `:8091`** — tailnet only; every route needs `Authorization: Bearer <token>` (else 401).

| Route | Result |
|---|---|
| `HEAD /v1/media/<key>` | 200 stored · 404 not stored · 400 bad key |
| `PUT /v1/media/<key>` (raw body, optional URL-encoded `X-File-Name`) | 201 stored · 200 already there · 400 bad key or hash mismatch · 413 too big |
| `GET /health` | store counts and bytes, Drive configured / connected |
| `POST /v1/drive/login` | device code: `user_code`, `verification_url`, `expires_at` · 503 no Google client · 502 Google refused |
| `GET /v1/drive/status` | `configured`, `connected`, `email`, `pending`, `error`, `quota` (when available) |
| `POST /v1/drive/logout` | forgets the Drive token |

**Read, `:8092`** — loopback, public through Tailscale Funnel: `GET /m/<key>` or `/<key>`.

## Settings
| Variable | Default | Where to change |
|---|---|---|
| `FORMATTER_MEDIA_TOKEN` | required | `media.env` (`deploy.sh` writes it) |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | empty: no Drive | `media.env` (`google-client.sh`) |
| `FORMATTER_MEDIA_MAX_UPLOAD_MB` | 200 | `media.env`; the bot's own limit is `NAS_MEDIA_MAX_MB` |
| `FORMATTER_MEDIA_DRIVE_FOLDER` | `formatter-bot` | `media.env` |
| `FORMATTER_MEDIA_MAX_GB` | 500 | `compose.yaml` default ⚠️ |
| `FORMATTER_MEDIA_MIN_FREE_GB` | 200 | `compose.yaml` default ⚠️ |
| `FORMATTER_MEDIA_DIR` | `/data` | `compose.yaml` (volume is mounted there) |
| `FORMATTER_MEDIA_TAILNET_IP` | required | `.env`, written by `deploy.sh` |

⚠️ `deploy.sh` overwrites the NAS `.env`, and `compose.yaml` `environment` beats `media.env`.
After editing `media.env` by hand: `docker compose up -d --force-recreate`.

## Data and retention
- `/volume1/docker/formatter-media`: `files/<first 2 hex>/<key>`, `index.sqlite`, `drive-token.json`.
- Cleanup (hourly and after each new upload) starts when over the cap **or** under the free-space
  floor; it evicts until at most 90% of the cap **and** above the floor, least recently viewed
  first, then biggest. Views are recorded at most hourly.
- Drive archive: when connected, up to 20 oldest unarchived files per pass, 60 s between passes,
  into `<folder>/<YYYY-MM>/` (UTC). An upload error ends the pass; it is retried.
- Eviction does not wait for the archive: a file evicted before upload never reaches Drive.
