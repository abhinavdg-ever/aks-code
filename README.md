# Advantmed Imaging: E2.0 AKS code

The two E2.0 repositories. The application code is copied from the monorepo
`advantmed-imaging-pipeline` and made Cosmos DB only as it is copied: every other database
backend, its driver, its settings and the admin store switch are left out (the Review UI's
`services/backend.py` and `store/factory.py` are AKS's own Cosmos-only versions). This repo adds
only what AKS needs: Dockerfiles, `.env.development` templates and this guide.

To run the four services on a local machine or VM without Docker, see [LOCAL_RUN.md](LOCAL_RUN.md).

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
  requirements-torch-cpu.txt  requirements-basic.txt  requirements-models.txt   full: worker
  Dockerfile.api  Dockerfile.ui-api  Dockerfile.worker
```

**Database: Cosmos DB only.** Every service sets `DB_BACKEND=cosmos` (the only value the code accepts), and the code holds no other database backend. Results live in Cosmos DB, page images and models in Azure Blob.

**Nothing is kept on local disk.** Every image sets `LOCAL_FILES=false`:
- There are no log, stats or cache files: logs go to stdout, run statistics to Cosmos (`run_usage`).
- The worker deletes a chart's working folder as soon as that chart finishes, even when it failed.
- Results live only in Cosmos DB and Blob.

Only two things touch the pod's disk:
- **While a chart runs**, its page images and the OCR JSON the stages pass along.
- **The model files** the worker downloads at start.

## The suggestions, one by one

### 1. Repository split

- **Status: done.**
- `aipoc-imaging-frontend` holds only the UI.
- The Review UI backend now lives at `aipoc-imaging-service/apps/review_ui_api`, with its own `requirements.txt` and `Dockerfile.ui-api`.
- It is an internal AKS service. The frontend's nginx proxies `/api/*` to it through `BACKEND_URL` (required; in the cluster `http://ai-poc-img-ui-api:3000`). No URL is baked into any image: every one comes from the environment.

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
- **Scratch:** set by `DATA_ROOT=/scratch/charts`, on the pod's ephemeral storage, and holding only the chart being run (it is deleted when the chart ends).
- **Logs:** go to stdout only (`LOG_TO_FILE=false`).
- **No VM addresses:** no VM IP, `host.docker.internal` or bind mounts. Playground targets come only from `CORE_PIPELINE_URLS` (empty = off).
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

The files hold no URLs, hostnames or resource names. Values come in two forms:
- **`#{Name}#`:** set per environment by the release pipeline's token replacement. That covers every endpoint, account name, service URL and secret; secrets can move to Key Vault later.
- **Anything else:** a setting that is the same in every environment (switches, queue names, worker counts).

All services read OS environment variables only.

## 5. Answers before the pipelines are built

### (a) Environment variables per service

The full lists are in the four `.env.development` files. Every `#{…}#` token:

| Service | Secrets | Per-environment values (not secret) |
|---|---|---|
| frontend | none | `BackendUrl`: the ui-api service URL, e.g. `http://ai-poc-img-ui-api:3000` |
| orc-api | `ServiceBusConnectionString`, `OrchestratorApiKey` | `CosmosEndpoint`, `StorageAccountName`, `WorkloadIdentityClientId` |
| ui-api | `ReviewUiAuthSecret`, `ReviewUiLoginPassword`, `OrchestratorApiKey` | `CosmosEndpoint`, `StorageAccountName`, `WorkloadIdentityClientId`, `UiOrigin` (the UI's https origin), `CorePipelineUrls` (`Dev=http://ai-poc-img-orc-api:8001`) |
| worker | `ServiceBusConnectionString`, `DocumentIntelligenceKey`, `OpenAiKey` | `CosmosEndpoint`, `StorageAccountName`, `WorkloadIdentityClientId`, `DocumentIntelligenceEndpoint`, `OpenAiEndpoint`, `OpenAiDeployment` (the LLM is off: `BLANK_JUNK_LLM=false`) |

### (b) Workers

**Yes, two worker deployments of one image:**

| Deployment | Queue | Behaviour | Starting replicas |
|---|---|---|---|
| `ai-poc-img-worker` | `chart-runs` | charts up to `LARGE_CHART_PAGES=100` pages | 3 |
| `ai-poc-img-worker-large` | `chart-runs-large` | its own queue first; when none waits, small charts from `chart-runs` (`SERVICEBUS_QUEUE_SPARE`) | 1 |

- Normal workers never take large charts.
- Each pod runs one chart at a time.
- On SIGTERM a pod finishes its current chart first, so give it a long termination grace period: about 30 minutes for `worker`, longer for `worker-large` (see Scaling with KEDA below).

Disk per pod:
- **Models:** about 5 GB (synced from Blob at start).
- **Scratch** (`/scratch/charts`): the chart being run (page images, OCR JSON, staging). It grows with page count and is deleted when the chart ends (`LOCAL_FILES=false`), so it only ever holds one chart.
  - worker: about **20 Gi**
  - worker-large: about **40 Gi**

  These sizes are estimates; check them on the first real charts.
- **Memory:** about 10-14 GB per worker pod, because the models are held in RAM.

#### Scaling with KEDA (suggested)

Nothing in these repos scales the workers: the replica counts above are where each deployment starts, and scaling belongs in the AKS manifests. The design fits **KEDA with its Azure Service Bus scaler**, one `ScaledObject` per worker deployment:

| | `ai-poc-img-worker` | `ai-poc-img-worker-large` |
|---|---|---|
| Scale on | message count of `chart-runs` | message count of **`chart-runs-large` only** (a trigger on its spare queue would add large pods for small charts) |
| `messageCount` (target per pod) | `1`: each pod runs one chart at a time | `1` |
| Min / max replicas | e.g. 1 / 6 | e.g. 1 / 2 |
| `terminationGracePeriodSeconds` | ~1800 | ~7200–10800 (a 500+ page chart can run past 30 minutes) |
| Pod resources | ~14 GiB RAM, ~20 Gi ephemeral disk | more RAM, ~40 Gi ephemeral disk |

How it plays out:
- **Routing:** the orchestrator API sends a chart of more than `LARGE_CHART_PAGES` pages to `chart-runs-large`, anything else (or an unknown page count) to `chart-runs`. Each chart is one Service Bus session, so one pod holds it.
- **Scale up:** a new pod first downloads about 5 GB of models from Blob, so it takes minutes before it serves. Keep at least one warm pod per deployment (`minReplicaCount: 1`) instead of scaling from zero.
- **Scale down:** KEDA removes a pod, the pod gets SIGTERM, finishes its current chart and exits. If the grace period runs out first, Kubernetes kills it mid-chart. The chart is not lost: its session lock expires and another pod runs it again from the start, so the time already spent is wasted. Hence the long grace periods.
- **Lock renewal:** a pod renews its session lock for up to `WORKER_LOCK_RENEW_HOURS` (6). A chart that runs longer than that loses its lock.

A sketch for the normal worker. The large one is the same with its own deployment, queue and limits:

```yaml
apiVersion: keda.sh/v1alpha1
kind: ScaledObject
metadata:
  name: ai-poc-img-worker
spec:
  scaleTargetRef:
    name: ai-poc-img-worker
  minReplicaCount: 1
  maxReplicaCount: 6
  cooldownPeriod: 600          # seconds with no messages before scaling down
  triggers:
    - type: azure-servicebus
      metadata:
        queueName: chart-runs
        messageCount: "1"
      authenticationRef:
        name: ai-poc-img-servicebus   # TriggerAuthentication: the Service Bus connection string secret, or workload identity
```

The numbers above are starting points. Check them against the memory test (`docs/API.md` in the monorepo, "The one-worker memory test") and real chart times.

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
- Replace every `#{…}#` with its value (the table in 5(a) lists them).
- A laptop has no workload identity, so switch to keys:
  - `COSMOS_AUTH=key` and add `COSMOS_KEY=…`;
  - `AZURE_STORAGE_AUTH=key` and add `AZURE_STORAGE_ACCOUNT_KEY=…`;
  - delete the `AZURE_CLIENT_ID` line.
- **Service Bus: use your own queues** (for example `SERVICEBUS_QUEUE=chart-runs-local`, plus `SERVICEBUS_QUEUE_LARGE` on the orc-api). On the Dev queues, a local worker would take Dev's charts.
- **ui-api only:**
  - `ALLOWED_ORIGINS=http://localhost:3001`
  - `CORE_PIPELINE_URLS=Local=http://ai-poc-img-orc-api:8001` (the container name)
  - `LOGIN_USERNAME` / `LOGIN_PASSWORD`: a local sign-in.

The frontend needs one setting:

```bash
cp aipoc-imaging-frontend/.env.development aipoc-imaging-frontend/.env.local
# in it: BACKEND_URL=http://ai-poc-img-ui-api:3000   (the ui-api container name)
```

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
docker run -d --name ai-poc-img-frontend --network aipoc -p 3001:3001 \
  --env-file .env.local ai-poc-img-frontend
```

Then open <http://localhost:3001>.

**Worker models.** Mounted at `./models`; see [Models](#models-worker-only). On Linux, the container user (uid 10001) must be able to write there: `sudo chown -R 10001 models`.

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

## Models (worker only)

The orc-api, ui-api and frontend load no models. The worker's weights are never in git or in the image. They live in `/app/core-pipeline/models/`, one folder per model, and come from Azure Blob.

### What the worker needs

| Folder in `models/` | Setting (default already set in `Dockerfile.worker`) | Used by | If it is missing |
|---|---|---|---|
| `hw/` | `HW_MODEL_PATH` | stage 1: handwriting / printed, rotation | fallback classifier, recorded as `hw_method=fallback` |
| `rapidocr/` | `RAPID_MODELS_DIR` | stage 4: Final OCR 1 | Final OCR 1 does not run (logged) |
| `docling/` | `DOCLING_ARTIFACTS_DIR` (default `models/docling`) | stage 4: Docling layout / tables | Final OCR 1 cannot run (`HF_HUB_OFFLINE=1`: nothing is fetched from Hugging Face) |
| `semantic-model/` | `SECTION_HEADER_MINILM_PATH` | stage 6: section headers | runs without the semantic filter (logged) |
| `layout_heron/` | `EXTRACTION_MODELS_ROOT` | stage 7: heading detector | runs without it (logged) |
| `kv-extraction/` | `EXTRACTION_MODELS_ROOT` | stage 7: key / value ranker | runs without it (logged) |
| `ner/gliner_medium-v2.1/` | `MEMBER_NER_MODELS_PATH`, `MEMBER_NER_MODEL_ID=gliner_medium` | stage 9: member names | rules only: no page can be wrong-member, so no chart is ever Rejected |
| `blank-junk/` | `BLANK_JUNK_MODEL_DIR` | stages 3 and 8: blank / junk | keywords alone |
| `page-family/page-leaf/` | `PAGE_LEAF_MODEL_DIR` | stage 10: page type | keywords alone |
| `encounter/` | `ENCOUNTER_MODEL_DIR` | stage 13: encounter type | rules alone |
| `continuity/clue_model/`, `continuity/text_model/` | `CONTINUITY_MODEL_DIR`, `TEXT_MODEL_DIR` | stage 13: document continuity (always the hybrid) | rules alone |
| `sequencing/v9/` (`model.joblib` + `seam/`) | `SEQUENCING_MODEL_DIR` | stage 14: page sequencing (v9) | scan order |

In total that is about 3-5 GB. A missing model never fails a chart: the stage falls back, and the run records which path it took.

### How the worker gets them

With `RESOURCES_FROM_BLOB=true` (already set in `apps/worker/.env.development`), at every start and before taking its first chart, the worker:
1. reads `manifest.json` from the Blob container `RESOURCES_CONTAINER` (`imaging-models`), in the same storage account as the charts (`AZURE_STORAGE_*`);
2. downloads every file that is missing locally or differs, into `models/<name>/`;
3. checks each file's SHA-256 and size against the manifest before moving it into place. A mismatch is refused and the old file kept.

Files that have not changed are not downloaded again (the hashes are cached in `models/.resources-state.json`).
- If Blob cannot be reached, the worker starts with whatever is on disk.
- `RESOURCES_MODELS=hw,ner,...` limits a pod to some models (default: all).
- A newly published version takes effect when the pod restarts.

The container's layout:

```
imaging-models/
  manifest.json                      live version of each model, with SHA-256 + size of every file
  models/<name>/<version>/...        e.g. models/ner/v1/gliner_medium-v2.1/...
  canon/<version>/*.json             keyword canon (only read with RESOURCES_CANON_FROM_BLOB=true; else the copy in the image)
```

### On AKS

- **Access:** the worker's workload identity needs **Storage Blob Data Reader** on `imaging-models`, as well as its access to the chart container.
- **Where they land:** mount `/app/core-pipeline/models` as an `emptyDir` of about 10 Gi. Each new pod then downloads the set once (a few minutes) before taking a chart.
- **To skip the download on every start:** mount a persistent volume per pod instead. Later starts then only check hashes and fetch what changed.

### Publishing a model (once, by whoever trains it, not by DevOps)

The publish tool is in the monorepo, not in this repo. Run it from a machine with the model folder and write access to the storage account:

```bash
cd advantmed-imaging-pipeline/core-pipeline && source .venv/bin/activate
python ../utilities/publish_resources.py --list                                     # what is live
python ../utilities/publish_resources.py --model ner --version v1 --dry-run         # list only
python ../utilities/publish_resources.py --model ner --version v1                   # models/ner -> Blob
python ../utilities/publish_resources.py --model page-family --version v4 --from /data/page-family
```

Do this for each folder in the table: `hw`, `rapidocr`, `docling`, `semantic-model`, `layout_heron`, `kv-extraction`, `ner`, `blank-junk`, `page-family`, `encounter`, `continuity`, `sequencing`.
- The manifest always points at the version published last.
- To roll back, publish the old folder again.
- Two people publishing at once never overwrite each other's manifest.

### Check what a worker would get, or run without Blob

```bash
# into a scratch folder, with the worker image and your .env.local
docker run --rm --env-file apps/worker/.env.local ai-poc-img-worker \
  python -m common.resources sync --dest /tmp/check
```

To run without Blob (for example locally), put the folders above into the mounted `./models` and set `RESOURCES_FROM_BLOB=false`.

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
- **Nothing on the node's disk at all.** An `emptyDir` with `medium: Memory` at `/scratch/charts` keeps even the running chart's files in RAM, which costs that much more pod memory. The models folder can be mounted the same way, but that is another 3-5 GB of RAM.
- **Signals.** Each `CMD` is in exec form, so the process is PID 1 and gets SIGTERM directly.
  - The APIs drain within 30 s.
  - The worker finishes its current chart, hence the long grace period.
- **Settings.** Every setting is an environment variable, from the service's `.env.development`. Non-secret lines go in a ConfigMap; `#{…}#` lines go in Secrets / Key Vault.
- **Behind a proxy.** Both APIs start uvicorn with `--proxy-headers`, so the ingress or nginx `X-Forwarded-*` headers are honoured.
- **Workload identity.** Pods that use Cosmos or Blob need the label `azure.workload.identity/use: "true"` and the service account bound to the identity (`AZURE_CLIENT_ID`): orc-api, ui-api and both workers.

## Open items

1. **Every model folder must be in Blob (`imaging-models`) before the workers start** (see [Models](#models-worker-only)). Publish with the monorepo's `utilities/publish_resources.py --model <name> --version <v>`. The folders are `hw`, `blank-junk`, `rapidocr`, `docling`, `semantic-model`, `ner`, `page-family`, `encounter`, `continuity`, `sequencing`, `kv-extraction` and `layout_heron`. With `HF_HUB_OFFLINE=1`, a missing folder is not downloaded, so the stage that needs it falls back or runs without its model.
2. **Optional: a lighter `Dockerfile.api`.** Making `apps/worker/runner.py` import its stage modules lazily, and moving `STAGE_NAMES` / `resolve_stage` to a light module, would remove opencv, pytesseract, Pillow, numpy and pandas from the API image.
3. **`CLIENT_VIEW=true` on the UI API** shows the client's copy: Final values only. Set it to `false` for the full review view.

**Cosmos only: what the Review UI keeps where.** All of it lives in the existing containers, so there is nothing new to create.

| Data | Container | Documents |
|---|---|---|
| client ground truth | `ground_truth` | `page-<n>` and `chart` |
| QA ground truth | `ground_truth` | `qa-<n>` (never read as client ground truth) |
| confidence calibration | `metrics` | partition `confidence_calibration`, one document per feature |
| users | `users` | one document per user |
