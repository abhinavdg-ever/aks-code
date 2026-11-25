#!/usr/bin/env bash
# Refresh the two E2.0 AKS repos' CODE from the monorepo (advantmed-imaging-pipeline).
#
#   tools/sync_from_monorepo.sh [path-to-monorepo]      (default: ../advantmed-imaging-pipeline)
#
# Copies only files git tracks there (no weights, logs, scratch, .env, caches), into:
#   aipoc-imaging-service/  apps/orchestrator_api, apps/worker, common, modules, resources, cli.py,
#                           requirements-basic.txt, requirements-models.txt   <- core-pipeline/
#                           apps/review_ui_api/app, apps/review_ui_api/requirements.txt <- review-ui/backend/
#   aipoc-imaging-frontend/ src, public, index.html, package*.json, tsconfig.json,
#                           vite.config.ts, nginx.conf.template                <- review-ui/frontend/
# Synced folders are mirrored (files deleted upstream are deleted here). The AKS files this
# folder owns -- Dockerfile.*, .env.development, .dockerignore, requirements-api.txt, README.md --
# are never touched. The monorepo is only read.
set -euo pipefail

HERE="$(cd "$(dirname "$0")/.." && pwd)"
MONO="${1:-$HERE/../advantmed-imaging-pipeline}"
MONO="$(cd "$MONO" && pwd)"
SERVICE="$HERE/aipoc-imaging-service"
FRONTEND="$HERE/aipoc-imaging-frontend"
[ -d "$MONO/.git" ] || { echo "not a git checkout: $MONO" >&2; exit 1; }

# One tracked path (dir or file) of the monorepo -> a destination, mirrored.
mirror() {
  local src="$1" dest="$2" list
  list="$(mktemp)"
  (cd "$MONO" && git ls-files -- "$src" | { grep -v '/\._' || true; } | { grep -v '^\._' || true; } | sed "s#^$src/\{0,1\}##") > "$list"
  mkdir -p "$dest"
  if [ -f "$MONO/$src" ]; then
    cp "$MONO/$src" "$dest/"
  else
    # Excluded = never copied over and never deleted: the AKS files this folder owns.
    rsync -a --delete --exclude=.env.development --exclude='Dockerfile.*' \
      --files-from="$list" "$MONO/$src/" "$dest/"
    # --files-from does not delete: remove files no longer tracked upstream.
    # ... except the AKS files this folder owns (an apps/<service>/.env.development lives here).
    (cd "$dest" && find . -type f | sed 's#^\./##' | sort) | comm -23 - <(sort "$list") | while read -r stale; do
      case "$(basename "$stale")" in .env.development|Dockerfile.*) continue ;; esac
      rm -f "$dest/$stale"
    done
    find "$dest" -type d -empty -delete
  fi
  rm -f "$list"
}

# --- service: core-pipeline (orchestrator API + worker) ---
mirror core-pipeline/apps/orchestrator_api "$SERVICE/apps/orchestrator_api"
mirror core-pipeline/apps/worker           "$SERVICE/apps/worker"
mirror core-pipeline/common                "$SERVICE/common"
mirror core-pipeline/modules               "$SERVICE/modules"
mirror core-pipeline/resources             "$SERVICE/resources"
cp "$MONO/core-pipeline/apps/__init__.py" "$SERVICE/apps/__init__.py"
cp "$MONO/core-pipeline/__init__.py" "$SERVICE/__init__.py"
cp "$MONO/core-pipeline/cli.py" "$MONO/core-pipeline/requirements-basic.txt" \
   "$MONO/core-pipeline/requirements-models.txt" "$SERVICE/"

# --- service: review-ui backend (the Review UI API) ---
mirror review-ui/backend/app "$SERVICE/apps/review_ui_api/app"
cp "$MONO/review-ui/backend/requirements.txt" "$SERVICE/apps/review_ui_api/requirements.txt"

# --- frontend: React / Vite + nginx only ---
mirror review-ui/frontend/src    "$FRONTEND/src"
mirror review-ui/frontend/public "$FRONTEND/public"
for f in index.html package.json package-lock.json tsconfig.json vite.config.ts nginx.conf.template; do
  cp "$MONO/review-ui/frontend/$f" "$FRONTEND/$f"
done

find "$HERE" -name '._*' -delete 2>/dev/null || true
echo "synced from $(basename "$MONO") @ $(cd "$MONO" && git rev-parse --short HEAD)" | tee "$HERE/SYNCED_FROM.txt"
