# Service Contracts

Shared contracts between services: Kafka event schemas (`events/`), HTTP APIs (`openapi/`) and ClickHouse tables (`clickhouse/`).

## Setup

```bash
pip install -r contracts/requirements.txt
```

## Run the checker

```bash
make -C contracts check                         # validate every contract
make -C contracts check AGAINST=origin/develop  # also fail on breaking changes
make -C contracts test                          # checker unit tests
```

Without make: `python contracts/contract_check.py contracts/ [--against origin/develop]`.

Every finding names the file, the field and the rule:

```
[events/forecast.batch.completed.v1.json] ERROR | field=properties.event_version | rule=missing_event_version | ...
```

Exit code 0 = all contracts pass, 1 = at least one ERROR.

## What is checked

- Every `events/*.vN.json` is a valid JSON Schema with const `event_type` and `event_version`.
- Every example in `events/examples/` matches its own schema AND `events/envelope.v1.json`.
- Every `openapi/*.yaml` is valid OpenAPI, and its inline `example` / `examples` match their schemas. `verify_contract.json` and `analytics-realtime.md` are not OpenAPI YAML and are skipped.

## Naming rules

- Event schema: `events/<domain>.<entity>.<action>.v<N>.json`, for example `inventory.po.approved.v1.json`.
- Example: same file name in `events/examples/`, for example `events/examples/inventory.po.approved.v1.json`. No `.example.json` suffix.
- Every schema has exactly one example, and every example has a schema.

## Breaking-change rules (`--against`)

Compared with the commit your branch started from (the merge-base), each changed contract fails on, in the same version:

| Rule | Meaning |
|---|---|
| `required_field_removed` | a required field was removed or renamed |
| `type_changed` | a field's type changed |
| `enum_value_removed` | an allowed enum value was removed |
| `field_became_required` | an optional field became required |
| `contract_removed` / `endpoint_removed` | a schema file or an API path was deleted |
| `response_removed` | an API response status or media type was deleted |
| `schema_removed` | an OpenAPI component schema was deleted |

Adding an optional field passes. To make a breaking change, add a new version file (`v2` next to `v1`), keep `v1` unchanged, and tell the consumers on their issue first.

### Contract Coverage Report

Scan the repository read-only to report event schema versions, example validation status, Kafka producers/consumers (`services/`, `ml-services/`, `data-platform/`), uncontracted topics, and OpenAPI specs missing from API Gateway `SERVICE_ROUTES`:

```bash
# Print Markdown table for PRs / Friday review
python contracts/contract_check.py coverage --repo-root . --format markdown

# Print Markdown and also export JSON
python contracts/contract_check.py coverage --repo-root . --format markdown --json-out coverage_report.json

# Print JSON only
python contracts/contract_check.py coverage --repo-root . --format json
```

#### Exit codes:
- 0 — No real errors (warnings such as no consumer, no producer, unused, or unmatched OpenAPI specs still exit 0).
- 1 — One or more examples fail schema/envelope validation, or a Kafka topic used in code has no matching contract.
