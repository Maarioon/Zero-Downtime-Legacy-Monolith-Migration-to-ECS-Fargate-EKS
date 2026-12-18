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
