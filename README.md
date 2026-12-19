# Zero-Downtime Legacy Monolith Migration to ECS Fargate / EKS

> **New here? Start with the [step-by-step guide](docs/STEP-BY-STEP.md)** and the **[hands-on walkthrough](docs/WALKTHROUGH.md).** The guide walks through prerequisites, setup, building each component, deploying, verifying, troubleshooting and adapting the project to your own.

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

Full detail, with Windows and macOS/Linux commands, expected output and troubleshooting, is in the [step-by-step guide](docs/STEP-BY-STEP.md). The short version:

1. Install Git and Python 3.11+ (add Docker Desktop and Terraform if the guide's prerequisites list them).
2. Clone and enter the repo: `git clone https://github.com/Maarioon/Zero-Downtime-Legacy-Monolith-Migration-to-ECS-Fargate-EKS.git` then `cd` into it.
3. Create and activate a virtual environment: `python -m venv .venv` then `.\.venv\Scripts\Activate.ps1` (Windows) or `source .venv/bin/activate` (macOS/Linux).
4. Install and test:

```bash
pip install -r requirements-dev.txt && python -m pytest
cd terraform && terraform init -backend=false && terraform validate
```

5. Continue with *Build and understand it, step by step* in the guide to run the stack, deploy and adapt it.

## How to prove it works

- `pytest`: shift advances on healthy steps, rolls back on errors; reconciler classifies drift; pool maths never exceeds the limit.
- `terraform validate`.

## Layout

Every tracked file and what it is for (the step-by-step guide explains each one in depth):

| Path | What it is |
|---|---|
| `.github/workflows/ci.yml` | GitHub Actions pipeline (lint, test, validate on every push and pull request) |
| `README.md` | Project overview |
| `conftest.py` | pytest configuration so tests can import the project from the repo root |
| `docs/architecture.md` | Documentation |
| `docs/containerization.md` | Documentation |
| `migrate/pool.py` | Connection budget: tasks x pool_size must stay below the database limit with headroom. |
| `migrate/reconcile.py` | Compare legacy and target records keyed by id with a monotonically increasing version. |
| `migrate/shift.py` | Stepwise weighted traffic shift with an error-rate gate. |
| `requirements-dev.txt` | Python dependencies |
| `terraform/main.tf` | Terraform configuration (5 resources, 4 variables) |
| `terraform/versions.tf` | Terraform and provider version pins |
| `tests/test_core.py` | Unit tests (5 test functions) |

## License

MIT
