# aipoc-imaging-service

The backend for the imaging pipeline on E2.0 AKS. It contains three services, and every one of them uses Cosmos DB only.

| Service | Code | Image | Port | Health |
|---|---|---|---|---|
| ai-poc-img-orc-api | `src/apps/orchestrator_api` | `Dockerfile.api` (light) | 8001 | `GET /health`, `GET /ready` |
| ai-poc-img-ui-api | `src/apps/review_ui_api` | `Dockerfile.ui-api` (light) | 3000 | `GET /api/health` |
| ai-poc-img-worker (+ `-large`) | `src/apps/worker` | `Dockerfile.worker` (full ML stack) | none | the process |

`src/common/`, `src/modules/` and `src/resources/` hold the pipeline code and canons that the orchestrator API and the worker share.

## Build

Run each build from `src/` (the build context):

```bash
cd src
docker build -f Dockerfile.api    -t ai-poc-img-orc-api .
docker build -f Dockerfile.ui-api -t ai-poc-img-ui-api .
docker build -f Dockerfile.worker -t ai-poc-img-worker .
```

## Settings

Each service has a `.env.development` under `src/apps/<service>/`; the worker has two, `.env.normal.development` (worker.normal) and `.env.large.development` (worker.large). In it, `#{Name}#` marks a secret and `<name>` marks a Dev resource name you still need to fill in.

## Source

The code is copied from the monorepo `advantmed-imaging-pipeline` (Cosmos DB only). Deployment details are in the parent `README.md`; running it without Docker is in `LOCAL_RUN.md`.
