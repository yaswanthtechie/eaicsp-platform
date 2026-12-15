"""Build the EAICSP images with docker and load them into the kind cluster.

Uses each service's existing Dockerfile unchanged.

Usage: python infra/k8s/scripts/build_images.py [--no-load]
"""

from __future__ import annotations

import argparse

from _common import CLUSTER_NAME, LOCAL_IMAGES, REPO_ROOT, log, require_tools, run


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-load", action="store_true", help="build only, do not load into kind")
    args = parser.parse_args()

    require_tools("docker", *([] if args.no_load else ["kind"]))
    for image, context in LOCAL_IMAGES.items():
        log(f"building {image}")
        run(["docker", "build", "-t", image, str(REPO_ROOT / context)])

    if not args.no_load:
        log(f"loading {len(LOCAL_IMAGES)} images into kind cluster '{CLUSTER_NAME}'")
        run(["kind", "load", "docker-image", "--name", CLUSTER_NAME, *LOCAL_IMAGES])


if __name__ == "__main__":
    main()
