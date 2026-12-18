from migrate.pool import max_tasks, pool_per_task
from migrate.reconcile import apply_late_write, diff, ready_for_cutover
from migrate.shift import ShiftController


def test_shift_advances_then_rolls_back_on_errors():
    c = ShiftController()
    assert c.evaluate(1000, 1) == "advance" and c.weight == 5
    assert c.evaluate(1000, 1) == "advance" and c.weight == 25
    assert c.evaluate(1000, 50) == "rollback" and c.weight == 5
    assert c.evaluate(50, 0) == "hold"                      # too little traffic to decide


def test_shift_reaches_done():
    c = ShiftController()
    for _ in range(4):
        c.evaluate(1000, 0)
    assert c.weight == 100 and c.evaluate(1000, 0) == "done"


def test_reconcile_classification_and_cutover_gate():
    legacy = {"1": {"version": 2, "amount": 10}, "2": {"version": 1, "amount": 5}, "3": {"version": 1, "amount": 7}}
    target = {"1": {"version": 1, "amount": 10}, "3": {"version": 1, "amount": 8}, "9": {"version": 1, "amount": 1}}
    d = diff(legacy, target)
    assert d == {"missing_in_target": ["2"], "stale_in_target": ["1"], "conflict": ["3"], "extra_in_target": ["9"]}
    assert not ready_for_cutover(d)
    assert ready_for_cutover(diff(legacy, legacy))


def test_late_write_is_idempotent():
    t = {"1": {"id": "1", "version": 3, "amount": 1}}
    assert not apply_late_write(t, {"id": "1", "version": 2, "amount": 9})
    assert apply_late_write(t, {"id": "1", "version": 4, "amount": 9})
    assert not apply_late_write(t, {"id": "1", "version": 4, "amount": 9})


def test_pool_maths_never_exceeds_limit():
    n = max_tasks(500, 10)
    assert n * 10 <= 500 - 10
    assert pool_per_task(500, 40) * 40 <= 500
