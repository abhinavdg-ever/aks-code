# aipoc-imaging-frontend

The imaging pipeline's web UI: React / Vite, served by nginx. It runs on E2.0 AKS at `ai-img-dev-e2.advantmed.com`.

- **Build:** `docker build -t ai-poc-img-frontend .` The image is nginx on port 3001.
- **Setting:** the only setting is `BACKEND_URL` (see `.env.development`), read when the container starts. nginx proxies `/api/*` to that URL, which is the internal Review UI API service (`http://ai-poc-img-ui-api:3000`). There are no build-time settings.
- **Health:** `GET /`.
- **Kubernetes:** `k8s/frontend.yaml` has the Deployment, Service and Ingress, plus a ConfigMap holding `BACKEND_URL`.
- **Source:** the monorepo `advantmed-imaging-pipeline` (`review-ui/frontend`), via `tools/sync_from_monorepo.sh` in the parent `aks-deployment` folder.
