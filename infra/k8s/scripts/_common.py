"""Shared helpers for the EAICSP kind scripts (R16-A1).

Plain standard-library Python so the scripts run the same on Windows,
macOS and Linux. Run them from anywhere; paths are resolved from this file.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
K8S_DIR = REPO_ROOT / "infra" / "k8s"
OVERLAY = K8S_DIR / "overlays" / "local"
KIND_CONFIG = K8S_DIR / "kind" / "cluster.yaml"

CLUSTER_NAME = "eaicsp"
NAMESPACE = "eaicsp"
KUBE_CONTEXT = f"kind-{CLUSTER_NAME}"
IMAGE_TAG = "local"

# Every FastAPI service on develop: name -> (build context, port).
SERVICES: dict[str, tuple[str, int]] = {
    "platform": ("services/platform", 8005),
    "compliance": ("services/compliance", 8003),
    "inventory": ("services/inventory", 8001),
    "logistics": ("services/logistics", 8002),
    "supplier-portal": ("services/supplier-portal", 8004),
    "api-gateway": ("services/api-gateway", 8000),
}

# Images we build ourselves (not pulled from a registry).
LOCAL_IMAGES: dict[str, str] = {
    **{f"eaicsp/{name}:{IMAGE_TAG}": ctx for name, (ctx, _) in SERVICES.items()},
    f"eaicsp/minio-with-client:{IMAGE_TAG}": "infra/minio",
}


def log(msg: str) -> None:
    print(f"[k8s] {msg}", flush=True)


def require_tools(*tools: str) -> None:
    missing = [t for t in tools if shutil.which(t) is None]
    if missing:
        sys.exit(
            f"Missing tools: {', '.join(missing)}. "
            "Install them first (see infra/k8s/README.md, Prerequisites)."
        )


def run(cmd: list[str], *, input_text: str | None = None, check: bool = True,
        capture: bool = False) -> subprocess.CompletedProcess:
    """Run a command. Never pass secret values as arguments: use input_text."""
    log("$ " + " ".join(cmd))
    return subprocess.run(
        cmd,
        input=input_text,
        text=True,
        check=check,
        capture_output=capture,
    )


def kubectl(*args: str, **kwargs) -> subprocess.CompletedProcess:
    return run(["kubectl", "--context", KUBE_CONTEXT, *args], **kwargs)


def cluster_exists() -> bool:
    out = run(["kind", "get", "clusters"], capture=True, check=False).stdout or ""
    return CLUSTER_NAME in out.split()
