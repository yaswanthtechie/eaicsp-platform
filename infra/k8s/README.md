# EAICSP on Kubernetes (local, kind)

R16-A1 (#402). Runs every FastAPI service on `develop` plus the data stores on a
local [kind](https://kind.sigs.k8s.io/) cluster with one command.

```bash
cp .env.example .env      # once; fill in every *_PASSWORD and SECRET_KEY
make k8s-up               # create cluster, build + load images, apply, wait
make k8s-smoke            # PASS/FAIL per service /health
make k8s-down             # delete the cluster
```

Without `make` (plain Windows PowerShell), call the scripts directly:

```powershell
python infra/k8s/scripts/k8s_up.py
python infra/k8s/scripts/smoke_check.py
python infra/k8s/scripts/k8s_down.py
```

## Prerequisites

| Tool | Why | Check |
|---|---|---|
| Docker Desktop | builds images, runs the kind node | `docker info` |
| kind 0.23+ | local cluster | `kind version` |
| kubectl 1.27+ | apply and wait (Kustomize built in) | `kubectl version --client` |
| Python 3.10+ | the scripts (standard library only) | `python --version` |
| GNU Make (optional) | `make k8s-*` shortcuts | `make --version` |

Give Docker about 6-8 GB of memory, the same as the full compose stack.

## Kustomize, not Helm: why

- `kubectl` already contains Kustomize, so nobody installs another tool.
- The manifests stay plain YAML that reads the same as what is applied.
  `kubectl kustomize infra/k8s/overlays/local` prints exactly what goes to the cluster.
- We need one template reused six times plus one environment overlay. Kustomize
  components and overlays cover that without a templating language.

Helm becomes the better choice if we later publish the platform for others to
install with many tunable values. For one team and one local overlay it is extra weight.

## Layout

```
infra/k8s/
├── templates/fastapi-service/   # the ONE reusable FastAPI template (Kustomize component)
├── base/
│   ├── namespace.yaml
│   ├── stores/                  # postgres, redis, kafka, clickhouse, minio (+bucket job), mlflow
│   └── services/<name>/         # one small folder per FastAPI service
├── overlays/local/              # kind: image tags :local, imagePullPolicy Never
├── kind/cluster.yaml            # kind cluster definition
└── scripts/                     # up, down, build images, .env -> Secret, smoke check
```

### The FastAPI template

`templates/fastapi-service/` holds a Deployment and a Service with:

- ConfigMap for non-secret settings (`envFrom`, ConfigMap named after the service)
- Secret references for passwords, keys and DB URLs (`secretKeyRef` into `eaicsp-secrets`)
- resource requests and limits (100m / 256Mi requested, 500m / 512Mi limit)
- startup, readiness and liveness probes on the service's existing `/health`
- a `wait-for-deps` init container, so `alembic upgrade head` in the image's
  CMD does not crash-loop while Postgres or Kafka is still starting
- `enableServiceLinks: false`, so Kubernetes does not inject env vars like
  `KAFKA_PORT` that clash with app settings

A service folder only contains what is different about that service:

| File | What it says |
|---|---|
| `meta.yaml` | name, image, port, health path, dependencies (`host:port` list) |
| `kustomization.yaml` | uses the template; non-secret env as ConfigMap literals |
| `env.yaml` | which Secret keys become which env vars (only if the service needs any) |

`meta.yaml` is marked `config.kubernetes.io/local-config`, so Kustomize uses it
while building and never applies it to the cluster.

To add a service: copy `base/services/logistics/`, change `meta.yaml`, add
the folder to `base/kustomization.yaml`, add the image to
`overlays/local/kustomization.yaml` and the service to `SERVICES` in
`scripts/_common.py`.

### Services included

| Service | Port | Health | Depends on (init container) |
|---|---:|---|---|
| platform | 8005 | `/health` | postgres, redis, kafka |
| compliance | 8003 | `/health` | postgres, kafka, platform |
| inventory | 8001 | `/health` | postgres, redis, kafka, platform, compliance |
| logistics | 8002 | `/health` | none |
| supplier-portal | 8004 | `/health` | postgres, minio, kafka, platform, compliance |
| api-gateway | 8000 | `/health` | platform |

Service names and ports match docker compose, so in-cluster URLs are the same
(`http://platform:8005`, `kafka:9092`, `postgres:5432`, ...). Env vars come
from `infra/docker-compose.yml`.

The gateway's `/health` pings every downstream service, so its liveness probe
only checks the TCP port. A slow downstream never restarts the gateway.

### Not included, and why

| Workload | Reason |
|---|---|
| anomaly-detector, eta-consumer, anomaly-simulator | Kafka consumers/producers, not FastAPI services; no health endpoint. Follow-up. |
| Forecast serving (port 8007) | Not in `infra/docker-compose.yml`, and `ml-services/demand-forecast/prophet/` has no Dockerfile. |
| supplier-risk (8006) | No Dockerfile on `develop`. |
| Airflow, MongoDB, InfluxDB | Optional for this issue. |

## Data stores: local and demo only

**This is not the production data layer.** Each store is a single-replica
StatefulSet with a small volume on the kind node's disk: no replication, no
backups, no TLS, no tuning. `make k8s-down` deletes all of it. Production
should use managed services or operators chosen separately.

| Store | Image | In-cluster address |
|---|---|---|
| PostgreSQL | postgres:16-alpine | `postgres:5432` (same `init-schemas.sh` as compose) |
| Redis | redis:7.2-alpine | `redis:6379` |
| Kafka (KRaft) | apache/kafka:4.0.0 | `kafka:9092` |
| ClickHouse | clickhouse/clickhouse-server:24.8 | `clickhouse:8123` |
| MinIO | built from `infra/minio/Dockerfile` | `minio:9000`, buckets made by job `minio-buckets` |
| MLflow | python:3.12-slim + pip install | `mlflow:5000` (first start needs internet, a few minutes) |

## Secrets

No secret value is in any committed file. `scripts/setup_secrets.py`:

1. reads your local `.env` (gitignored), the same file docker compose uses
2. stops if a required key is missing or still a placeholder
3. builds the in-cluster DB URLs (passwords URL-encoded) and the MinIO client URL
4. applies Secret `eaicsp-secrets` by piping it to `kubectl apply -f -` on
   stdin, so values never land on disk, on a command line or in output
   (only key names are printed)

It also creates ConfigMap `postgres-init` from `infra/postgres/init-schemas.sh`.

After changing `.env`: `make k8s-secrets`, then
`kubectl --context kind-eaicsp -n eaicsp rollout restart deployment`.

Postgres only runs `init-schemas.sh` on an empty volume. If you change DB
passwords after the first start, run `make k8s-down` and `make k8s-up` again.

## Everyday commands

```bash
kubectl config use-context kind-eaicsp
kubectl -n eaicsp get pods
kubectl -n eaicsp logs deploy/inventory --all-containers
kubectl -n eaicsp port-forward svc/api-gateway 8000:8000   # gateway on localhost:8000
python infra/k8s/scripts/k8s_up.py --skip-build             # re-apply without rebuilding
python infra/k8s/scripts/build_images.py                    # rebuild + reload images only
kubectl kustomize infra/k8s/overlays/local                  # see what will be applied
```

## Troubleshooting

| Symptom | Check |
|---|---|
| Pod stuck in `Init:0/1` | Its `wait-for-deps` is waiting: `kubectl -n eaicsp logs <pod> -c wait-for-deps` |
| `ErrImageNeverPull` | Image not loaded into kind: `python infra/k8s/scripts/build_images.py` |
| `CreateContainerConfigError` | Secret missing a key: `make k8s-secrets` |
| Service `CrashLoopBackOff` after DB password change | Old volume: `make k8s-down && make k8s-up` |
| mlflow slow to become ready | It pip-installs on start; give it a few minutes |
