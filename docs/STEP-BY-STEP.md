# Zero-Downtime Legacy Monolith Migration to ECS Fargate / EKS: step-by-step guide

> Follow this document from top to bottom and you will have the whole project running on your own machine, understand every moving part, and know exactly what to change to build your own version. Commands are given for **Windows PowerShell** and for **macOS / Linux (bash)** wherever they differ.

## Contents

1. [What you are building](#what-you-are-building)
2. [Prerequisites](#prerequisites)
3. [Get the code](#get-the-code)
4. [Project map: what every file is for](#project-map-what-every-file-is-for)
5. [Set up your local environment](#set-up-your-local-environment)
6. [Build and understand it, step by step](#build-and-understand-it-step-by-step)
7. [Deploy the infrastructure](#deploy-the-infrastructure)
8. [Verify it works](#verify-it-works)
9. [How the CI pipeline protects you](#how-the-ci-pipeline-protects-you)
10. [Make it your own](#make-it-your-own)
11. [Troubleshooting](#troubleshooting)
12. [Clean up](#clean-up)
13. [Further reading](#further-reading)

## What you are building

Move a legacy billing/order monolith to containers behind an ALB with weighted traffic shifting, dual-write reconciliation and pooled database connections.

**The problem it solves.** Core systems moving off aging servers face strict maintenance windows and zero tolerance for lost transactions. The risks are local-disk state, database drift during cutover, and connection exhaustion from autoscaled tasks.

![Architecture](architecture.svg)

*Figure 1: the architecture you will assemble. The same diagram, with a written walkthrough of every box and arrow, is in [architecture.md](architecture.md).*

| | |
|---|---|
| Difficulty | Intermediate |
| Time to reproduce | 3 to 5 hours including cloud deployment |
| What you need | Git, Python 3.11+, Terraform 1.5+, AWS CLI v2 |
| Cloud cost | Deploying the Terraform creates billable AWS resources; see [Clean up](#clean-up). Running the tests costs nothing. |

**How much has been verified.** The unit tests pass (5 tests on the last run). `terraform validate` passes for the Terraform in this repo, but it has **not** been applied to a real AWS account by the author, so read the plan carefully before you apply. Anything not listed here is a design described in the documentation rather than something measured.

## Prerequisites

Install each tool below, then run its check command. Every check should print a version number rather than an error.

| Tool | Windows (PowerShell) | macOS (Homebrew) | Check |
|---|---|---|---|
| Git | `winget install --id Git.Git -e` | `brew install git` | `git --version` |
| Python 3.12+ | `winget install --id Python.Python.3.12 -e` | `brew install python@3.12` | `python --version` |
| Terraform 1.6.0+ | `winget install --id Hashicorp.Terraform -e` | `brew install hashicorp/tap/terraform` | `terraform version` |
| AWS CLI v2 | `winget install --id Amazon.AWSCLI -e` | `brew install awscli` | `aws --version` |

On Linux use your package manager (`apt`, `dnf`, ...) or the vendor's download page for the same tools.

**An AWS account** is also required for the deployment steps. Create one at <https://aws.amazon.com>, then create an IAM user or SSO profile for yourself (do not use the root user for daily work), and configure it:

```bash
aws configure sso        # recommended: short-lived credentials
# or: aws configure         # access key + secret for an IAM user
aws sts get-caller-identity   # prints the account you are about to change
```
Always run that last command before `terraform apply`. It prints the account ID and ARN that Terraform will act on. **Never paste that account ID into a public repository, issue or screenshot.**

## Get the code

```bash
git clone https://github.com/Maarioon/Zero-Downtime-Legacy-Monolith-Migration-to-ECS-Fargate-EKS.git
cd Zero-Downtime-Legacy-Monolith-Migration-to-ECS-Fargate-EKS
```
Look around before you run anything:

```bash
ls            # macOS / Linux
dir           # Windows
```
## Project map: what every file is for

| Path | What it is |
|---|---|
| `.editorconfig` | Editor formatting rules |
| `.github/workflows/ci.yml` | GitHub Actions pipeline (lint, test, validate on every push and pull request) |
| `.gitignore` | Files Git must never track (virtualenvs, state, secrets) |
| `LICENSE` | MIT license |
| `README.md` | Project overview |
| `conftest.py` | pytest configuration so tests can import the project from the repo root |
| `docs/architecture.md` | Documentation |
| `docs/architecture.svg` | Architecture diagram (vector) |
| `docs/containerization.md` | Documentation |
| `migrate/__init__.py` | Package marker |
| `migrate/pool.py` | Connection budget: tasks x pool_size must stay below the database limit with headroom. |
| `migrate/reconcile.py` | Compare legacy and target records keyed by id with a monotonically increasing version. |
| `migrate/shift.py` | Stepwise weighted traffic shift with an error-rate gate. |
| `requirements-dev.txt` | Python dependencies |
| `terraform/.terraform.lock.hcl` | Pinned provider checksums (commit this file) |
| `terraform/main.tf` | Terraform configuration (5 resources, 4 variables) |
| `terraform/versions.tf` | Terraform and provider version pins |
| `tests/__init__.py` | Package marker |
| `tests/test_core.py` | Unit tests (5 test functions) |

## Set up your local environment

**Step 1. Create an isolated Python environment** so this project's packages do not mix with anything else on your machine.

Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```
If PowerShell refuses to run the script, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once and retry.

macOS / Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
```
Your prompt now starts with `(.venv)`. Everything you install from here stays inside this folder.

**Step 2. Install the dependencies.**

```bash
pip install -r requirements-dev.txt
```
`requirements-dev.txt` lists exactly what is needed:

```text
pytest>=8
```
**Step 3. Run the tests.** This is the quickest way to prove your environment is correct.

```bash
python -m pytest -v
```
What you should see: every test line ending in `PASSED`, and a final summary like:

```text
5 passed, 1 warning in 0.11s
```
## Build and understand it, step by step

This is the heart of the guide. Each step explains **what** you are building, **why** it is designed that way, and shows the real code from this repository so you can copy the approach for your own project.

### Step 1. The monolith is containerized and pushed to ECR; the new service runs on ECS Fargate...

**What and why.** The monolith is containerized and pushed to ECR; the new service runs on ECS Fargate (or EKS) behind an ALB with two weighted target groups (legacy and new).

**Implemented in Terraform.** This step is infrastructure, so it is built by these resources (see the full variable and resource tables in [Deploy the infrastructure](#deploy-the-infrastructure)):

| Resource | Name | Purpose |
|---|---|---|
| `aws_ecr_repository` | `app` | Container image registry |
| `aws_lb` | `app` | Application / network load balancer |
| `aws_lb_target_group` | `legacy` | Target group behind a load balancer |
| `aws_lb_target_group` | `new` | Target group behind a load balancer |
| `aws_lb_listener` | `http` | Load balancer listener |

To build this step yourself: copy the resource blocks into your own `.tf` file, change the names, run `terraform validate`, then `terraform plan` and read the plan before applying.

**Checkpoint 1.** Re-read the files above and confirm you can explain what each one does before moving on. If a test fails, the failure message names the exact function and the expected value.

### Step 2. A shift controller moves weight in steps (5, 25, 50, 100) and only advances when the...

**What and why.** A shift controller moves weight in steps (5, 25, 50, 100) and only advances when the error rate stays under a threshold; any breach rolls back to the previous weight.

**Status of this step.** This repository documents the step as part of the design, but does not ship a separate source file for it. To build it yourself: write the smallest module or script that does exactly this one job, give it a unit test in `tests/` that fails first, then connect it to the neighbouring steps using the data shapes shown in the surrounding code.

### Step 3. During the cutover writes go to both databases; a reconciler compares rows by key and...

**What and why.** During the cutover writes go to both databases; a reconciler compares rows by key and version to find drift and late writes without double-applying orders.

**Status of this step.** This repository documents the step as part of the design, but does not ship a separate source file for it. To build it yourself: write the smallest module or script that does exactly this one job, give it a unit test in `tests/` that fails first, then connect it to the neighbouring steps using the data shapes shown in the surrounding code.

### Step 4. Connection pool sizing is computed from task count so the database limit is never...

**What and why.** Connection pool sizing is computed from task count so the database limit is never exceeded (RDS Proxy in front of Aurora).

**Status of this step.** This repository documents the step as part of the design, but does not ship a separate source file for it. To build it yourself: write the smallest module or script that does exactly this one job, give it a unit test in `tests/` that fails first, then connect it to the neighbouring steps using the data shapes shown in the surrounding code.

### Step 5. Supporting files that wire the pieces together

**What and why.** Supporting files that wire the pieces together

**Files for this step:** `migrate/pool.py`, `migrate/reconcile.py`, `migrate/shift.py`

`migrate/pool.py` explained: Connection budget: tasks x pool_size must stay below the database limit with headroom.

| Name | Kind | Signature | Notes |
|---|---|---|---|
| `max_tasks` | def | `(db_max_connections: int, pool_per_task: int, reserved: int=10, headroom: float=0.2) -> int` | Raises: `ValueError('database limit too low for even one task')` |
| `pool_per_task` | def | `(db_max_connections: int, tasks: int, reserved: int=10, headroom: float=0.2) -> int` | see source |

**Reading guide.** Read the code in this order; each entry says what the function takes, what it decides, what it calls and what it gives back, so you can follow the logic before reading the lines.

- `max_tasks` (line 5)
  - **Takes** `db_max_connections` (`int`), `pool_per_task` (`int`), `reserved` (`int`), `headroom` (`float`)
  - **Decides on** `usable < pool_per_task`
  - **Calls** `ValueError`
  - **Returns** `usable // pool_per_task`
  - **Raises** `ValueError('database limit too low for even one task')`
- `pool_per_task` (line 12)
  - **Takes** `db_max_connections` (`int`), `tasks` (`int`), `reserved` (`int`), `headroom` (`float`)
  - **Returns** `max(1, usable // tasks)`

<details>
<summary><code>migrate/pool.py</code> (14 lines) &mdash; click to read the full file</summary>

```python
"""Connection budget: tasks x pool_size must stay below the database limit with headroom."""
from __future__ import annotations


def max_tasks(db_max_connections: int, pool_per_task: int, reserved: int = 10, headroom: float = 0.2) -> int:
    usable = int((db_max_connections - reserved) * (1 - headroom))
    if usable < pool_per_task:
        raise ValueError("database limit too low for even one task")
    return usable // pool_per_task


def pool_per_task(db_max_connections: int, tasks: int, reserved: int = 10, headroom: float = 0.2) -> int:
    usable = int((db_max_connections - reserved) * (1 - headroom))
    return max(1, usable // tasks)
```

</details>

`migrate/reconcile.py` explained: Compare legacy and target records keyed by id with a monotonically increasing version.

| Name | Kind | Signature | Notes |
|---|---|---|---|
| `diff` | def | `(legacy: dict[str, dict], target: dict[str, dict]) -> dict[str, list[str]]` | see source |
| `ready_for_cutover` | def | `(d: dict[str, list[str]]) -> bool` | see source |
| `apply_late_write` | def | `(target: dict[str, dict], rec: dict) -> bool` | Idempotent: applies only if newer than what the target already holds. |

**Reading guide.** Read the code in this order; each entry says what the function takes, what it decides, what it calls and what it gives back, so you can follow the logic before reading the lines.

- `diff` (line 5)
  - **Takes** `legacy` (`dict[str, dict]`), `target` (`dict[str, dict]`)
  - **Decides on** `t is None`; `t['version'] < l['version']`; `t['version'] == l['version'] and t['amount'] != l['amount']`
  - **Returns** `{k: sorted(v) for k, v in out.items()}`
- `ready_for_cutover` (line 19)
  - **Takes** `d` (`dict[str, list[str]]`)
  - **Calls** `any`
  - **Returns** `not any((d[k] for k in ('missing_in_target', 'stale_in_target', 'confl`
- `apply_late_write` (line 23): Idempotent: applies only if newer than what the target already holds.
  - **Takes** `target` (`dict[str, dict]`), `rec` (`dict`)
  - **Decides on** `cur is not None and cur['version'] >= rec['version']`
  - **Returns** `True`; `False`

<details>
<summary><code>migrate/reconcile.py</code> (29 lines) &mdash; click to read the full file</summary>

```python
"""Compare legacy and target records keyed by id with a monotonically increasing version."""
from __future__ import annotations


def diff(legacy: dict[str, dict], target: dict[str, dict]) -> dict[str, list[str]]:
    out = {"missing_in_target": [], "stale_in_target": [], "conflict": [], "extra_in_target": []}
    for k, l in legacy.items():
        t = target.get(k)
        if t is None:
            out["missing_in_target"].append(k)
        elif t["version"] < l["version"]:
            out["stale_in_target"].append(k)
        elif t["version"] == l["version"] and t["amount"] != l["amount"]:
            out["conflict"].append(k)       # same version, different content: needs a human
    out["extra_in_target"] = [k for k in target if k not in legacy]
    return {k: sorted(v) for k, v in out.items()}


def ready_for_cutover(d: dict[str, list[str]]) -> bool:
    return not any(d[k] for k in ("missing_in_target", "stale_in_target", "conflict"))


def apply_late_write(target: dict[str, dict], rec: dict) -> bool:
    """Idempotent: applies only if newer than what the target already holds."""
    cur = target.get(rec["id"])
    if cur is not None and cur["version"] >= rec["version"]:
        return False
    target[rec["id"]] = rec
    return True
```

</details>

`migrate/shift.py` explained: Stepwise weighted traffic shift with an error-rate gate.

| Name | Kind | Signature | Notes |
|---|---|---|---|
| `ShiftController` | class | `` | Methods: `weight`, `evaluate` |

**Reading guide.** Read the code in this order; each entry says what the function takes, what it decides, what it calls and what it gives back, so you can follow the logic before reading the lines.

- `ShiftController.__init__` (line 8)
  - **Takes** `max_error_rate` (`float`), `min_requests` (`int`)
  - **Updates state** `self.history`
- `ShiftController.weight` (line 13)
  - **Returns** `STEPS[self.idx]`
- `ShiftController.evaluate` (line 16): Call after each observation window. Returns 'advance' | 'hold' | 'rollback' | 'done'.
  - **Takes** `requests` (`int`), `errors` (`int`)
  - **Decides on** `requests < self.min_requests`; `errors / requests > self.max_error_rate`; `self.idx == len(STEPS) - 1`
  - **Updates state** `self.idx`
  - **Returns** `'advance'`; `'hold'`; `'rollback'`

<details>
<summary><code>migrate/shift.py</code> (28 lines) &mdash; click to read the full file</summary>

```python
"""Stepwise weighted traffic shift with an error-rate gate."""
from __future__ import annotations

STEPS = [0, 5, 25, 50, 100]


class ShiftController:
    def __init__(self, max_error_rate: float = 0.01, min_requests: int = 200):
        self.idx, self.max_error_rate, self.min_requests = 0, max_error_rate, min_requests
        self.history = [0]

    @property
    def weight(self) -> int:
        return STEPS[self.idx]

    def evaluate(self, requests: int, errors: int) -> str:
        """Call after each observation window. Returns 'advance' | 'hold' | 'rollback' | 'done'."""
        if requests < self.min_requests:
            return "hold"                                    # not enough traffic to judge
        if errors / requests > self.max_error_rate:
            self.idx = max(0, self.idx - 1)
            self.history.append(self.weight)
            return "rollback"
        if self.idx == len(STEPS) - 1:
            return "done"
        self.idx += 1
        self.history.append(self.weight)
        return "advance"
```

</details>

**Checkpoint 5.** Run `python -m pytest -v` again; the tests that exercise these files must still pass. If a test fails, the failure message names the exact function and the expected value.

## Deploy the infrastructure

> **Read this first.** The commands below create real AWS resources in your account, and some of them cost money while they exist. `terraform plan` is free and changes nothing, so always run it and read it before `apply`. When you finish experimenting run `terraform destroy` (see [Clean up](#clean-up)).

### Terraform root: `terraform`

Files: `main.tf`, `versions.tf`. Providers: aws.

**Variables you can set**

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `vpc_id` | `string` | `"vpc-00000000"` | see the file |
| `subnet_ids` | `list(string)` | `["subnet-00000001", "subnet-00000002"]` | see the file |
| `legacy_weight` | `number` | `100` | see the file |
| `new_weight` | `number` | `0` | see the file |

**Resources it creates and why each exists**

| Resource | Name | Purpose |
|---|---|---|
| `aws_ecr_repository` | `app` | Container image registry |
| `aws_lb` | `app` | Application / network load balancer |
| `aws_lb_target_group` | `legacy` | Target group behind a load balancer |
| `aws_lb_target_group` | `new` | Target group behind a load balancer |
| `aws_lb_listener` | `http` | Load balancer listener |

**Step 1. Move into the folder and download the providers**

```bash
cd terraform
terraform init
```
`init` downloads the provider plugins and prepares the working directory. It is safe to run repeatedly.

**Step 2. Format and validate** (catches typos and wrong argument names without touching AWS)

```bash
terraform fmt -check
terraform validate
```
You should see `Success! The configuration is valid.`

**Step 3. (Optional) override variables.** Create `terraform.tfvars` next to the `.tf` files. It is git-ignored, so values stay private:

```hcl
vpc_id = "vpc-00000000"
subnet_ids = ["subnet-00000001", "subnet-00000002"]
legacy_weight = 100
new_weight = 0
```
**Step 4. Preview the changes**

```bash
terraform plan -out tfplan
```
Read the list. `+` means create, `~` update in place, `-` destroy. On a first run you should see only `+` lines. If you see anything you do not understand, stop and ask before continuing.

**Step 5. Apply exactly the plan you reviewed**

```bash
terraform apply tfplan
```
**Step 6. Confirm the result**

```bash
terraform output
terraform state list
```
<details>
<summary><code>terraform/main.tf</code> (80 lines) &mdash; click to read the full file</summary>

```hcl
provider "aws" {
  region = "us-east-1"
}

variable "vpc_id" {
  type    = string
  default = "vpc-00000000"
}

variable "subnet_ids" {
  type    = list(string)
  default = ["subnet-00000001", "subnet-00000002"]
}

variable "legacy_weight" {
  type    = number
  default = 100
}

variable "new_weight" {
  type    = number
  default = 0
}

resource "aws_ecr_repository" "app" {
  name                 = "legacy-billing"
  image_tag_mutability = "IMMUTABLE"
  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_lb" "app" {
  name               = "billing"
  load_balancer_type = "application"
  internal           = true
  subnets            = var.subnet_ids
}

resource "aws_lb_target_group" "legacy" {
  name        = "billing-legacy"
  port        = 8080
  protocol    = "HTTP"
  target_type = "ip"
  vpc_id      = var.vpc_id
  health_check {
    path = "/health"
  }
}

resource "aws_lb_target_group" "new" {
  name        = "billing-new"
  port        = 8080
  protocol    = "HTTP"
  target_type = "ip"
  vpc_id      = var.vpc_id
  health_check {
    path = "/health"
  }
  deregistration_delay = 60
}

resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.app.arn
  port              = 80
  protocol          = "HTTP"
  default_action {
    type = "forward"
    forward {
      target_group {
        arn    = aws_lb_target_group.legacy.arn
        weight = var.legacy_weight
      }
      target_group {
        arn    = aws_lb_target_group.new.arn
        weight = var.new_weight
      }
    }
  }
}
```

</details>

<details>
<summary><code>terraform/versions.tf</code> (9 lines) &mdash; click to read the full file</summary>

```hcl
terraform {
  required_version = ">= 1.6.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.60"
    }
  }
}
```

</details>

## Verify it works

The tests are the executable specification of the behaviour. Run them all, then one file or one test while you work:

```bash
python -m pytest -v
python -m pytest tests/ -k <word-in-test-name> -v
```
| Test file | Test | What it proves |
|---|---|---|
| `tests/test_core.py` | `test_shift_advances_then_rolls_back_on_errors` | Shift advances then rolls back on errors. |
| `tests/test_core.py` | `test_shift_reaches_done` | Shift reaches done. |
| `tests/test_core.py` | `test_reconcile_classification_and_cutover_gate` | Reconcile classification and cutover gate. |
| `tests/test_core.py` | `test_late_write_is_idempotent` | Late write is idempotent. |
| `tests/test_core.py` | `test_pool_maths_never_exceeds_limit` | Pool maths never exceeds limit. |

To see that a test genuinely protects behaviour, break the code on purpose (for example change a threshold constant), run the tests, watch the matching test fail with a clear message, then undo the change.

**Further checks suggested by the project:**

- `pytest`: shift advances on healthy steps, rolls back on errors; reconciler classifies drift; pool maths never exceeds the limit.
- `terraform validate`.

## How the CI pipeline protects you

`.github/workflows/ci.yml` runs automatically on every push and pull request on GitHub, so nobody can merge code that breaks the checks. Its steps, in order:


Open the **Actions** tab of your fork to watch it run. A red cross means a step failed; click it to read the log, fix the cause locally with the same command, and push again.

<details>
<summary><code>.github/workflows/ci.yml</code> (28 lines) &mdash; click to read the full file</summary>

```yaml
name: ci
on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: read

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.12", cache: pip }
      - run: pip install -r requirements-dev.txt
      - run: python -m pytest -q

  terraform:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: hashicorp/setup-terraform@v3
        with: { terraform_version: 1.9.8 }
      - run: terraform -chdir=terraform fmt -check -recursive
      - run: terraform -chdir=terraform init -backend=false -input=false
      - run: terraform -chdir=terraform validate
```

</details>

## Make it your own

Follow this checklist to turn the project into your own, not a copy of mine:

1. **Fork or copy.** Click *Fork* on GitHub (or `git clone` then delete `.git` and run `git init`) so history starts clean.
2. **Rename identifiers.** Search for the project's resource and package names and replace them with yours: `git grep -n "<old-name>"`.
3. **Set your own values.** Put your region, domain names and sizing in `terraform.tfvars`; nothing account-specific is committed. Never commit state files or credentials.
4. **Change one resource at a time.** Edit a `.tf` file, run `terraform plan`, read the diff, apply, and commit. Small steps are easy to roll back.
5. **Keep the tests green.** They are your safety net when you change thresholds, schemas or rules.
6. **Update the diagram** in `docs/architecture.svg` and the notes in `docs/architecture.md` whenever the design changes, so the documentation stays true.
7. **Never commit secrets or account IDs.** Use environment variables or a secret manager; `.gitignore` already excludes common secret files.

### Design decisions you should understand before changing anything

| Challenge | Approach |
|---|---|
| Local disk and sticky sessions | Checklist in `docs/containerization.md`: externalize sessions (ElastiCache/DB) and temp files (S3/EFS) before the first shift |
| Cutover drift | Reconciler runs continuously; cutover is allowed only when drift is zero |
| Connection exhaustion | Pool maths plus RDS Proxy; autoscaling max is derived, not guessed |
| Bad release during shift | Gate + rollback at every step |

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `python` is not recognized | Python not on PATH | Reinstall and tick *Add python.exe to PATH*; or use `py` on Windows |
| `ModuleNotFoundError` when running tests | Virtual environment not active or dependencies not installed | Activate `.venv`, then re-run the install command |
| PowerShell: *running scripts is disabled* | Execution policy | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| `pytest` collects 0 tests | Wrong directory | Run it from the repository root, where `conftest.py` lives |
| `Error: No valid credential sources found` | AWS credentials missing or expired | `aws sso login` or `aws configure`, then `aws sts get-caller-identity` |
| `AccessDenied` during apply | The IAM identity lacks permission | Attach the permissions the failing service needs; the message names the action |
| `BucketAlreadyExists` / name taken | S3 and some other names are global | Add a unique suffix variable to the name |
| `Error acquiring the state lock` | A previous run was interrupted | Confirm nobody else is running, then `terraform force-unlock <ID>` |
| Plan wants to destroy something unexpectedly | Resource renamed or moved | Use `terraform state mv` or a `moved` block instead of recreating |
| Provider download fails (`PROTOCOL_ERROR`, timeout) | Flaky network | Re-run `terraform init`; set `TF_PLUGIN_CACHE_DIR` to cache providers |

## Clean up

Destroy cloud resources as soon as you finish so they stop costing money:

```bash
terraform destroy
```
Review the list, type `yes`, and wait. Afterwards check the AWS console (or `terraform state list`, which should be empty). Some resources such as KMS keys are scheduled for deletion after a waiting period; that is normal.

Leave the Python environment with `deactivate` and delete the `.venv` folder when you no longer need it.

## Further reading

- [Terraform AWS provider docs](https://registry.terraform.io/providers/hashicorp/aws/latest/docs)
- [pytest documentation](https://docs.pytest.org/)
- [AWS documentation](https://docs.aws.amazon.com/)
- [GitHub Actions documentation](https://docs.github.com/actions)

- Architecture write-up for this repo: [architecture.md](architecture.md)

