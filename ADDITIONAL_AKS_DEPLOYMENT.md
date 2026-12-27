# Additional AKS deployment changes (2026-12-26 / 27)

Code added since the first AKS drop, what each change does, and what to set or run. Everything is already in
`aipoc-imaging-service` / `aipoc-imaging-frontend`; the tools marked "monorepo" are run from
`advantmed-imaging-pipeline`.

## Service code

| Change | Where | What it does | What to set |
|---|---|---|---|
| Slim orchestrator API | `apps/worker/stage_names.py`, `apps/orchestrator_api/*`, `requirements-api.txt`, `Dockerfile.api` | The API no longer imports the stage modules (it reads only the stage names), so its image drops OpenCV, Pillow, NumPy, Pandas, pytesseract and libgl | nothing; rebuild `Dockerfile.api` |
| Worker startup probe | `apps/worker/queue_worker.py` (`mark_ready`) | Writes `WORKER_READY_FILE` once the models are in from Blob and the worker is about to read the queue; removed on stop | `WORKER_READY_FILE=/tmp/worker-ready` (already in the worker `.env.development`); startup probe `exec: test -f /tmp/worker-ready`, ~15–20 min |
| Memory on large charts | `common/memory_release.py`, `common/db/cosmos_store.py`, OCR stages | One GLiNER copy per process; each chart is dropped from memory when it ends; OCR JSON written a page at a time; stages keep page text, not the whole OCR JSON | `MALLOC_ARENA_MAX=2` (already set) |
| Memory test (one worker) | `common/memory_profile.py`, monorepo `utilities/memory_report.py` | `MEMORY_PROFILE=true` records memory at each stage's peak, per chart and per model load | off by default; for load tests only |
| Run APIs | `apps/orchestrator_api/main.py` | `POST /api/charts/register` (CSV of charts and members) and `POST /api/charts/first-run` (by name, fresh OCR); progress in four steps (Stage k/4) | nothing |
| Fast lane (queue) | `apps/orchestrator_api/main.py`, `apps/worker/queue_worker.py` | A run call with `X-Urgent-Key` goes on `chart-fast-lane`, which every worker reads first | **off on AKS**: leave `SERVICEBUS_QUEUE_URGENT` / `URGENT_API_KEY` unset |
| Current Final source | `apps/review_ui_api/app/services/final_source.py` | The Final / Final (LLM) / Client toggle works as in the main UI (the copy before was an older version without Client) | nothing |
| Main UI, not the client copy | `apps/review_ui_api/.env.development` | `CLIENT_VIEW=false`: the full review UI (Extracted, Final, Final (LLM), Client) | `CLIENT_VIEW=false` |
| No VM host names | `apps/review_ui_api/app/core/config.py` | `CORE_PIPELINE_URLS` defaults to empty (Playground off until set); no VM IP or `host.docker.internal` anywhere | `CORE_PIPELINE_URLS=#{CorePipelineUrls}#` |
| Plain comments | all code | Dated decision notes removed from comments and docstrings; code unchanged (each file's syntax tree is checked) | nothing |

## Frontend

| Change | What it does |
|---|---|
| Build fixed | The admin's "Show archived" state and an icon import were cut by the Cosmos-only copy step, so `tsc` failed; `npm run build` passes again |
| Plain comments | Dated notes removed from comments |

## Usage examples

`API` below is the orchestrator's address and `$KEY` the `X-API-Key` value.

**Register charts from a CSV, then run them (fresh OCR, every stage)**

```bash
curl -X POST "$API/api/charts/register?container_name=imaging-pipeline" \
  -H "X-API-Key: $KEY" -H "Content-Type: text/csv" --data-binary @charts.csv
curl -X POST "$API/api/charts/first-run" -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"chart_names": ["52765461_44709796", "52759708_47675146"]}'
curl -s "$API/api/charts/52765461_44709796" -H "X-API-Key: $KEY"      # progress: Stage k/4
```

`charts.csv` columns: `chart_name` (or `recordId`), `container_name`, `input_path`, `output_path`, `run_id`.

**Worker startup probe** (worker Deployment)

```yaml
startupProbe:
  exec: {command: ["test", "-f", "/tmp/worker-ready"]}
  periodSeconds: 30
  failureThreshold: 40          # 20 min for the models to come in from Blob
```

**Memory test, one worker** (load tests only; full steps in [MEMORY_TEST.md](MEMORY_TEST.md))

```bash
MEMORY_PROFILE=true                                     # worker env, then run a few charts
python utilities/memory_report.py core-pipeline/logs --date 2026-12-27   # monorepo: peaks per stage / chart / model
```

## Models in Blob (monorepo)

`utilities/publish_resources.py` uploads model folders to the `imaging-models` container with a SHA-256 per file
and updates `manifest.json`. It reads `AZURE_STORAGE_*` from `core-pipeline/.env`. All 13 folders are about 5.4 GB.

```bash
cd core-pipeline && source .venv/bin/activate            # Windows: .venv\Scripts\activate.bat

python ../utilities/publish_resources.py --all --version 2026-12-27 --dry-run   # what would go up
python ../utilities/publish_resources.py --all --version 2026-12-27             # every model folder
python ../utilities/publish_resources.py --all --version 2026-12-27 --skip ner  # all but one
python ../utilities/publish_resources.py --model sequencing --version v2        # one model
python ../utilities/publish_resources.py --model page-family --version v4 --from /data/page-family
python ../utilities/publish_resources.py --canon --version 2026-12-27a          # keyword JSONs
python ../utilities/publish_resources.py --list                                 # what is live
```

Workers pull the live versions at start (`RESOURCES_FROM_BLOB=true`, `RESOURCES_REQUIRED=true`); a new version
reaches the pods when they restart. Roll back by publishing the old folder again. In Claude Code, `/publish_models`
runs the same steps (dry run, asks, uploads, lists).

## Database tools (monorepo, db-utilities)

Run from `db-utilities` with core-pipeline's venv. `charts.txt` = one chart name per line (`#` comments ignored).
Postgres keeps its column names and Cosmos its field names; one map (`FINAL_TO_COSMOS`) converts both ways.

```bash
cd db-utilities
PY=../core-pipeline/.venv/bin/python                     # Windows: ..\core-pipeline\.venv\Scripts\python.exe

$PY -m dbutil copy-to-cosmos   --chart-list charts.txt --dry-run   # Postgres counts only
$PY -m dbutil copy-to-cosmos   --chart-list charts.txt             # only these charts
$PY -m dbutil copy-to-cosmos   --all                               # every chart
$PY -m dbutil copy-to-cosmos   --since-last                        # only what changed since the last copy

$PY -m dbutil copy-to-postgres --chart-list charts.txt --dry-run   # Cosmos counts only
$PY -m dbutil copy-to-postgres --chart 52765461_44709796
$PY -m dbutil copy-to-postgres --all

$PY -m dbutil clear --db both     --chart-list charts.txt          # counts only
$PY -m dbutil clear --db both     --chart-list charts.txt --yes    # asks for the database name, then deletes
$PY -m dbutil clear --db cosmos   --all --yes                      # every chart in Cosmos
$PY -m dbutil clear --db postgres --chart 52765461_44709796 --yes --everything   # also its manifest + ground truth
```

`clear` removes the chart, pages, results, jobs and usage; the manifest, ground truth and users stay unless
`--everything` (users always stay). It cannot be undone.
