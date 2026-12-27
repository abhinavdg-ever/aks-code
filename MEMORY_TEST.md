# Memory test: one worker

Run this before setting the worker's memory request and limit. One worker runs a few charts in a row, one at a time,
with `MEMORY_PROFILE=true`. The result is the memory each stage takes, whether memory comes back between charts,
and what each model adds when it loads.

## What it answers

| Question | Where to read it |
|---|---|
| Which stage needs the most memory, and how much? | Report part 1: spike and peak per stage |
| Does memory come back after each chart, or keep climbing (a leak)? | Report part 2: RSS after trim, chart over chart |
| What does each model cost when it loads? | Report part 3: MB added per model |
| What limit should the pod get? | Highest container peak, plus 20% headroom |

## 1. Pick the charts

Use three to five charts of different sizes, all already registered (`POST /api/charts/register`):

| Chart | Pages |
|---|---|
| small | about 20 |
| medium | about 150 |
| large | 500 or more (goes to `worker-large` when over `LARGE_CHART_PAGES`) |

Run the large one last. Test `worker` and `worker-large` separately if both are used.

## 2. Set up one test worker

Settings on the test worker only (not the normal Deployment):

| Setting | Value | Why |
|---|---|---|
| `MEMORY_PROFILE` | `true` | records memory per stage, per chart, per model |
| `MEMORY_PROFILE_INTERVAL_MS` | `50` | sampling interval (default) |
| `BATCH_WORKERS` | `1` | one chart at a time, so each stage's numbers are its own |
| `LOCAL_FILES` | `true` | lets the worker write the memory CSVs |
| `LOG_TO_FILE` | `true` | writes them |
| `LOG_DIR` | `/scratch/logs` | on the scratch volume, so they can be copied out |
| replicas | `1` | KEDA paused at one pod |

`LOCAL_FILES=true` also writes the chart's working files to `/scratch`; that is fine for a test pod.

The namespace, Deployment, ScaledObject and pod label below (`imaging`, `worker`, `app=worker`) are
placeholders: use the names in your manifests.

```bash
NS=imaging
kubectl -n $NS annotate scaledobject worker autoscaling.keda.sh/paused-replicas="1" --overwrite
kubectl -n $NS set env deployment/worker MEMORY_PROFILE=true BATCH_WORKERS=1 \
  LOCAL_FILES=true LOG_TO_FILE=true LOG_DIR=/scratch/logs
kubectl -n $NS rollout status deployment/worker
```

Wait for the startup probe to pass (the models are in) before sending charts.

## 3. Run the charts

```bash
curl -X POST "$API/api/charts/first-run" -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"chart_names": ["<small>", "<medium>", "<large>"]}'
curl -s "$API/api/charts/<large>" -H "X-API-Key: $KEY"       # until it is done
```

While it runs:

```bash
kubectl -n $NS top pod -l app=worker                        # container memory, live
kubectl -n $NS logs deployment/worker -f | grep "memory "   # one line per stage: before / peak / after / spike
```

## 4. Copy the files out and make the report

The worker writes four CSVs per day under `LOG_DIR`: `memory_stages`, `memory_charts`, `memory_models` and
`memory_timeline`. They hold only numbers and stage / chart names, no page content.

```bash
POD=$(kubectl -n $NS get pod -l app=worker -o jsonpath='{.items[0].metadata.name}')
kubectl -n $NS cp "$POD:/scratch/logs" ./memory-logs
python utilities/memory_report.py ./memory-logs                    # from the monorepo
python utilities/memory_report.py ./memory-logs --date 2026-12-28  # one day only
```

Copy the files out before the pod restarts: `/scratch` is an emptyDir and goes with the pod.

## 5. Read the result

- **Pod limit:** the highest container peak in part 1, plus 20%. Request a little below it.
- **Leak check:** in part 2, RSS after trim should settle after the first chart or two. If it climbs by
  several hundred MB on every chart, report the stage and chart rows.
- **Several charts per pod (`BATCH_WORKERS` above 1):** charts share one process. Start from the memory after the
  models load, add the largest chart spike once per extra chart, then confirm with a second short run at that
  setting.
- **Model loads:** part 3 shows what each model adds the first time it is used. These stay for the life of the pod.

## 6. Put the worker back

```bash
kubectl -n $NS set env deployment/worker MEMORY_PROFILE=false BATCH_WORKERS=4 \
  LOCAL_FILES=false LOG_TO_FILE=false LOG_DIR-
kubectl -n $NS annotate scaledobject worker autoscaling.keda.sh/paused-replicas-
```

Use the `BATCH_WORKERS` value from the worker's `.env.development` (4 today). Then set the new request / limit in
the Deployment.

## Same test on a machine with Docker (the VM)

In `core-pipeline/.env`: `MEMORY_PROFILE=true`, `BATCH_WORKERS=1` (local files and file logs are on by default).
Restart the worker, run the same charts, then:

```bash
python utilities/memory_report.py core-pipeline/logs --date 2026-12-28
```

Set `MEMORY_PROFILE=false` again afterwards.
