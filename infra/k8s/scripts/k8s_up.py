"""`make k8s-up`: create the kind cluster, build + load images, apply
everything and wait until it is ready.

Safe to re-run: an existing cluster is reused and `kubectl apply` only
changes what differs.

Usage: python infra/k8s/scripts/k8s_up.py [--skip-build] [--timeout 900]
"""

from __future__ import annotations

import argparse
import subprocess
import sys

import build_images
import setup_secrets
from _common import (CLUSTER_NAME, KIND_CONFIG, NAMESPACE, OVERLAY, SERVICES,
                     cluster_exists, kubectl, log, require_tools, run)

STATEFULSETS = ["postgres", "redis", "kafka", "clickhouse", "minio"]
STORE_DEPLOYMENTS = ["mlflow"]


def wait_rollout(kind: str, name: str, timeout: int) -> bool:
    result = kubectl("-n", NAMESPACE, "rollout", "status", f"{kind}/{name}",
                     f"--timeout={timeout}s", check=False)
    return result.returncode == 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--skip-build", action="store_true",
                        help="reuse images already loaded into kind")
    parser.add_argument("--timeout", type=int, default=900,
                        help="seconds to wait for each workload (default 900)")
    args = parser.parse_args()

    require_tools("docker", "kind", "kubectl")

    if cluster_exists():
        log(f"kind cluster '{CLUSTER_NAME}' already exists, reusing it")
    else:
        run(["kind", "create", "cluster", "--config", str(KIND_CONFIG), "--wait", "120s"])

    if not args.skip_build:
        sys.argv = [sys.argv[0]]
        build_images.main()

    # Secret + postgres init ConfigMap must exist before the pods start.
    sys.argv = [sys.argv[0]]
    setup_secrets.main()

    kubectl("apply", "-k", str(OVERLAY))

    failed: list[str] = []
    for name in STATEFULSETS:
        if not wait_rollout("statefulset", name, args.timeout):
            failed.append(f"statefulset/{name}")
    for name in [*STORE_DEPLOYMENTS, *SERVICES]:
        if not wait_rollout("deployment", name, args.timeout):
            failed.append(f"deployment/{name}")
    job = kubectl("-n", NAMESPACE, "wait", "--for=condition=complete", "job/minio-buckets",
                  f"--timeout={args.timeout}s", check=False)
    if job.returncode != 0:
        failed.append("job/minio-buckets")

    kubectl("-n", NAMESPACE, "get", "pods", "-o", "wide", check=False)
    if failed:
        log("NOT READY: " + ", ".join(failed))
        log(f"Debug with: kubectl --context kind-{CLUSTER_NAME} -n {NAMESPACE} describe <kind>/<name>"
            " and ... logs <kind>/<name> --all-containers")
        sys.exit(1)
    log("all workloads ready. Run `make k8s-smoke` to check every service's /health.")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(f"command failed with exit code {exc.returncode}")
