# Advantmed Imaging: E2.0 AKS code

The two E2.0 repositories, built from the monorepo `advantmed-imaging-pipeline` (synced on
2026-11-25; the commit is in `SYNCED_FROM.txt`). The application code is the same as the monorepo's.
This folder adds only what AKS needs: Dockerfiles, `.env.development` templates, Kubernetes
reference manifests and this guide.

| Service | Repo | Type | DNS | Source path | Azure services |
|---|---|---|---|---|---|
| ai-poc-img-frontend | `aipoc-imaging-frontend` | Frontend (UI) | ai-img-dev-e2.advantmed.com | `/` | none directly (calls the UI API); later SSO |
| ai-poc-img-orc-api | `aipoc-imaging-service` | API (orchestrator) | ai-img-orc-api-dev-e2.advantmed.com | `/apps/orchestrator_api` | Blob, Cosmos DB, Service Bus (publish) |
| ai-poc-img-ui-api | `aipoc-imaging-service` | API (Review UI backend) | internal service only | `/apps/review_ui_api` | Blob (page images), Cosmos DB; later SSO |
| ai-poc-img-worker | `aipoc-imaging-service` | Worker | NA | `/apps/worker` | Blob, Cosmos DB, Service Bus (consume), Azure OpenAI, Document Intelligence |

```
aipoc-imaging-frontend/              React / Vite + nginx only
  src/ public/ index.html package*.json tsconfig.json vite.config.ts nginx.conf.template
  Dockerfile  .env.development  k8s/frontend.yaml
aipoc-imaging-service/               every backend API and the worker
  apps/orchestrator_api/             FastAPI orchestrator       (+ .env.development)
  apps/worker/                       queue worker + the stage chain (+ .env.development)
  apps/review_ui_api/app/            Review UI API (FastAPI)     (+ requirements.txt, .env.development)
  common/ modules/ resources/        pipeline code and canons, shared by the orchestrator API and the worker
  requirements-api.txt               slim: orchestrator API
  requirements-basic.txt  requirements-models.txt   full: worker
  Dockerfile.api  Dockerfile.ui-api  Dockerfile.worker
  k8s/  orc-api.yaml ui-api.yaml worker.yaml env_to_k8s.py generated/
tools/sync_from_monorepo.sh          refresh the code from the monorepo
```

**Database: Cosmos DB only.** Every service sets `DB_BACKEND=cosmos`, and nothing sets `DATABASE_URL`.

## Keeping the code current

```bash
tools/sync_from_monorepo.sh            # default source: ../advantmed-imaging-pipeline
```

- The script copies only files that git tracks in the monorepo: application code, canons and requirements. No weights, logs, scratch files or `.env` come across.
- Each synced folder is mirrored, so a file deleted upstream is deleted here too.
- It never touches the files this folder owns: `Dockerfile.*`, `.env.development`, `k8s/`, `requirements-api.txt` and the READMEs.
- Code changes are made in the monorepo, then synced. Nothing here is edited by hand except the AKS files.

## The suggestions, one by one

### 1. Repository split

- **Status: done.**
- `aipoc-imaging-frontend` holds only the UI.
- The Review UI backend now lives at `aipoc-imaging-service/apps/review_ui_api`, with its own `requirements.txt` and `Dockerfile.ui-api`.
- It is an internal AKS service. The frontend's nginx proxies `/api/*` to it through `BACKEND_URL`, set to `http://ai-poc-img-ui-api:3000`.

### 2. Dockerfiles and image size

- **Frontend:** Node builds the UI, then nginx serves it.
- **`Dockerfile.ui-api`:** a light image, with no torch, no models and no tesseract.
- **`Dockerfile.api`:**
  - A light image with no torch, transformers, Docling, GLiNER, weights or tesseract binary.
  - It does keep opencv-headless, pytesseract, Pillow, numpy and pandas. The API imports the stage registry (`apps/worker/runner.py`), and that file imports every stage module at load time.
  - The build fails if the API cannot import with this package set; this was checked on 2026-11-25.
  - Making those imports lazy in the monorepo would drop the five packages (see open item 3).
- **`Dockerfile.worker`:** the only image with the full ML stack and tesseract. The worker and the large-chart worker share it.
- **What goes away:** the monorepo's root `Dockerfile` and `docker-compose.yml` are not part of these repos.

### 3. AKS runtime, no VM assumptions

- **Models:**
  - Loaded from Azure Blob at worker start. The container is `imaging-models`, with a `manifest.json` that carries each file's SHA-256 (code in `common/resources.py`). The worker sets `RESOURCES_FROM_BLOB=true`.
  - They are copied into `models/`, an `emptyDir` of about 5 GB, and `HF_HUB_OFFLINE=1` stops any download from Hugging Face.
  - Every model folder has to be published first (open item 1).
- **Scratch:** set by `DATA_ROOT=/scratch/charts`, an `emptyDir` on the pod's ephemeral disk.
- **Logs:** go to stdout only (`LOG_TO_FILE=false`).
- **No VM addresses:** no `172.20.4.170`, `host.docker.internal` or bind mounts.
  - The Playground calls the orchestrator API at `http://ai-poc-img-orc-api:8001`.
  - The frontend calls the UI API at `http://ai-poc-img-ui-api:3000`.
- **Credentials:**
  - Cosmos and Blob use AKS workload identity (`COSMOS_AUTH=entra`, `AZURE_STORAGE_AUTH=entra`, i.e. `DefaultAzureCredential`).
  - Service Bus, Document Intelligence and OpenAI use keys or connection strings from Secrets.
- **Images:** all three Python images run as a non-root user (uid 10001).

### 4. `.env.development`

There is one per service:
- `aipoc-imaging-frontend/.env.development`
- `aipoc-imaging-service/apps/orchestrator_api/.env.development`
- `aipoc-imaging-service/apps/worker/.env.development`
- `aipoc-imaging-service/apps/review_ui_api/.env.development`

Values come in three forms:
- **`#{Name}#`:** a secret. The pipeline's token replacement fills it in now, and Key Vault can later.
- **`<name>`:** a Dev resource name that is not secret but still needs filling in, such as the Cosmos account, storage account or workload-identity client id.
- **Anything else:** a final Dev value.

All services read OS environment variables only. `k8s/env_to_k8s.py` turns a `.env.development` file into a ConfigMap (plain values) and a Secret (the `#{…}#` lines). Examples are in `k8s/generated/`.

## 5. Answers before the pipelines are built

### (a) Environment variables per service

The full lists are in the four `.env.development` files. The secrets are:

| Service | Secrets (`#{…}#`) |
|---|---|
| frontend | none: `BACKEND_URL` only |
| orc-api | `ServiceBusConnectionString`, `OrchestratorApiKey` |
| ui-api | `ReviewUiAuthSecret`, `ReviewUiLoginPassword`, `OrchestratorApiKey` |
| worker | `ServiceBusConnectionString`, `DocumentIntelligenceKey`, `OpenAiKey` |

Dev values still to fill in (not secret):
- the Cosmos endpoint;
- the storage account name;
- the workload-identity client id;
- the Document Intelligence endpoint;
- the OpenAI endpoint and deployment (the LLM is off: `BLANK_JUNK_LLM=false`).

### (b) Workers

**Yes, two Deployments of one image:**

| Deployment | Queue | Behaviour | Starting replicas |
|---|---|---|---|
| `ai-poc-img-worker` | `chart-runs` | charts up to `LARGE_CHART_PAGES=100` pages | 3 |
| `ai-poc-img-worker-large` | `chart-runs-large` | its own queue first; when none waits, small charts from `chart-runs` (`SERVICEBUS_QUEUE_SPARE`) | 1 |

- Normal workers never take large charts.
- Each pod runs one chart at a time.
- On SIGTERM a pod finishes its current chart, so `terminationGracePeriodSeconds` is 1800.

Disk per pod:
- **Models:** about 5 GB, in an `emptyDir` with an 8 Gi limit.
- **Scratch:** chart images, OCR JSON and staging, and it grows with page count.
  - worker: about **20 Gi**
  - worker-large: about **40 Gi**

  These sizes are estimates; check them on the first real charts.
- **Memory:** about 10-14 GB per worker pod, because the models are held in RAM.

### (c) Health endpoints

| Service | Liveness / readiness | Notes |
|---|---|---|
| orc-api | `GET /health` | Always 200 while serving. Lists which pieces are configured; nothing is called over the network. `GET /ready` exists but must not be used yet (open item 2). |
| ui-api | `GET /api/health` | 200 `{"status":"ok"}`, with no database call |
| frontend | `GET /` | nginx serves `index.html` |
| worker | none (no HTTP) | Liveness is the process itself. |

## Open items

These are monorepo code changes, to be made there and then synced.

1. **Publish every model folder to Blob before the workers start.** Use `utilities/publish_resources.py --model <name> --version <v>`. The folders are `hw`, `blank-junk`, `rapidocr`, `docling`, `semantic-model`, `ner`, `page-family`, `encounter`, `continuity`, `sequencing`, `kv-extraction` and `layout_heron`. With `HF_HUB_OFFLINE=1`, a missing folder is not downloaded, so the stage that needs it falls back or runs without its model.
2. **`/ready` of the orchestrator returns 503 on Cosmos-only.** After pinging Cosmos it lists the `pipeline_stage` rows with SQL that the Cosmos store does not implement (`common/db/__init__.py: list_stages`). It is a small fix. Until then the probes use `/health`.
3. **Two Review UI features still store only in Postgres:**
   - confidence calibration (`confidence_calibration`);
   - QA ground truth (`qa_ground_truth`, Manual Review and the testing user's QA column).

   On Cosmos-only, calibration stays off (raw confidences) and QA values are neither saved nor shown. They need Cosmos containers to work.
4. **Optional: a lighter `Dockerfile.api`.** Making `apps/worker/runner.py` import its stage modules lazily, and moving `STAGE_NAMES` / `resolve_stage` to a light module, would remove opencv, pytesseract, Pillow, numpy and pandas from the API image.
5. **`CLIENT_VIEW=true` on the UI API** shows the client's copy: Final values only. Set it to `false` for the full review view.
6. **Cosmos and Blob setup (once per environment):**
   - Create database `imaging` and its seven containers (the monorepo: `utilities/cosmos_containers.py create`, or its `infra/main.bicep`, which is kept out of git), with these partition keys:
     - `/chart_name`: `charts`, `pages`, `runs`, `ground_truth`, `manifest`
     - `/id`: `users`
     - `/period`: `metrics`
   - The services do not create them, and the Blob container `imaging-models` must exist for the model sync.
   - With Cosmos-only, the Postgres `schema/` is not needed.
7. **Roles for the workload identity:**
   - Cosmos DB Built-in Data Contributor on the account;
   - Storage Blob Data Contributor on `imaging-pipeline`;
   - Storage Blob Data Reader on `imaging-models`.
