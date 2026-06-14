# Deploying the dashboard to a public URL

The dashboard (`sipscan serve`) is a small stdlib web server. It's packaged with a
`Dockerfile` and `render.yaml` so any Docker host can run it. Below is the Render
free-tier path; Fly.io / Railway / a VPS work the same way.

## Before you deploy — read this (security)

- **Your Alpaca keys can place trades, not just read data.** Treat them as secrets.
  Set them as the host's **environment variables / secrets** — never commit them, never
  bake them into the image. `.env` and `data/` are excluded via `.dockerignore`.
- **Password-protect the dashboard.** Set `SIP_DASH_PASSWORD`; the app then requires
  HTTP Basic auth. Without it, anyone with the URL sees your scans.
- **The deploy guard is on** (`SIP_DEPLOY=1`): the app refuses to run on synthetic
  sample data in production, so a misconfig can't quietly serve fake numbers.
- Consider creating a **separate Alpaca key** for this (and keep your trading key elsewhere),
  so a leak from the dashboard host can't touch your main account.

## Render (free tier)

1. Push `stock-in-play-scanner/` to a Git repo (GitHub/GitLab).
2. Render → **New → Blueprint**, point it at the repo. It reads `render.yaml`.
3. Set the three secret env vars when prompted:
   - `ALPACA_API_KEY`, `ALPACA_API_SECRET` — your keys
   - `SIP_DASH_PASSWORD` — a password you choose
4. Deploy. You get `https://sip-dashboard-XXXX.onrender.com` — open it, enter any
   username + your password.

Health check: `/healthz`. JSON data check: `/verify`. Force a fresh scan: `/?refresh=1`.

Notes:
- Free tier sleeps when idle (first hit after idle is slow) and Alpaca free data is
  15-min delayed — both fine for swing trading.
- The server caches the scan until you hit `/?refresh=1` (avoids hammering the API).

## Fly.io / Railway / VPS

- **Fly:** `fly launch` (detects the Dockerfile) → `fly secrets set ALPACA_API_KEY=... ALPACA_API_SECRET=... SIP_DASH_PASSWORD=...` → `fly deploy`.
- **Railway:** new project from repo (Docker) → add the same env vars → deploy.
- **VPS:** `docker build -t sip . && docker run -p 80:8000 -e ALPACA_API_KEY=... -e ALPACA_API_SECRET=... -e SIP_DASH_PASSWORD=... sip` (put it behind a TLS reverse proxy).

## Run it locally first (no hosting)

```bash
python3 -m sipscan serve                 # http://localhost:8000 on live Alpaca data
python3 -m sipscan serve --provider sample   # offline demo with the sample Top-3
```
