"""`make k8s-down`: delete the kind cluster and everything in it (including
the data store volumes). Your docker compose stack is not touched.

Usage: python infra/k8s/scripts/k8s_down.py
"""

from __future__ import annotations

from _common import CLUSTER_NAME, cluster_exists, log, require_tools, run


def main() -> None:
    require_tools("kind")
    if not cluster_exists():
        log(f"no kind cluster named '{CLUSTER_NAME}', nothing to do")
        return
    run(["kind", "delete", "cluster", "--name", CLUSTER_NAME])


if __name__ == "__main__":
    main()
