# Responses to the AKS / E2.0 review (2026-12-27)

Answers to both review notes: the E2.0 structure note and the Cursor suggestions. Each point says what is
done, where it lives, and what is still open.

---

## Part A. E2.0 structure note

### 1. Repository split (frontend vs service): done
- `aipoc-imaging-frontend` holds only the React / Vite UI and its Nginx (`Dockerfile`, `nginx.conf.template`).
- The Review UI API is in `aipoc-imaging-service/src/apps/review_ui_api`, with its own `requirements.txt` and
  `Dockerfile.ui-api`.
- The Review UI API can stay an internal AKS service. Nginx reaches it through the runtime `BACKEND_URL`, so it needs
  no external DNS.

### 2. Dockerfiles and image size: done
| Image | Dockerfile | Installs |
|---|---|---|
| ai-poc-img-orc-api | `Dockerfile.api` | `requirements-api.txt` only: fastapi, uvicorn, pydantic, python-dotenv, azure-cosmos, azure-servicebus, azure-storage-blob, azure-identity. No torch, models, Tesseract, OpenCV, Pillow, NumPy or Pandas |
| ai-poc-img-ui-api | `Dockerfile.ui-api` | the Review UI API's own `requirements.txt`. No torch, models or Tesseract |
| ai-poc-img-worker / -worker-large | `Dockerfile.worker` | torch (CPU), `requirements-models.txt`, Tesseract: the only heavy image |

- There is no root `Dockerfile` and no `docker-compose.yml` in the deployment repos.
- The orchestrator API no longer imports any worker stage module. The stage names now live in
  `apps/worker/stage_names.py`, and a test fails if the API ever loads a worker package again.

### 3. AKS runtime (no VM assumptions): done
- **Hosts:** there is no VM IP and no `host.docker.internal` anywhere in the code. Every address comes from the
  environment.
- **Playground targets:** come only from `CORE_PIPELINE_URLS`; empty turns it off.
- **Models:** downloaded from Azure Blob when the pod starts (`RESOURCES_FROM_BLOB=true`, container
  `imaging-models`), then checked against their SHA-256 hashes. `RESOURCES_REQUIRED=true` stops a worker that did not
  get them.
- **Scratch:** `DATA_ROOT=/scratch/charts`. It holds only the chart being run and is deleted when that chart ends,
  whether it succeeded or failed.
- **Logs:** go to stdout (`LOG_TO_FILE=false`). `LOCAL_FILES=false` means no debug files and no file logs.

### 4. Environment configuration: done
One `.env.development` per service, with Dev non-secret values filled in and every key, password or connection string
as a `#{SecretName}#` placeholder:
- `aipoc-imaging-frontend/src/.env.development`
- `aipoc-imaging-service/src/apps/orchestrator_api/.env.development`
- `aipoc-imaging-service/src/apps/review_ui_api/.env.development`
- `aipoc-imaging-service/src/apps/worker/.env.normal.development` (worker.normal) and `.env.large.development` (worker.large): the same settings except the queue lines

All settings are read from OS environment variables at run time, so Key Vault can supply them later with no code
change.

### 5. Details to confirm
**(a) Environment variables per service:** the `.env*.development` files above are the complete lists.

**(b) Worker deployments and scratch: yes, two deployments.**

| Service Name | Repo | Type | DNS |
|---|---|---|---|
| ai-poc-img-frontend | aipoc-imaging-frontend | Frontend (UI) | ai-img-dev-e2.advantmed.com |
| ai-poc-img-orc-api | aipoc-imaging-service | API (Orchestrator) | ai-img-orc-api-dev-e2.advantmed.com |
| ai-poc-img-ui-api | aipoc-imaging-service | API (Review UI Backend) | internal only (via `BACKEND_URL`) |
| ai-poc-img-worker | aipoc-imaging-service | Worker | NA |
| **ai-poc-img-worker-large** | aipoc-imaging-service | Worker (large charts) | NA |

| | worker | worker-large |
|---|---|---|
| Image | `Dockerfile.worker` | same image |
| Reads | `SERVICEBUS_QUEUE=chart-runs` | `SERVICEBUS_QUEUE=chart-runs-large`, plus `SERVICEBUS_QUEUE_SPARE=chart-runs` (takes small charts when no large one waits) |
| Charts | up to 100 pages (`LARGE_CHART_PAGES`) | over 100 pages |
| Scratch (`/scratch/charts`, emptyDir) | about 20 Gi | about 40 Gi |
| Models (`/app/core-pipeline/models`, emptyDir) | about 10 Gi | about 10 Gi |
| Memory | about 10–14 GB | about 10–14 GB |
| Shutdown grace period | about 1800 s | about 7200–10800 s |

Both Service Bus queues need **sessions enabled**: one session per chart.

**(c) Health endpoints**

| Service | Liveness | Readiness / startup |
|---|---|---|
| ai-poc-img-orc-api (8001) | `GET /health`: process only, no network calls | `GET /ready`: 200 once Cosmos answers, else 503 |
| ai-poc-img-ui-api (3000) | `GET /api/health` | `GET /api/health` |
| ai-poc-img-frontend (3001) | `GET /healthz` (answered by Nginx itself) | `GET /healthz` |
| worker / worker-large | the process (no HTTP port) | **startup probe:** `exec: test -f /tmp/worker-ready`. The worker writes that file (`WORKER_READY_FILE`) only after the models are downloaded and checked. Allow about 15–20 min (`failureThreshold × periodSeconds`) |

---

## Part B. Cursor suggestions

| Suggestion | Status |
|---|---|
| Remove PostgreSQL from `common/config.py`, Cosmos only | **Done.** Only `DB_BACKEND=cosmos` is accepted, and it is the default. There is no `DATABASE_URL`, `_psycopg_url` or psycopg in the AKS repos; the note was from an older copy |
| Local files on a bounded emptyDir, cleaned after every chart and on failure | **Done.** The chart folder is deleted in a `finally` block. On SIGTERM the worker finishes the current chart, cleans up, then exits; if the pod is killed, the emptyDir goes with it |
| Lighter orchestrator dependencies | **Done** (see A.2) |
| Pin dependencies reproducibly | **Open.** We will generate exact-version lock files, with hashes, from the tested images. See the open questions |
| Profile small, 100-page, 500-page and worst-case TIFF charts | **Tooling built.** The one-worker memory test (`MEMORY_PROFILE=true`) records RSS and the container's memory at each stage's peak, memory per chart, the MB each model load adds, and duration. The runs on those chart sizes come next |
| Concurrency limits from measured memory | One chart per worker pod; `STAGE_WORKERS=4` threads within a chart. Scale by pods, not by charts per pod |
| Idempotent Service Bus messages | **Done.** One session per chart (the chart name), so two runs of a chart never overlap. A redelivered message reruns the chart and every write is an upsert keyed by chart and page, so a duplicate gives the same result. 5 deliveries, then the dead-letter queue |
| Workspace removed on failure, cancellation and termination | **Done** (see above) |
| Cosmos: partition key | `/chart_name` on charts, pages, runs, manifest and ground_truth; `/id` on users; `/period` on metrics |
| Cosmos: singleton client | One `CosmosClient` per process |
| Cosmos: 429 handling | The SDK's built-in throttle retry |
| Cosmos: idempotent upserts | Yes, by chart and page |
| Cosmos: TTL | Not needed: nothing temporary is stored in Cosmos, only results |
| Cosmos: index only queried fields | Large text (OCR, key/value, page text) is excluded from the pages index, so writes cost fewer RUs |
| Separate probes | **Done** (see A.5c), including the new worker startup probe |
| Node static server instead of Nginx | The E2.0 note says Nginx in the frontend is fine; it already proxies `/api` through `BACKEND_URL`. **Please confirm which one you want** |
| Shared RWX models volume (later) | Agreed as a later step if cold starts slow down scaling: an Azure Files RWX PVC or a read-only Blob CSI mount at `/app/core-pipeline/models`, pre-synced, so new pods need no download |

---

## Part C. Models in Blob

- **What and where:** 13 model folders, about 5.4 GB in total, in the Blob container `imaging-models`, with a
  `manifest.json` that holds each file's SHA-256.
- **At start:** the worker downloads each missing or changed file and verifies it before serving.
- **Cold start:** a few minutes per new pod, so keep `minReplicaCount: 1`.
- **Details:** README.md, "Models".

---

## Part D. Open questions for the platform team

1. **Frontend server:** Nginx, as now, or the Elevate Node static server?
2. **Scaling:** will you use KEDA on the queue length of `chart-runs` / `chart-runs-large`? Our README has a
   suggested ScaledObject.
3. **Lock files:** committed to the repo, or generated in the pipeline?
4. **ui-api:** confirm that it stays internal only, with no DNS.
