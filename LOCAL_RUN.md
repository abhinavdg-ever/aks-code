# Run the E2.0 services on a local machine or VM, without Docker

This runs the same four services AKS runs, as plain processes:

| # | Service | Port | Started from |
|---|---|---|---|
| 1 | Orchestrator API (queues charts) | 8001 | `aipoc-imaging-service/src` |
| 2 | worker.normal (reads `chart-runs`, runs the pipeline) | none | `aipoc-imaging-service/src` |
| 2b | worker.large (optional locally: reads `chart-runs-large`, then `chart-runs`) | none | `aipoc-imaging-service/src` |
| 3 | Review UI API | 8002 | `aipoc-imaging-service/src/apps/review_ui_api` |
| 4 | Frontend (Vite dev server; proxies `/api` to 8002) | 5174 | `aipoc-imaging-frontend/src` |

The code is unchanged and Cosmos DB only. It still needs the Azure services:
- **Cosmos DB:** results.
- **Blob:** page images, and the models when `RESOURCES_FROM_BLOB=true`.
- **Service Bus:** the chart queue.
- **Optional:** Document Intelligence and OpenAI.

What changes from AKS:
- **Sign-in:** keys instead of workload identity.
- **Settings:** your own environment files instead of the pipeline's `#{…}#` tokens.
- **Scratch and models:** local folders.

> ⚠️ Use your own Service Bus queues (or namespace) and your own Cosmos database. If you point at the real Dev ones, your worker takes charts meant for the AKS workers, and your runs land in the shared results.

## 1. What the machine needs

| Tool | Ubuntu | Windows |
|---|---|---|
| Python 3.12 (not 3.13+) | `sudo apt install python3.12 python3.12-venv` | `winget install Python.Python.3.12` |
| Tesseract (worker) | `sudo apt install tesseract-ocr tesseract-ocr-eng tesseract-ocr-osd` | [UB Mannheim installer](https://github.com/UB-Mannheim/tesseract/wiki) |
| OpenCV runtime (worker, API) | `sudo apt install libgl1 libglib2.0-0 libgomp1` | nothing |
| Node 20+ (frontend) | `sudo apt install nodejs npm` | `winget install OpenJS.NodeJS.LTS` |

Space for the worker:
- **Models:** about 5 GB.
- **Scratch:** a few GB for the chart being run.
- **RAM:** 14 GB or more for the worker.

## 2. Make your local settings (once)

Put them in `local/` at the repo root (beside `aipoc-imaging-service/`). It is git-ignored, and `tools/sync_from_monorepo.sh` never touches it. Never commit keys.

```bash
mkdir -p local
cp aipoc-imaging-service/src/apps/orchestrator_api/.env.development local/orc-api.env
cp aipoc-imaging-service/src/apps/worker/.env.normal.development    local/worker.normal.env
cp aipoc-imaging-service/src/apps/worker/.env.large.development     local/worker.large.env
cp aipoc-imaging-service/src/apps/review_ui_api/.env.development    local/ui-api.env
```

Windows Command Prompt:

```bat
mkdir local
copy aipoc-imaging-service\src\apps\orchestrator_api\.env.development local\orc-api.env
copy aipoc-imaging-service\src\apps\worker\.env.normal.development local\worker.normal.env
copy aipoc-imaging-service\src\apps\worker\.env.large.development local\worker.large.env
copy aipoc-imaging-service\src\apps\review_ui_api\.env.development local\ui-api.env
```

Then edit the files (`worker.large.env` only if you run worker.large).

**In all of them:**

| Setting | AKS value | Local value |
|---|---|---|
| `COSMOS_AUTH` | `entra` | `key` |
| `COSMOS_KEY` | (not set) | add it: the account key |
| `COSMOS_ENDPOINT`, `COSMOS_DATABASE` | `#{…}#` | your account; your own database |
| `AZURE_STORAGE_CONNECTION_STRING` | (not set) | add it. It wins over `AZURE_STORAGE_AUTH` |
| `AZURE_CLIENT_ID` | `#{WorkloadIdentityClientId}#` | delete the line |
| Any other `#{…}#` | token | the real value |

**Orchestrator API and worker:**
- `SERVICEBUS_CONNECTION_STRING`: your namespace.
- `SERVICEBUS_QUEUE`, `SERVICEBUS_QUEUE_LARGE`: your queues. They need sessions on.

**Both workers.** Add these (worker.large: `DATA_ROOT=./scratch/charts-large`, so the two never share a chart folder). The worker image sets them itself; outside Docker you set them:

```
PYTHONPATH=.
DATA_ROOT=./scratch/charts
HF_HOME=./models/.hf-cache
TESSERACT_CMD=/usr/bin/tesseract
HW_MODEL_PATH=models/hw/handwritten_printed_convnext_tiny.pth
BLANK_JUNK_MODEL_DIR=models/blank-junk
RAPID_MODELS_DIR=models/rapidocr
SECTION_HEADER_MINILM_PATH=models/semantic-model
MEMBER_NER_MODELS_PATH=models/ner
PAGE_LEAF_MODEL_DIR=models/page-family/page-leaf
ENCOUNTER_MODEL_DIR=models/encounter
CONTINUITY_MODEL_DIR=models/continuity/clue_model
TEXT_MODEL_DIR=models/continuity/text_model
SEQUENCING_MODEL_DIR=models/sequencing/v9
EXTRACTION_MODELS_ROOT=models
MALLOC_ARENA_MAX=2
```

- On Windows: `TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe`, and leave out `MALLOC_ARENA_MAX`.
- **Models.** Pick one:
  - Keep `RESOURCES_FROM_BLOB=true` and `RESOURCES_REQUIRED=true` if the models are published to the `imaging-models` container. The worker fetches them into `aipoc-imaging-service/src/models/` at start.
  - Otherwise set both to `false` and copy the model folders into `aipoc-imaging-service/src/models/` by hand.
- `MODELS_REQUIRED=true` (AKS) stops the worker at start, naming any missing model. Keep it to catch a missing model early; set `false` to let the worker run with what it has (that stage then runs degraded).
- `BATCH_WORKERS=1` to start with: one chart at a time.

**Orchestrator API only:**
- `API_KEY_REQUIRED=false` while testing. Otherwise every POST needs `X-API-Key`.
- `API_KEY_ON_READS=true` (AKS) makes every GET need `X-API-Key` too, except `/health`, `/ready` and the docs. Set `false` locally, or send the key on reads.

**Review UI API only:**
- `ALLOWED_ORIGINS=http://localhost:5174`. On a VM opened from your laptop, use `http://<vm-ip>:5174`.
- `CORE_PIPELINE_URLS=Local=http://localhost:8001`.
- `AUTH_SECRET`, `LOGIN_USERNAME`, `LOGIN_PASSWORD`: any values for your own sign-in.

## 3. Install (once)

The code is in `aipoc-imaging-service/src/`; the virtualenv sits beside it in `aipoc-imaging-service/.venv`.

```bash
cd aipoc-imaging-service
python3.12 -m venv .venv && . .venv/bin/activate
cd src
pip install -r requirements-torch-cpu.txt
pip install -r requirements-basic.txt -r requirements-models.txt
pip install -r apps/review_ui_api/requirements.txt
cd ../../aipoc-imaging-frontend/src && npm install
```

Windows Command Prompt:

```bat
cd aipoc-imaging-service
py -3.12 -m venv .venv
.venv\Scripts\activate.bat
cd src
pip install -r requirements-torch-cpu.txt
pip install -r requirements-basic.txt -r requirements-models.txt
pip install -r apps\review_ui_api\requirements.txt
cd ..\..\aipoc-imaging-frontend\src
npm install
```

## 4. Start the services (one terminal each)

The services read OS environment variables only, not `.env` files: each window loads **its own file only**, in a
fresh window (a second file loaded in the same window overwrites the first, for example `SERVICEBUS_QUEUE`).

### What it looks like

```
C:\Projects\Imaging Pipeline - AKS\              (the aks-code checkout)
  local\                                          git-ignored, your keys
    orc-api.env  worker.normal.env  worker.large.env  ui-api.env
  aipoc-imaging-service\
    .venv\                                        one virtualenv for the three Python services
    src\                                          orc-api and the workers start here
      models\                                     filled from Blob at worker start (or copied by hand)
      scratch\charts\  scratch\charts-large\        each worker's chart folders (deleted when a chart ends)
  aipoc-imaging-frontend\
    src\                                          npm install / npx vite here
```

| Window | Starts in | Loads | Runs | Expect in its log |
|---|---|---|---|---|
| 1 orc-api | `aipoc-imaging-service/src` | `local/orc-api.env` | `uvicorn apps.orchestrator_api.main:app --host 0.0.0.0 --port 8001` | `run mode : queue`, `queue : <SERVICEBUS_QUEUE> ... reachable` |
| 2 worker.normal | `aipoc-imaging-service/src` | `local/worker.normal.env` | `python -m apps.worker.queue_worker` | `queue : <SERVICEBUS_QUEUE>`, `resources` progress lines, then waiting |
| 2b worker.large (optional) | `aipoc-imaging-service/src` | `local/worker.large.env` | `python -m apps.worker.queue_worker` | `queue : chart-runs-large` |
| 3 ui-api | `aipoc-imaging-service/src/apps/review_ui_api` | `local/ui-api.env` | `uvicorn app.main:app --host 0.0.0.0 --port 8002` | `Uvicorn running on http://0.0.0.0:8002` |
| 4 frontend | `aipoc-imaging-frontend/src` | none | `npx vite --host 0.0.0.0` | the sign-in page at `http://localhost:5174` |

**The worker's `SERVICEBUS_QUEUE` must be the queue orc-api sends to** (orc-api.env `SERVICEBUS_QUEUE`), or the
message waits and nothing picks it up. On a laptop leave `SERVICEBUS_QUEUE_LARGE` out of `orc-api.env`, so every
chart goes to that one queue.

The worker reads the queue only after the models are in `src\models` (from Blob `imaging-models`). A first start
moves several GB: the log shows `resources : downloading N file(s), X GB`, a progress line about every 15 s, then
`resources : N downloaded ...`. Once the folder is filled, `RESOURCES_FROM_BLOB=false` and `RESOURCES_REQUIRED=false`
in the worker file skip the fetch. Each worker needs about 14 GB of RAM; on a laptop run worker.normal only.

### The env files

One `KEY=value` per line, `#` comments allowed, **no quotes** around values, **no `export`**, saved as **UTF-8
without BOM** (VS Code: bottom-right; a BOM puts a hidden character in the first key, so start the file with a `#`
line). Leave out every line whose value is still an AKS `#{...}#` token.

### Windows Command Prompt (a new window each)

At the prompt it is `%a` / `%b`; inside a `.bat` file write `%%a` / `%%b`. `eol=#` skips comments, `tokens=1,*
delims==` keeps the `=` inside connection strings, and the quotes in `set "..."` keep their `;`.

```bat
REM window 1: Orchestrator API on 8001
cd /d "C:\Projects\Imaging Pipeline - AKS\aipoc-imaging-service\src"
..\.venv\Scripts\activate.bat
for /f "usebackq eol=# tokens=1,* delims==" %a in ("..\..\local\orc-api.env") do @set "%a=%b"
uvicorn apps.orchestrator_api.main:app --host 0.0.0.0 --port 8001

REM window 2: worker
cd /d "C:\Projects\Imaging Pipeline - AKS\aipoc-imaging-service\src"
..\.venv\Scripts\activate.bat
for /f "usebackq eol=# tokens=1,* delims==" %a in ("..\..\local\worker.normal.env") do @set "%a=%b"
set PYTHONPATH=.
echo %SERVICEBUS_QUEUE%
python -m apps.worker.queue_worker

REM window 3: Review UI API on 8002
cd /d "C:\Projects\Imaging Pipeline - AKS\aipoc-imaging-service\src\apps\review_ui_api"
..\..\..\.venv\Scripts\activate.bat
for /f "usebackq eol=# tokens=1,* delims==" %a in ("..\..\..\..\local\ui-api.env") do @set "%a=%b"
uvicorn app.main:app --host 0.0.0.0 --port 8002

REM window 4: frontend
cd /d "C:\Projects\Imaging Pipeline - AKS\aipoc-imaging-frontend\src"
npx vite --host 0.0.0.0
```

`set SERVICEBUS` / `set COSMOS` shows what a window holds (it prints keys in full: do not share it).

### Ubuntu (bash), a new terminal each

```bash
cd aipoc-imaging-service/src && . ../.venv/bin/activate
set -a; . ../../local/orc-api.env; set +a
uvicorn apps.orchestrator_api.main:app --host 0.0.0.0 --port 8001

cd aipoc-imaging-service/src && . ../.venv/bin/activate
set -a; . ../../local/worker.normal.env; set +a
PYTHONPATH=. python -m apps.worker.queue_worker

cd aipoc-imaging-service/src/apps/review_ui_api && . ../../../.venv/bin/activate
set -a; . ../../../../local/ui-api.env; set +a
uvicorn app.main:app --host 0.0.0.0 --port 8002
```

## 5. Check it

| Check | Expect |
|---|---|
| `curl -s localhost:8001/health` | 200, with what is configured (`run_mode: queue`, Service Bus, Cosmos) |
| `curl -s localhost:8001/ready` | 200 once Cosmos answers (503 names what is missing) |
| Worker terminal | `resources` lines (models ready), then it waits on the queue |
| `curl -s localhost:8002/api/health` | `{"status": "ok", ...}` |
| Browser `http://localhost:5174` | the sign-in page |

On Windows use `curl.exe`.

## 6. Run a chart

```bash
curl -X POST localhost:8001/api/charts/run -H 'Content-Type: application/json' \
  -d '{"input_type":"blob","container_name":"<container>","input_path":"<folder of chart folders>",
       "chart_name":"<chart>","output_path":"<processed folder>"}'
```

- The API puts one message on your queue, and the worker picks it up.
- Follow it in the worker terminal, with `GET localhost:8001/api/charts/<chart_id>`, or in the UI's chart list (Stage k/4).
- The worker deletes the chart's scratch folder when the chart ends. Results are only in Cosmos and Blob.

## Troubleshooting

| Symptom | Cause |
|---|---|
| Worker exits at start: `MODELS_REQUIRED: missing model(s)` | A model folder is missing under `src/models/`. Copy or publish it, or set `MODELS_REQUIRED=false`. |
| GETs answer 401 | `API_KEY_ON_READS=true`: send `X-API-Key`, or set it `false` locally. |
| `ModuleNotFoundError: apps` / `common` | Started outside `aipoc-imaging-service/src`. `cd` there first (the worker also needs `PYTHONPATH=.`). |
| Worker exits at start: `RESOURCES_REQUIRED` | The models did not come from Blob. Publish them, or set `RESOURCES_FROM_BLOB=false` and `RESOURCES_REQUIRED=false` with the models copied in. |
| `Cosmos needs COSMOS_KEY` | `COSMOS_AUTH` is still `entra`, or `COSMOS_KEY` is empty. |
| `DefaultAzureCredential failed` | `AZURE_CLIENT_ID` is still set, or the storage connection string is missing. |
| A queued chart never starts | The worker reads another queue than the API writes (`SERVICEBUS_QUEUE`), or sessions are off on the queue. |
| UI loads, `/api` calls fail | The Review UI API is not on 8002, or `ALLOWED_ORIGINS` is not the address in the browser. |
| `no matching distribution` on pip | Python 3.13+. Use 3.12. |
