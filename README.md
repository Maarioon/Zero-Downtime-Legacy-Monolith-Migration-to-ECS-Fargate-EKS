# Zero-Downtime Legacy Monolith Migration to ECS Fargate / EKS

Move a legacy billing/order monolith to containers behind an ALB with weighted traffic shifting, dual-write reconciliation and pooled database connections.

![Architecture](docs/architecture.svg)

## Problem

Core systems moving off aging servers face strict maintenance windows and zero tolerance for lost transactions. The risks are local-disk state, database drift during cutover, and connection exhaustion from autoscaled tasks.

## Architecture

- The monolith is containerized and pushed to ECR; the new service runs on ECS Fargate (or EKS) behind an ALB with two weighted target groups (legacy and new).
- A shift controller moves weight in steps (5, 25, 50, 100) and only advances when the error rate stays under a threshold; any breach rolls back to the previous weight.
- During the cutover writes go to both databases; a reconciler compares rows by key and version to find drift and late writes without double-applying orders.
- Connection pool sizing is computed from task count so the database limit is never exceeded (RDS Proxy in front of Aurora).

| Component | Role |
|---|---|
| `migrate/shift.py` | Weighted traffic-shift controller with error-rate gate and rollback |
| `migrate/reconcile.py` | Legacy vs target diff by key/version; classifies missing, stale, conflicting |
| `migrate/pool.py` | Max tasks and per-task pool size from the DB connection limit |
| `terraform/` | ECR repo, ALB listener with weighted target groups |

## Operational challenges and how this design handles them

| Challenge | Approach |
|---|---|
| Local disk and sticky sessions | Checklist in `docs/containerization.md`: externalize sessions (ElastiCache/DB) and temp files (S3/EFS) before the first shift |
| Cutover drift | Reconciler runs continuously; cutover is allowed only when drift is zero |
| Connection exhaustion | Pool maths plus RDS Proxy; autoscaling max is derived, not guessed |
| Bad release during shift | Gate + rollback at every step |

## Getting started

```bash
pip install -r requirements-dev.txt && python -m pytest
cd terraform && terraform init -backend=false && terraform validate
```

## How to prove it works

- `pytest`: shift advances on healthy steps, rolls back on errors; reconciler classifies drift; pool maths never exceeds the limit.
- `terraform validate`.

## Layout

```
src dirs   migrate
terraform/  infrastructure
other       docs
tests/      unit tests
```

## License

MIT
