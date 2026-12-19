# Hands-on walkthrough: move a legacy app to containers without downtime

Moving a working monolith to containers is risky for three reasons: the new copy might misbehave under real traffic, the new copy might **exhaust the old database's connections**, and the old and new data stores might **disagree** when you cut over. This project turns each risk into a small tested function: a **weighted traffic shifter with an error gate**, a **connection budget calculator**, and a **reconciliation diff**. The Terraform builds the weighted load balancer that makes the gradual shift possible.

Time: about 90 minutes. Python 3.11+ locally; Terraform 1.6+ and a lab AWS account for the cloud part.

---

## The migration pattern

```
              internal ALB (listener weights)
users ---->   legacy target group  (weight 100 -> 95 -> 75 -> 50 -> 0)
              new target group      (weight   0 ->  5 -> 25 -> 50 -> 100)
```

Both versions run side by side. You move traffic in steps, watch the error rate after each step, and **go back** the moment something looks wrong. Nobody is ever taken offline.

---

## Step 1. Tests

```powershell
git clone https://github.com/Maarioon/Zero-Downtime-Legacy-Monolith-Migration-to-ECS-Fargate-EKS.git
cd Zero-Downtime-Legacy-Monolith-Migration-to-ECS-Fargate-EKS
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
pytest -q
```

## Step 2. The traffic shifter (`migrate/shift.py`)

Steps are `0, 5, 25, 50, 100` percent to the new system. After each observation window, call `ShiftController.evaluate(requests, errors)`:

| Condition | Result |
|---|---|
| fewer than 200 requests in the window | `hold`: not enough data to judge, do not move |
| error rate above 1 % | `rollback`: go back one step |
| otherwise, not at 100 | `advance`: go to the next step |
| already at 100 and healthy | `done` |

Real run over nine windows:

```text
(1000 req,  1 err) -> advance  weight 5
(1000 req,  1 err) -> advance  weight 25
(1000 req, 50 err) -> rollback weight 5      <- 5 % errors, back one step
( 100 req,  0 err) -> hold     weight 5      <- too little traffic to judge
(1000 req,  1 err) -> advance  weight 25
(1000 req,  1 err) -> advance  weight 50
(1000 req,  1 err) -> advance  weight 100
(1000 req,  1 err) -> done     weight 100
history: [0, 5, 25, 5, 25, 50, 100]
```

Notice the **hold** rule: judging a step on 100 requests can pass a broken system by luck (or fail a healthy one). Tune `min_requests` and `max_error_rate` to your traffic and error budget.

## Step 3. Do not exhaust the database (`migrate/pool.py`)

Each container task opens its own connection pool, so `tasks x pool_size` must fit under the database's `max_connections`, with some reserved for admins and some headroom. `max_tasks(db_max, pool_per_task, reserved=10, headroom=0.2)` computes `floor((db_max - reserved) * 0.8) // pool`:

```text
max_tasks(100, 10)     -> 7      (72 usable connections / 10 per task)
max_tasks(500, 10)     -> 39
pool_per_task(100, 20) -> 3      (20 tasks share 72 connections)
pool_per_task(100, 2)  -> 36
max_tasks(15, 10)      -> ValueError: database limit too low for even one task
```

This is the classic migration failure: autoscaling happily starts 40 tasks and the old database refuses connections. During the shift the **legacy and new systems share the same database**, so count both fleets. Consider RDS Proxy to pool connections.

## Step 4. Reconcile the data (`migrate/reconcile.py`)

If data is copied to a new store (a new database or schema), compare both sides before cutting over. Each record has an `id`, a monotonically increasing `version` and content (`amount`). `diff(legacy, target)` buckets every difference:

| Bucket | Meaning | Blocks cutover? |
|---|---|---|
| `missing_in_target` | exists in legacy only | yes |
| `stale_in_target` | target version is older | yes |
| `conflict` | same version, **different content** | yes (needs a human) |
| `extra_in_target` | only in the target | no |

Real example (legacy records 1 to 4, target has 1, 2 old, 3 different, and a stray 9):

```text
{'missing_in_target': ['4'], 'stale_in_target': ['2'], 'conflict': ['3'], 'extra_in_target': ['9']}
ready_for_cutover -> False
```

`apply_late_write(target, record)` replays a change that arrived during the migration **only if it is newer** than what the target holds, so replays are idempotent: `True` (applied), then `False` (same version again), then `False` (older version). After the fixes, `diff` shows everything resolved except the harmless extra record and `ready_for_cutover` returns `True`.

## Step 5. The weighted load balancer (`terraform/main.tf`)

- `aws_ecr_repository.app` named `legacy-billing`: **immutable tags** (an image tag can never be overwritten, so what you tested is what runs) and scan on push.
- `aws_lb.app`: an **internal** application load balancer.
- `aws_lb_target_group.legacy` and `.new`: port 8080, type `ip` (works for Fargate and EKS pods), health check `/health`; the new group deregisters connections after 60 s.
- `aws_lb_listener.http`: forwards to **both** groups with weights from variables `legacy_weight` (default 100) and `new_weight` (default 0).

So the shift is a Terraform variable change:

```powershell
cd terraform
terraform apply -var vpc_id=vpc-xxxx -var 'subnet_ids=["subnet-aaa","subnet-bbb"]' -var legacy_weight=95 -var new_weight=5
```

The defaults `vpc-00000000` and the fake subnet IDs are placeholders: pass your real ones or the plan fails. The file does not create the ECS service or the legacy targets; register your legacy hosts in the `legacy` group and run your container service in the `new` group.

## Step 6. Run the cutover as a loop

1. Deploy the container version at weight 0 and check its health and logs.
2. For each step: apply the next weights, wait one window, read requests and errors from the ALB metrics (`RequestCount`, `HTTPCode_Target_5XX_Count`), call `evaluate`, and act on its answer (`advance`, `hold`, `rollback`).
3. Before the last step, run `diff` and require `ready_for_cutover`.
4. Keep legacy running at weight 0 for a soak period before decommissioning.

## Exercises

1. Add latency (p95) as a second gate in `evaluate`.
2. Make `diff` compare more than `amount` (compare a hash of the whole record).
3. Add automatic weight application: a script that runs `terraform apply` with the controller's weight.
4. Add a `pause_after` option that waits for human approval at 50 %.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Plan fails on `vpc-00000000` | Placeholder variables | Provide real VPC and subnet IDs |
| New targets unhealthy | `/health` not served on 8080 | Fix the app or the health check path |
| `too many connections` errors | Pools exceed DB limit | Use `max_tasks` / `pool_per_task`, add RDS Proxy |
| Stuck on `hold` | Low traffic | Lower `min_requests` or lengthen the window |

## Clean up

`terraform destroy`.
