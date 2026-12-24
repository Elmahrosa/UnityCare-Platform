# Deploy shape

Frontend on Vercel, built from this repo. Backend in docker compose on the home PC, exposed only through a Cloudflare Tunnel.

## Vercel

- Root Directory: frontend
- Build-time env vars, set for all environments:
  - NEXT_PUBLIC_API_URL = the tunnel API base, ending in /api/v1
  - NEXT_PUBLIC_SITE_URL = the Vercel production URL or your custom domain
- Changing either needs a redeploy, not a restart. Next bakes them at build time.
- Preview deployments will fail CORS by design: the backend refuses wildcards, only the production origin is allowed. Do not loosen it.

## Backend on the home PC

docker compose up -d --build backend postgres redis

Only those three. Postgres is on host port 15432 because 5432 is taken on this machine; inside the compose network it is still 5432.

Backend env for the deployed shape:

- ENVIRONMENT=production
- CORS_ORIGINS=["https://<your-vercel-domain>"]
- FORWARDED_ALLOW_IPS=172.16.0.0/12
- DB_AUTO_CREATE=false
- RUN_MIGRATIONS=true

## Cloudflare Tunnel

1. Install cloudflared.
2. cloudflared tunnel login
3. cloudflared tunnel create unitycare-api
4. cloudflared tunnel route dns unitycare-api api.<your-domain>
5. Fill <TUNNEL-UUID> and <WINDOWS_USER> in deploy/cloudflared/config.yml.
6. cloudflared tunnel run unitycare-api

Never expose Postgres or Redis through the tunnel. Never commit the credentials file.
