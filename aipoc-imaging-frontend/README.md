# aipoc-imaging-frontend

The imaging pipeline's web UI: React / Vite, served by nginx. It runs on E2.0 AKS at `ai-img-dev-e2.advantmed.com`.

- **Build:** `docker build -t ai-poc-img-frontend .` The image is nginx on port 3001, running as a non-root user (uid 101).
- **Setting:** the only setting is `BACKEND_URL` (see `.env.development`), read when the container starts. It is required: the image has no default, and nginx does not start without it. nginx proxies `/api/*` to that URL, which is the internal Review UI API service (`http://ai-poc-img-ui-api:3000`). There are no build-time settings.
- **Health:** `GET /healthz`. nginx answers it itself, without calling the backend.
- **Source:** the monorepo `advantmed-imaging-pipeline` (`review-ui/frontend`), unchanged.
- **Run locally:** see the parent README, section "Run locally".
