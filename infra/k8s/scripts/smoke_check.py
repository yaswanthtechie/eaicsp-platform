"""`make k8s-smoke`: call every service's /health through kubectl
port-forward and print PASS or FAIL per service.

Exit code 0 only if every service passes.

Usage: python infra/k8s/scripts/smoke_check.py [--base-port 18000]
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
import urllib.error
import urllib.request

from _common import KUBE_CONTEXT, NAMESPACE, SERVICES, log, require_tools

HEALTH_PATH = "/health"


def check(name: str, port: int, local_port: int, timeout: float) -> tuple[bool, str]:
    pf = subprocess.Popen(
        ["kubectl", "--context", KUBE_CONTEXT, "-n", NAMESPACE, "port-forward",
         f"svc/{name}", f"{local_port}:{port}"],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
    )
    url = f"http://127.0.0.1:{local_port}{HEALTH_PATH}"
    try:
        deadline = time.monotonic() + timeout
        last_error = "port-forward did not start"
        while time.monotonic() < deadline:
            if pf.poll() is not None:
                return False, f"port-forward exited: {(pf.stderr.read() or '').strip()}"
            try:
                with urllib.request.urlopen(url, timeout=10) as resp:
                    return resp.status == 200, f"HTTP {resp.status}"
            except urllib.error.HTTPError as exc:
                return False, f"HTTP {exc.code}"
            except (urllib.error.URLError, ConnectionError, TimeoutError) as exc:
                last_error = str(getattr(exc, "reason", exc))
                time.sleep(0.5)
        return False, last_error
    finally:
        pf.terminate()
        try:
            pf.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pf.kill()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-port", type=int, default=18000,
                        help="first local port used for port-forwards (default 18000)")
    parser.add_argument("--timeout", type=float, default=20.0)
    args = parser.parse_args()

    require_tools("kubectl")
    results = []
    for offset, (name, (_, port)) in enumerate(SERVICES.items()):
        ok, detail = check(name, port, args.base_port + offset, args.timeout)
        results.append((name, ok, detail))

    print()
    print(f"{'service':<18}{'result':<8}detail")
    for name, ok, detail in results:
        print(f"{name:<18}{'PASS' if ok else 'FAIL':<8}{detail}")
    failed = [n for n, ok, _ in results if not ok]
    print()
    if failed:
        log(f"{len(failed)} of {len(results)} services FAILED: {', '.join(failed)}")
        sys.exit(1)
    log(f"all {len(results)} services PASS")


if __name__ == "__main__":
    main()
