#!/usr/bin/env python3
"""Turn a service's .env.development into its ConfigMap and Secret manifests.

    python k8s/env_to_k8s.py apps/orchestrator_api/.env.development ai-poc-img-orc-api > k8s/generated/orc-api-env.yaml

Lines whose value is a #{Name}# token go to the Secret (stringData keeps the token, for the
pipeline's token replacement or a Key Vault sync to fill in); every other line goes to the
ConfigMap. Comments and blank lines are dropped. Names: <service>-config, <service>-secrets.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

TOKEN = re.compile(r"^#\{[A-Za-z0-9_]+\}#$")


def parse(path: Path) -> list[tuple[str, str]]:
    pairs = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        pairs.append((key.strip(), value.strip()))
    return pairs


def quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    pairs = parse(Path(sys.argv[1]))
    name = sys.argv[2]
    config = [(k, v) for k, v in pairs if not TOKEN.match(v)]
    secret = [(k, v) for k, v in pairs if TOKEN.match(v)]
    out = ["apiVersion: v1", "kind: ConfigMap", "metadata:", f"  name: {name}-config", "data:"]
    out += [f"  {k}: {quote(v)}" for k, v in config]
    out += ["---", "apiVersion: v1", "kind: Secret", "metadata:", f"  name: {name}-secrets",
            "type: Opaque", "stringData:"]
    out += [f"  {k}: {quote(v)}" for k, v in secret]
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
