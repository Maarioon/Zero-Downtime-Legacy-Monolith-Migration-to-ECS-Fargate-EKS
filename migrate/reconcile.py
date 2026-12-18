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
