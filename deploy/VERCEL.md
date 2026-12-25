# Deployment Profile: Vercel Frontend + Home-PC Backend via Cloudflare Tunnel

This is the active deployment shape. All hostnames below are placeholders — replace them with your own.

```
Browser
  ├── https://<vercel-production-url>            (Vercel, built from this repo, Root Directory = frontend)
  └── https://<api-tunnel-hostname>/api/v1        (Cloudflare Tunnel -> home PC 127.0.0.1:8000 -> backend container)
                                                  (PostgreSQL + Redis in docker-compose.backend.yml)
```

Railway and Cloudflare Pages are not used. Older sections of `DEPLOYMENT.md` describing Railway are historical.

---

## 1. Vercel project settings

| Setting | Value |
| --- | --- |
| Import | GitHub repo `Elmahrosa/UnityCare-Platform` (public) |
| Framework Preset | Next.js (auto-detected) |
| **Root Directory** | **`frontend`** — required. With the default repo root, Vercel cannot find `package.json` / `next.config.js`. |
| Build Command | default (`npm run build`) |
| Install Command | default (`npm ci`; `frontend/package-lock.json` is committed) |
| Output Directory | default (Vercel Next.js builder) |
| Node.js Version | 20.x or 22.x (matches `frontend/Dockerfile` base / `package.json` engines) |

### Build-time environment variables (set in Vercel → Project → Settings → Environment Variables, Production scope)

| Variable | Purpose | Valid value shape (placeholder) |
| --- | --- | --- |
| `NEXT_PUBLIC_API_URL` | Browser-facing API base URL used by all frontend fetches; inlined into client JS at build time | `https://<api-tunnel-hostname>/api/v1` |
| `NEXT_PUBLIC_SITE_URL` | Frontend's own public origin, baked into the build | `https://<vercel-production-url>` |

**Both are build-time values.** `next build` inlines `NEXT_PUBLIC_*` into `.next/static` chunks. Changing either one in Vercel **requires a Redeploy** (Deployments → Redeploy, or a new build triggered by a commit) — a container/service restart does nothing. The same is true for the Docker frontend: pass both as build args and rebuild the image (`docker compose --build frontend` or `docker build --build-arg ... ./frontend`); setting them only at container runtime is too late.

### Is `frontend/vercel.json` needed?

**No.** Nothing in this deployment needs pinning via `vercel.json`. Vercel auto-detects Next.js, `frontend/next.config.js` already defines `output: "standalone"`, `poweredByHeader: false`, `images`, and the `/` → `/landing.html` rewrite, and `frontend/package-lock.json` pins dependencies. Adding `vercel.json` would only duplicate settings that Vercel and `next.config.js` already handle.

---

## 2. CORS matrix

The backend enforces CORS via `CORS_ORIGINS` in `backend/app/config.py`. In `production` and `staging`, startup validation **refuses** a wildcard (`*`), an empty list, or any non-HTTPS origin. There is no wildcard bypass.

| Client origin | Backend `CORS_ORIGINS` | Browser API result |
| --- | --- | --- |
| Vercel production URL (`https://<vercel-production-url>`) | Listed explicitly as an exact HTTPS origin | Allowed |
| Local dev (`http://localhost:3000`) with `ENVIRONMENT=development` | Listed explicitly in local `.env` (`["http://localhost:3000"]`) | Allowed locally only |
| Vercel preview deployment (`https://<project>-<hash>-<team>.vercel.app`) | **Not listed** | **Fails CORS by design** |
| Any other origin, including `*`, `https://*.vercel.app` | Refused / not listed | Denied |

**Vercel preview deployments will fail CORS by design.** Preview URLs are generated per commit/branch and are not in `CORS_ORIGINS`; do not add `*` or a wildcard pattern to make them work. If you deliberately need a specific preview URL to reach the API, add that exact URL as an additional entry in `CORS_ORIGINS` and recreate the backend container (never loosen to `*`).

Example placeholder value for deployed `.env` (single-line JSON array, no trailing spaces, no quotes around the whole value):

```
CORS_ORIGINS=["https://<vercel-production-url>"]
```

`CORS_ORIGINS` is a **runtime** setting: changing it needs a backend container recreate (`docker compose -f docker-compose.backend.yml up -d`), not a frontend rebuild.

---

## 3. Local vs deployed values — exact differences

| Variable | Local (full compose / backend-only compose) | Deployed (Vercel + home PC) | Rebuild or restart? |
| --- | --- | --- | --- |
| `ENVIRONMENT` | `development` | `production` | **Restart/recreate** backend container (`docker compose -f docker-compose.backend.yml up -d`). No image rebuild. |
| `CORS_ORIGINS` | `["http://localhost:3000"]` | `["https://<vercel-production-url>"]` (explicit HTTPS origin only) | **Restart/recreate** backend container. No image rebuild. |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000/api/v1` (local Docker frontend) | `https://<api-tunnel-hostname>/api/v1` | **Rebuild/redeploy** the frontend (Vercel Redeploy; Docker `--build-arg` + rebuild). Baked into client JS. |
| `NEXT_PUBLIC_SITE_URL` | `http://localhost:3000` | `https://<vercel-production-url>` | **Rebuild/redeploy** the frontend. Baked into client JS. |

Other runtime-only backend variables change with the deployed profile and need only a backend container recreate: `JWT_SECRET`, `ENCRYPTION_KEY`, `POSTGRES_PASSWORD`, `CORS_ORIGINS`, `FORWARDED_ALLOW_IPS`, `RUN_MIGRATIONS`, `DB_AUTO_CREATE`. `DATABASE_URL` and `REDIS_URL` are fixed to the compose service names (`postgres:5432`, `redis://redis:6379/0`) in `docker-compose.backend.yml`.

---

## 4. Home-PC backend and tunnel

- **Compose:** `docker compose -f docker-compose.backend.yml up -d --build` (backend, postgres, redis only; `restart: unless-stopped` on all three; all host ports bound to `127.0.0.1`).
- **PostgreSQL host port:** `127.0.0.1:15432:5432` (host `5432` is occupied on the operator's machine). Internal compose URL stays `postgres:5432`; use `localhost:15432` only for host-side `psql`/`pg_dump`.
- **Redis host port:** `127.0.0.1:16379:6379`.
- **API host port:** `127.0.0.1:8000:8000`.
- **Tunnel:** see `deploy/cloudflared/config.yml` — one ingress hostname for the API pointing at `http://127.0.0.1:8000`, final `http_status:404`. The tunnel publishes only the API; Vercel serves the frontend.
- **Trusted proxy:** `FORWARDED_ALLOW_IPS` defaults to `172.16.0.0/12` (Docker bridge subnet) in `backend/start.sh` so uvicorn trusts Cloudflare's forwarded headers arriving via the host while preserving per-IP rate limiting. Do not set it to `*`.
