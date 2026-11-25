# aipoc-imaging-service

The backend for the imaging pipeline on E2.0 AKS. It contains three services, and every one of them uses Cosmos DB only.

| Service | Code | Image | Port | Health |
|---|---|---|---|---|
| ai-poc-img-orc-api | `apps/orchestrator_api` | `Dockerfile.api` (light) | 8001 | `GET /health` |
| ai-poc-img-ui-api | `apps/review_ui_api` | `Dockerfile.ui-api` (light) | 3000 | `GET /api/health` |
| ai-poc-img-worker (+ `-large`) | `apps/worker` | `Dockerfile.worker` (full ML stack) | none | the process |

`common/`, `modules/` and `resources/` hold the pipeline code and canons that the orchestrator API and the worker share.

## Build

Run each build from this folder:

```bash
docker build -f Dockerfile.api    -t ai-poc-img-orc-api .
docker build -f Dockerfile.ui-api -t ai-poc-img-ui-api .
docker build -f Dockerfile.worker -t ai-poc-img-worker .
```

## Settings

- **Where they live:** each service's `.env.development`, under `apps/<service>/`. In it, `#{Name}#` marks a secret and `<name>` marks a Dev resource name you still need to fill in.
- **Kubernetes files:**
  - `k8s/env_to_k8s.py` turns a `.env.development` into a ConfigMap and a Secret. Examples are in `k8s/generated/`.
  - The Deployments and Services are in `k8s/orc-api.yaml`, `k8s/ui-api.yaml` and `k8s/worker.yaml`.

## Source

The code comes from the monorepo `advantmed-imaging-pipeline` via `tools/sync_from_monorepo.sh`, one level up in `aks-deployment`. Make code changes in the monorepo, then sync.

The parent folder's `README.md` covers the rest: the answers about environment variables, workers and health checks, the open items, and the roles each identity needs.
