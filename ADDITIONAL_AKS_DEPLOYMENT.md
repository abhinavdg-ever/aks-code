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

## Models in Blob (monorepo)

- `utilities/publish_resources.py --all --version <v>` uploads every model folder (13 folders, about 5.4 GB) to
  `imaging-models` with SHA-256 per file. Use `--dry-run` first, then `--list` to check.
- Workers pull them at start (`RESOURCES_FROM_BLOB=true`, `RESOURCES_REQUIRED=true`).

## Database tools (monorepo)

| Script | Use |
|---|---|
| `utilities/migrate_postgres_to_cosmos.py` | Postgres → Cosmos (existing): `--chart-list charts.txt`, `--all`, `--since-last` |
| `utilities/migrate_cosmos_to_postgres.py` | Cosmos → Postgres: `--chart-list charts.txt` copies only those charts; `--dry-run` reads Cosmos only |
| `utilities/cosmos_final_names.py` | Reports old field names in `imaging_final` / `imaging_final_llm` page documents; `--fix` renames them |
| `utilities/clear_cosmos.py` | One-time: empties `charts`, `pages`, `runs` (and optionally the rest). Counts only unless `--yes`, then asks for the database name |
