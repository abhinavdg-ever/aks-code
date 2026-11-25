# Advantmed Imaging: E2.0 AKS code

The two E2.0 repositories. The application code is taken unchanged from the monorepo
`advantmed-imaging-pipeline` (as of 2026-11-25). This repo adds only what AKS needs: Dockerfiles,
`.env.development` templates and this guide.

| Service | Repo | Type | DNS | Source path | Azure services |
|---|---|---|---|---|---|
| ai-poc-img-frontend | `aipoc-imaging-frontend` | Frontend (UI) | ai-img-dev-e2.advantmed.com | `/` | none directly (calls the UI API); later SSO |
| ai-poc-img-orc-api | `aipoc-imaging-service` | API (orchestrator) | ai-img-orc-api-dev-e2.advantmed.com | `/apps/orchestrator_api` | Blob, Cosmos DB, Service Bus (publish) |
| ai-poc-img-ui-api | `aipoc-imaging-service` | API (Review UI backend) | internal service only | `/apps/review_ui_api` | Blob (page images), Cosmos DB; later SSO |
| ai-poc-img-worker | `aipoc-imaging-service` | Worker | NA | `/apps/worker` | Blob, Cosmos DB, Service Bus (consume), Azure OpenAI, Document Intelligence |

```
aipoc-imaging-frontend/              React / Vite + nginx only
  src/ public/ index.html package*.json tsconfig.json vite.config.ts nginx.conf.template
  Dockerfile  .env.development
aipoc-imaging-service/               every backend API and the worker
  apps/orchestrator_api/             FastAPI orchestrator       (+ .env.development)
  apps/worker/                       queue worker + the stage chain (+ .env.development)
  apps/review_ui_api/app/            Review UI API (FastAPI)     (+ requirements.txt, .env.development)
  common/ modules/ resources/        pipeline code and canons, shared by the orchestrator API and the worker
  requirements-api.txt               slim: orchestrator API
  requirements-basic.txt  requirements-models.txt   full: worker
  Dockerfile.api  Dockerfile.ui-api  Dockerfile.worker
```

**Database: Cosmos DB only.** Every service sets `DB_BACKEND=cosmos`, and nothing sets `DATABASE_URL`.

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
  - Making those imports lazy in the monorepo would drop the five packages (see open item 2).
- **`Dockerfile.worker`:** the only image with the full ML stack and tesseract. The worker and the large-chart worker share it.
- **What goes away:** the monorepo's root `Dockerfile` and `docker-compose.yml` are not part of these repos.

### 3. AKS runtime, no VM assumptions

- **Models:**
  - Loaded from Azure Blob at worker start. The container is `imaging-models`, with a `manifest.json` that carries each file's SHA-256 (code in `common/resources.py`). The worker sets `RESOURCES_FROM_BLOB=true`.
  - They are copied into `models/` (about 5 GB; it must be writable), and `HF_HUB_OFFLINE=1` stops any download from Hugging Face.
  - Every model folder has to be published first (open item 1).
- **Scratch:** set by `DATA_ROOT=/scratch/charts`, on the pod's ephemeral storage.
- **Logs:** go to stdout only (`LOG_TO_FILE=false`).
- **No VM addresses:** no `172.20.4.170`, `host.docker.internal` or bind mounts.
  - The Playground calls the orchestrator API at `http://ai-poc-img-orc-api:8001`.
  - The frontend calls the UI API at `http://ai-poc-img-ui-api:3000`.
- **Credentials:**
  - Cosmos and Blob use AKS workload identity (`COSMOS_AUTH=entra`, `AZURE_STORAGE_AUTH=entra`, i.e. `DefaultAzureCredential`).
  - Service Bus, Document Intelligence and OpenAI use keys or connection strings (the `#{…}#` secrets).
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

All services read OS environment variables only.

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

**Yes, two worker deployments of one image:**

| Deployment | Queue | Behaviour | Starting replicas |
|---|---|---|---|
| `ai-poc-img-worker` | `chart-runs` | charts up to `LARGE_CHART_PAGES=100` pages | 3 |
| `ai-poc-img-worker-large` | `chart-runs-large` | its own queue first; when none waits, small charts from `chart-runs` (`SERVICEBUS_QUEUE_SPARE`) | 1 |

- Normal workers never take large charts.
- Each pod runs one chart at a time.
- On SIGTERM a pod finishes its current chart first, so give it a long termination grace period (about 30 minutes).

Disk per pod:
- **Models:** about 5 GB (synced from Blob at start).
- **Scratch:** chart images, OCR JSON and staging, and it grows with page count.
  - worker: about **20 Gi**
  - worker-large: about **40 Gi**

  These sizes are estimates; check them on the first real charts.
- **Memory:** about 10-14 GB per worker pod, because the models are held in RAM.

### (c) Health endpoints

| Service | Liveness / readiness | Notes |
|---|---|---|
| orc-api | liveness `GET /health`, readiness `GET /ready` | `/health`: always 200 while serving, lists which pieces are configured, calls nothing over the network. `/ready`: 200 once Cosmos answers, else 503. |
| ui-api | `GET /api/health` | 200 `{"status":"ok"}`, with no database call |
| frontend | `GET /healthz` | nginx answers 200 itself, with no backend call |
| worker | none (no HTTP) | Liveness is the process itself. |

## Run locally

Each image runs as a plain container on a shared Docker network, with no compose. Docker Desktop
(Mac or Windows) or Docker on Linux is enough. The container names match the AKS service names,
so the in-cluster URLs in `.env.development` work unchanged.

**1. Settings: one `.env.local` per service** (git-ignored, never committed):

```bash
cp aipoc-imaging-service/apps/orchestrator_api/.env.development aipoc-imaging-service/apps/orchestrator_api/.env.local
cp aipoc-imaging-service/apps/review_ui_api/.env.development    aipoc-imaging-service/apps/review_ui_api/.env.local
cp aipoc-imaging-service/apps/worker/.env.development           aipoc-imaging-service/apps/worker/.env.local
```

In each `.env.local`:
- Replace every `#{…}#` and `<…>` with the Dev value.
- A laptop has no workload identity, so switch to keys:
  - `COSMOS_AUTH=key` and add `COSMOS_KEY=…`;
  - `AZURE_STORAGE_AUTH=key` and add `AZURE_STORAGE_ACCOUNT_KEY=…`;
  - delete the `AZURE_CLIENT_ID` line.
- **Service Bus: use your own queues** (for example `SERVICEBUS_QUEUE=chart-runs-local`, plus `SERVICEBUS_QUEUE_LARGE` on the orc-api). On the Dev queues, a local worker would take Dev's charts.
- **ui-api only:**
  - `ALLOWED_ORIGINS=http://localhost:3001`
  - `CORE_PIPELINE_URLS=Local=http://ai-poc-img-orc-api:8001`
  - `LOGIN_USERNAME` / `LOGIN_PASSWORD`: a local sign-in.

The frontend needs no file, because its default `BACKEND_URL` already names the ui-api container.

**2. Build and start** (the worker image is large, so its first build takes a while):

```bash
docker network create aipoc

cd aipoc-imaging-service
docker build -f Dockerfile.api    -t ai-poc-img-orc-api .
docker build -f Dockerfile.ui-api -t ai-poc-img-ui-api .
docker build -f Dockerfile.worker -t ai-poc-img-worker .

docker run -d --name ai-poc-img-orc-api --network aipoc -p 8001:8001 \
  --env-file apps/orchestrator_api/.env.local ai-poc-img-orc-api
docker run -d --name ai-poc-img-ui-api  --network aipoc -p 3000:3000 \
  --env-file apps/review_ui_api/.env.local ai-poc-img-ui-api
mkdir -p models
docker run -d --name ai-poc-img-worker  --network aipoc --stop-timeout 1800 \
  -v "$PWD/models:/app/core-pipeline/models" \
  --env-file apps/worker/.env.local ai-poc-img-worker

cd ../aipoc-imaging-frontend
docker build -t ai-poc-img-frontend .
docker run -d --name ai-poc-img-frontend --network aipoc -p 3001:3001 ai-poc-img-frontend
```

Then open <http://localhost:3001>.

**Worker models.** `RESOURCES_FROM_BLOB=true` downloads them into `./models` on the first start (about 5 GB), and later starts reuse them. To use model folders you already have instead, put them in `./models` and set `RESOURCES_FROM_BLOB=false`. On Linux, the container user (uid 10001) must be able to write to `./models`: `sudo chown -R 10001 models`.

**3. Check**

```bash
curl -fsS localhost:8001/health        # orc-api: what is configured
curl -fsS localhost:8001/ready         # orc-api: 200 once Cosmos answers
curl -fsS localhost:3000/api/health    # ui-api
curl -fsS localhost:3001/healthz       # frontend
docker logs -f ai-poc-img-worker       # the worker (stdout only)
```

**Run a chart.** Send it to the local orc-api, with `X-API-Key` set to its `ORCHESTRATOR_API_KEY`:

```bash
curl -X POST localhost:8001/api/charts/run -H 'Content-Type: application/json' -H "X-API-Key: $KEY" \
  -d '{"input_type":"blob","container_name":"imaging-pipeline","input_path":"<blob folder>","chart_name":"<chart>"}'
```

The local worker takes it from your queue and writes the results to the Cosmos database in `.env.local`. To start one from the UI instead, use the Playground (admin).

**Stop / rebuild**

```bash
docker rm -f ai-poc-img-frontend ai-poc-img-ui-api ai-poc-img-orc-api ai-poc-img-worker
```

After a code change, rebuild that image and run its `docker run` line again. On stop, the worker
finishes its current chart first (`--stop-timeout 1800`).

## For the Helm chart

There is no docker-compose, because each image is built on its own and the Helm chart runs it.

**Builds.** The build context is each repo's root:

```bash
cd aipoc-imaging-frontend && docker build -t ai-poc-img-frontend .
cd aipoc-imaging-service  && docker build -f Dockerfile.api    -t ai-poc-img-orc-api .
cd aipoc-imaging-service  && docker build -f Dockerfile.ui-api -t ai-poc-img-ui-api .
cd aipoc-imaging-service  && docker build -f Dockerfile.worker -t ai-poc-img-worker .   # worker and worker-large
```

**Images:**

| Image | Port | Probes | Runs as | Writable at run time | Grace period |
|---|---|---|---|---|---|
| frontend | 3001 | `GET /healthz` | 101:101 | `/etc/nginx/conf.d`, `/tmp` | default |
| orc-api | 8001 | liveness `GET /health`, readiness `GET /ready` | 10001:10001 | `/tmp` | default |
| ui-api | 3000 | `GET /api/health` | 10001:10001 | `/tmp` | default |
| worker, worker-large | none | none (the process) | 10001:10001 | `/app/core-pipeline/models` (~5 GB), `/scratch/charts` (20 Gi / 40 Gi), `/tmp` | about 1800 s |

**Running them:**
- **Non-root.** Every image sets a numeric `USER`, so `runAsNonRoot: true` works with no `runAsUser` override.
- **Read-only root filesystem.** If `readOnlyRootFilesystem: true` is set, mount an `emptyDir` at each writable path above. Otherwise nothing needs mounting; worker disk then counts against ephemeral storage, so request it.
- **Signals.** Each `CMD` is in exec form, so the process is PID 1 and gets SIGTERM directly.
  - The APIs drain within 30 s.
  - The worker finishes its current chart, hence the long grace period.
- **Settings.** Every setting is an environment variable, from the service's `.env.development`. Non-secret lines go in a ConfigMap; `#{…}#` lines go in Secrets / Key Vault.
- **Behind a proxy.** Both APIs start uvicorn with `--proxy-headers`, so the ingress or nginx `X-Forwarded-*` headers are honoured.
- **Workload identity.** Pods that use Cosmos or Blob need the label `azure.workload.identity/use: "true"` and the service account bound to the identity (`AZURE_CLIENT_ID`): orc-api, ui-api and both workers.

## Open items

1. **Every model folder must be in Blob (`imaging-models`) before the workers start.** Publish with the monorepo's `utilities/publish_resources.py --model <name> --version <v>`. The folders are `hw`, `blank-junk`, `rapidocr`, `docling`, `semantic-model`, `ner`, `page-family`, `encounter`, `continuity`, `sequencing`, `kv-extraction` and `layout_heron`. With `HF_HUB_OFFLINE=1`, a missing folder is not downloaded, so the stage that needs it falls back or runs without its model.
2. **Optional: a lighter `Dockerfile.api`.** Making `apps/worker/runner.py` import its stage modules lazily, and moving `STAGE_NAMES` / `resolve_stage` to a light module, would remove opencv, pytesseract, Pillow, numpy and pandas from the API image.
3. **`CLIENT_VIEW=true` on the UI API** shows the client's copy: Final values only. Set it to `false` for the full review view.

**Cosmos only: what the Review UI keeps where.** All of it lives in the existing containers, so there is nothing new to create.

| Data | Container | Documents |
|---|---|---|
| client ground truth | `ground_truth` | `page-<n>` and `chart` |
| QA ground truth | `ground_truth` | `qa-<n>` (never read as client ground truth) |
| confidence calibration | `metrics` | partition `confidence_calibration`, one document per feature |
| users | `users` | one document per user |
