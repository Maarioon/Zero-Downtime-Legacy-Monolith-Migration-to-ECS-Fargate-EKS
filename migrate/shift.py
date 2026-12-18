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
