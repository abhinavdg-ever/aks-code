#!/usr/bin/env python3
"""Start one E2.0 service on this machine with its settings from local/<service>.env (LOCAL_RUN.md).

    python run_local.py orc-api          # Orchestrator API on 8001
    python run_local.py worker.normal    # queue worker on chart-runs
    python run_local.py worker.large     # queue worker on chart-runs-large (then chart-runs)
    python run_local.py ui-api           # Review UI API on 8002
    python run_local.py ui-api --check   # print what the file sets (secrets masked), start nothing

Run it from the repo root with the service virtualenv active (aipoc-imaging-service/.venv). Windows and Ubuntu
alike: it reads the file itself, so there is no cmd `for /f` loop, no `set -a`, and nothing leaks into the
window -- each service gets only its own file. A value still holding an AKS pipeline token (#{Name}#) is left
unset and named, so a missing local value shows at once.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "aipoc-imaging-service" / "src"
LOCAL = ROOT / "local"

# service -> (working folder, command after the python executable, defaults the AKS image sets itself)
WORKER_DEFAULTS = {"PYTHONPATH": ".", "HF_HOME": "./models/.hf-cache"}
SERVICES: dict[str, tuple[Path, list[str], dict[str, str]]] = {
    "orc-api": (SRC, ["-m", "uvicorn", "apps.orchestrator_api.main:app", "--host", "0.0.0.0", "--port", "8001"],
                {"PYTHONPATH": "."}),
    "worker.normal": (SRC, ["-m", "apps.worker.queue_worker"], {**WORKER_DEFAULTS, "DATA_ROOT": "./scratch/charts"}),
    "worker.large": (SRC, ["-m", "apps.worker.queue_worker"],
                     {**WORKER_DEFAULTS, "DATA_ROOT": "./scratch/charts-large"}),
    "ui-api": (SRC / "apps" / "review_ui_api",
               ["-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8002"], {}),
}
TOKEN = re.compile(r"#\{[^}]*\}#")
SECRET = re.compile(r"KEY|SECRET|PASSWORD|CONNECTION_STRING|TOKEN", re.I)


def read_env(path: Path) -> tuple[dict[str, str], list[str]]:
    """KEY=value lines (a UTF-8 BOM, blank lines, # comments and `export ` skipped; quotes around a value
    removed). Returns the values and the keys left unset because they still hold an AKS token."""
    values: dict[str, str] = {}
    tokens: list[str] = []
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if TOKEN.search(value):
            tokens.append(key)
            continue
        values[key] = value
    return values, tokens


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in SERVICES:
        print(__doc__)
        print("services:", ", ".join(SERVICES))
        return 2
    service, check = argv[0], "--check" in argv[1:]
    env_file = LOCAL / f"{service}.env"
    if not env_file.is_file():
        print(f"missing {env_file} -- make it from the service's .env*.development (LOCAL_RUN.md step 2)")
        return 1
    folder, command, defaults = SERVICES[service]
    values, tokens = read_env(env_file)
    env = {**os.environ, **defaults, **values}
    if check:
        for key in sorted(values):
            shown = "***" if SECRET.search(key) and values[key] else values[key]
            print(f"  {key}={shown}")
    if tokens:
        print(f"{env_file.name}: still an AKS token, left unset -> {', '.join(tokens)}")
    if check:
        return 0
    if service.startswith("worker"):
        (folder / env["DATA_ROOT"]).mkdir(parents=True, exist_ok=True)
        (folder / "models").mkdir(exist_ok=True)
    print(f"{service}: {env_file.name} -> {folder.relative_to(ROOT)}: python {' '.join(command)}")
    try:
        return subprocess.call([sys.executable, *command], cwd=folder, env=env)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
