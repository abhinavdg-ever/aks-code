# Advantmed Imaging: E2.0 AKS code

The two E2.0 repositories. The application code is copied from the monorepo `advantmed-imaging-pipeline` and made
Cosmos DB only as it is copied. This repo adds only what AKS needs: Dockerfiles, `.env.development` templates and
this guide.

- Answers to the AKS / Cursor review: [REVIEW_RESPONSES.md](REVIEW_RESPONSES.md)
- Changes since the first drop: [ADDITIONAL_AKS_DEPLOYMENT.md](ADDITIONAL_AKS_DEPLOYMENT.md)
- Running the services on a machine without Docker: [LOCAL_RUN.md](LOCAL_RUN.md)

## Services

| Service | Repo | Type | DNS | Source | Azure services |
|---|---|---|---|---|---|
| ai-poc-img-frontend | `aipoc-imaging-frontend` | Frontend (UI) | ai-img-dev-e2.advantmed.com | `/` | none (calls the UI API) |
| ai-poc-img-orc-api | `aipoc-imaging-service` | API (orchestrator) | ai-img-orc-api-dev-e2.advantmed.com | `/src/apps/orchestrator_api` | Blob, Cosmos DB, Service Bus (send) |
| ai-poc-img-ui-api | `aipoc-imaging-service` | API (Review UI backend) | ai-img-ui-api-dev-e2.advantmed.com (the frontend reaches it by its internal service name) | `/src/apps/review_ui_api` | Blob (page images), Cosmos DB |
| ai-poc-img-worker | `aipoc-imaging-service` | Worker | NA | `/src/apps/worker` | Blob, Cosmos DB, Service Bus (receive), Azure OpenAI, Document Intelligence |
| ai-poc-img-worker-large | `aipoc-imaging-service` | Worker (large charts) | NA | `/src/apps/worker` | as worker |

```
aipoc-imaging-frontend/    README.md, .gitignore, .dockerignore
  src/                       the build context: Dockerfile, nginx.conf.template, .env.development, package*.json,
                             index.html, vite / tsconfig, public/, app/ (the React code)
aipoc-imaging-service/      README.md, .gitignore, .dockerignore (AzureDevOps/: the client's Helm + pipelines)
  src/                       the build context
    apps/orchestrator_api/   FastAPI orchestrator            (+ .env.development)
    apps/worker/             queue worker + the stage chain  (+ .env.normal.development, .env.large.development)
    apps/review_ui_api/      Review UI API                   (+ requirements.txt, .env.development)
    common/ modules/ resources/ cli.py
    Dockerfile.api  Dockerfile.ui-api  Dockerfile.worker
    requirements-api.txt (orc-api)   requirements-torch-cpu.txt, -basic.txt, -models.txt (worker)
```

## Runtime

- **Database:** Cosmos DB only (`DB_BACKEND=cosmos`, the only value accepted). Page images and models are in Blob.
- **Disk:** `LOCAL_FILES=false` everywhere, so there are no log, stats or cache files. Logs go to stdout. The worker
  writes only the chart being run (`DATA_ROOT=/scratch/charts`, deleted when the chart ends, even on failure) and its
  models (`/app/core-pipeline/models`).
- **Addresses:** every URL comes from the environment. There is no VM IP or `host.docker.internal`. The frontend's
  nginx proxies `/api` to `BACKEND_URL` (`http://ai-poc-img-ui-api:3000`). The Playground targets come from
  `CORE_PIPELINE_URLS`; empty turns it off.
- **Credentials:**
  - Cosmos and Blob use workload identity (`COSMOS_AUTH=entra`, `AZURE_STORAGE_AUTH=entra`).
  - Service Bus, Document Intelligence and OpenAI use the `#{…}#` secrets.
- **Images:** run as non-root (uid 10001; nginx 101). Each `CMD` is in exec form, so the process gets SIGTERM.

## Settings (`.env.development`)

There is one file per service, and it is the complete list of settings. `#{Name}#` values are replaced per
environment by the release pipeline; everything else is the same in every environment.

| Service | Secrets | Per-environment values |
|---|---|---|
| frontend | none | `BackendUrl` |
| orc-api | `ServiceBusConnectionString`, `OrchestratorApiKey` | `CosmosEndpoint`, `StorageAccountName`, `WorkloadIdentityClientId` |
| ui-api | `ReviewUiAuthSecret`, `ReviewUiLoginPassword`, `OrchestratorApiKey` | `CosmosEndpoint`, `StorageAccountName`, `WorkloadIdentityClientId`, `UiOrigin`, `CorePipelineUrls` |
| worker | `ServiceBusConnectionString`, `DocumentIntelligenceKey`, `OpenAiKey` | `CosmosEndpoint`, `StorageAccountName`, `WorkloadIdentityClientId`, `DocumentIntelligenceEndpoint`, `OpenAiEndpoint`, `OpenAiDeployment` |

The AKS UI is the main review UI (`review-ui`, not the client copy): `CLIENT_VIEW=false` on the ui-api. `true` would
turn it into the client's view (Final values only).

## Workers

The two deployments use one image (`Dockerfile.worker`). Each pod runs one chart at a time; each chart is one Service
Bus session.

| | ai-poc-img-worker | ai-poc-img-worker-large |
|---|---|---|
| Queue (sessions enabled) | `chart-runs`: charts of up to 100 pages (`LARGE_CHART_PAGES`) | `chart-runs-large`; when it is empty, small charts from `chart-runs` (`SERVICEBUS_QUEUE_SPARE`) |
| Scratch emptyDir `/scratch/charts` | ~20 Gi | ~40 Gi |
| Models emptyDir `/app/core-pipeline/models` | ~10 Gi | ~10 Gi |
| Memory | ~10–14 GiB | ~14 GiB or more |
| `terminationGracePeriodSeconds` | ~1800 | ~7200–10800 |

- **On SIGTERM:** a pod finishes its current chart, then exits.
- **If the grace period runs out:** the session lock expires and another pod reruns the chart from the start.
- **Lock renewal:** locks are renewed for up to `WORKER_LOCK_RENEW_HOURS` (6).

**Scaling (suggested): KEDA with the `azure-servicebus` scaler.** Use one ScaledObject per deployment:
- `messageCount: "1"`.
- `minReplicaCount: 1`: a new pod downloads about 5 GB of models first.
- Scale worker-large on `chart-runs-large` only.

```yaml
apiVersion: keda.sh/v1alpha1
kind: ScaledObject
metadata: {name: ai-poc-img-worker}
spec:
  scaleTargetRef: {name: ai-poc-img-worker}
  minReplicaCount: 1
  maxReplicaCount: 6
  cooldownPeriod: 600
  triggers:
    - type: azure-servicebus
      metadata: {queueName: chart-runs, messageCount: "1"}
      authenticationRef: {name: ai-poc-img-servicebus}
```

## Probes

| Image | Port | Probes |
|---|---|---|
| frontend | 3001 | `GET /healthz` (nginx itself) |
| orc-api | 8001 | liveness `GET /health` (no network calls); readiness `GET /ready` (200 once Cosmos answers) |
| ui-api | 3000 | `GET /api/health` |
| worker, worker-large | none | startup `exec: test -f /tmp/worker-ready` (`WORKER_READY_FILE`, written once the models are in; allow ~15–20 min); liveness = the process |

## Models (worker only)

- **Where they live:** the Blob container `imaging-models`, with `manifest.json` plus `models/<name>/<version>/…`.
  The manifest holds each file's SHA-256 and size.
- **At start** (`RESOURCES_FROM_BLOB=true`): the worker downloads each missing or changed file, verifies it, and only
  then serves. `RESOURCES_REQUIRED=true` stops a worker that did not get them.
- **No Hugging Face downloads:** `HF_HUB_OFFLINE=1`.
- **Access:** the worker identity needs **Storage Blob Data Reader** on `imaging-models`.
- **What is in it:** 13 folders, about 5.4 GB in total: blank-junk, continuity, docling, encounter, hw,
  kv-extraction, layout_heron, ner, page-family, rapidocr, semantic-model, sequencing, signature_detr. A missing
  model never fails a chart: its stage falls back, and the run records which path it took.

**Publishing** is done from the monorepo by whoever has the models:

```bash
cd advantmed-imaging-pipeline/core-pipeline && source .venv/bin/activate
python ../utilities/publish_resources.py --all --version 2026-12-27 --dry-run
python ../utilities/publish_resources.py --all --version 2026-12-27
python ../utilities/publish_resources.py --list
```

A new version reaches the pods when they restart. To roll back, publish the old folder again.

## Building the images

The build context is each repo's `src/` (2026-12-31, the client DevOps layout):

```bash
cd aipoc-imaging-frontend/src && docker build -t ai-poc-img-frontend .
cd aipoc-imaging-service/src && docker build -f Dockerfile.api    -t ai-poc-img-orc-api .
cd aipoc-imaging-service/src && docker build -f Dockerfile.ui-api -t ai-poc-img-ui-api .
cd aipoc-imaging-service/src && docker build -f Dockerfile.worker -t ai-poc-img-worker .   # worker and worker-large
```

- **Settings:** one ConfigMap and one Secret per service, both loaded with `envFrom`.
  - **Secret** (or Key Vault through the CSI driver): only the names in the Secrets column above:
    `ServiceBusConnectionString`, `DocumentIntelligenceKey`, `OpenAiKey`, `OrchestratorApiKey`,
    `ReviewUiAuthSecret`, `ReviewUiLoginPassword`.
  - **ConfigMap:** every other line, including the per-environment `#{…}#` values (`CosmosEndpoint`,
    `StorageAccountName`, `WorkloadIdentityClientId`, endpoints, `BackendUrl`, `UiOrigin`, `CorePipelineUrls`).
    A `#{…}#` token means "differs per environment", not "secret".
  - Cosmos and Blob need no secret: workload identity signs in.
- **Workload identity:** orc-api, ui-api and both workers need the label `azure.workload.identity/use: "true"` and
  the bound service account.
- **Read-only root filesystem:** mount an emptyDir at each writable path (`/tmp`, plus the worker's two folders,
  plus `/etc/nginx/conf.d` on the frontend).

## Cosmos containers

`charts`, `pages`, `runs`, `manifest` and `ground_truth` are partitioned on `/chart_name`; `users` on `/id`; `metrics`
on `/period`. The Review UI keeps its data in these containers too: client and QA ground truth in `ground_truth`,
chart summaries, accuracy scores and LLM cost in `metrics`, users in `users`. There is nothing extra to create.
