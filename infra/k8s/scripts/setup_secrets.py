"""Turn the local .env into the eaicsp-secrets Kubernetes Secret.

Also creates the postgres-init ConfigMap from infra/postgres/init-schemas.sh,
the same script docker compose runs, so the per-service users and schemas
match compose exactly.

Secret values are sent to kubectl on stdin. They never touch a file on disk,
a command line, or this script's output: only key names are printed.

Usage: python infra/k8s/scripts/setup_secrets.py [--env-file .env]
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
from pathlib import Path
from urllib.parse import quote

from _common import NAMESPACE, REPO_ROOT, kubectl, log

# Keys copied from .env as they are. Missing or placeholder values stop the
# script, so nothing starts with a guessable password.
REQUIRED_KEYS = [
    "POSTGRES_DB",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
    "INVENTORY_DB_PASSWORD",
    "SUPPLIER_PORTAL_DB_PASSWORD",
    "COMPLIANCE_DB_PASSWORD",
    "PLATFORM_DB_PASSWORD",
    "LOGISTICS_DB_PASSWORD",
    "MLFLOW_DB_PASSWORD",
    "CLICKHOUSE_DB",
    "CLICKHOUSE_USER",
    "CLICKHOUSE_PASSWORD",
    "MINIO_ROOT_USER",
    "MINIO_ROOT_PASSWORD",
    "SECRET_KEY",
]

PLACEHOLDERS = {"REPLACE_ME_WITH_A_RANDOM_SECRET"}

# service DB user -> (password key, secret key for the full URL, driver)
DATABASE_URLS = {
    "platform_user": ("PLATFORM_DB_PASSWORD", "PLATFORM_DATABASE_URL", "postgresql+psycopg2"),
    "inventory_user": ("INVENTORY_DB_PASSWORD", "INVENTORY_DATABASE_URL", "postgresql+psycopg2"),
    "compliance_user": ("COMPLIANCE_DB_PASSWORD", "COMPLIANCE_DATABASE_URL", "postgresql+psycopg"),
    "supplier_portal_user": ("SUPPLIER_PORTAL_DB_PASSWORD", "SUPPLIER_PORTAL_DATABASE_URL", "postgresql+psycopg"),
}


def parse_env_file(path: Path) -> dict[str, str]:
    """Minimal .env parser: KEY=VALUE, # comments, optional quotes.

    ${VAR} references are not expanded; the in-cluster URLs are built below
    instead, because the host URLs in .env point at localhost.
    """
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):]
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def build_secret_data(env: dict[str, str]) -> dict[str, str]:
    missing = [k for k in REQUIRED_KEYS if not env.get(k)]
    if missing:
        sys.exit(f"Missing in .env: {', '.join(missing)} (see .env.example)")
    placeholder = [k for k in REQUIRED_KEYS if env[k] in PLACEHOLDERS]
    if placeholder:
        sys.exit(f"Still placeholder values in .env: {', '.join(placeholder)}")

    data = {k: env[k] for k in REQUIRED_KEYS}
    db = env["POSTGRES_DB"]

    # Passwords are URL-encoded so characters like @ : / # do not break URLs.
    for user, (pw_key, url_key, driver) in DATABASE_URLS.items():
        pw = quote(env[pw_key], safe="")
        data[url_key] = f"{driver}://{user}:{pw}@postgres:5432/{db}"

    mlflow_pw = quote(env["MLFLOW_DB_PASSWORD"], safe="")
    data["MLFLOW_BACKEND_STORE_URI"] = (
        f"postgresql://mlflow_user:{mlflow_pw}@postgres:5432/{db}"
        "?options=-csearch_path%3Dmlflow"
    )
    data["MINIO_MC_HOST"] = (
        f"http://{quote(env['MINIO_ROOT_USER'], safe='')}:"
        f"{quote(env['MINIO_ROOT_PASSWORD'], safe='')}@minio:9000"
    )
    return data


def secret_manifest(name: str, data: dict[str, str]) -> str:
    return json.dumps({
        "apiVersion": "v1",
        "kind": "Secret",
        "type": "Opaque",
        "metadata": {"name": name, "namespace": NAMESPACE,
                     "labels": {"app.kubernetes.io/part-of": "eaicsp"}},
        "data": {k: base64.b64encode(v.encode()).decode() for k, v in data.items()},
    })


def configmap_manifest(name: str, data: dict[str, str]) -> str:
    return json.dumps({
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": name, "namespace": NAMESPACE,
                     "labels": {"app.kubernetes.io/part-of": "eaicsp"}},
        "data": data,
    })


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--env-file", default=str(REPO_ROOT / ".env"))
    args = parser.parse_args()

    env_path = Path(args.env_file)
    if not env_path.is_file():
        sys.exit(f"{env_path} not found. Copy .env.example to .env and fill it in.")

    data = build_secret_data(parse_env_file(env_path))

    kubectl("apply", "-f", "-", input_text=json.dumps({
        "apiVersion": "v1", "kind": "Namespace",
        "metadata": {"name": NAMESPACE, "labels": {"app.kubernetes.io/part-of": "eaicsp"}},
    }))
    kubectl("apply", "-f", "-", input_text=secret_manifest("eaicsp-secrets", data))
    log(f"secret eaicsp-secrets keys: {', '.join(sorted(data))}")

    init_script = (REPO_ROOT / "infra" / "postgres" / "init-schemas.sh").read_text(encoding="utf-8")
    kubectl("apply", "-f", "-", input_text=configmap_manifest(
        "postgres-init", {"init-schemas.sh": init_script.replace("\r\n", "\n")}))


if __name__ == "__main__":
    main()
