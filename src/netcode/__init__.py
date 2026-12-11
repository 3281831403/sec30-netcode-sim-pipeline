"""Prediction error board for one netcode capture.

Contract:

    Record = {"id": int, "frame": str, "pid": str, "tick": int,
              "predicted": int, "actual": int}
    Player = {"place": int, "pid": str, "frames": int, "errors": int,
              "rate": int, "worst": int}
    Spec   = {"min_rate": int, "take": int}

A frame is mispredicted when the predicted and actual positions differ by more
than :data:`TOLERANCE`.  ``rate`` is mispredictions per thousand frames.  Place
numbers every player from the worst rate down, then by pid.
"""

from __future__ import annotations

__all__ = ["Ledger", "TICK_MAX", "POS_MAX", "TOLERANCE", "RATE_MAX",
           "TAKE_MAX", "__version__"]

__version__ = "9"

TICK_MAX = 1000000
POS_MAX = 10000
TOLERANCE = 2
RATE_MAX = 1000
TAKE_MAX = 20


class Ledger:
    """Accumulates abstract work units for the stages that touch rows."""

    __slots__ = ("units",)

    def __init__(self):
        self.units = 0

    def spend(self, amount=1):
        amount = int(amount)
        if amount > 0:
            self.units += amount

    def reset(self):
        self.units = 0
