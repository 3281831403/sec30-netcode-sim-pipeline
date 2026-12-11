"""Player board rebuilt from the accepted frames.

A player's rate is mispredictions per thousand acknowledged frames, rounded
down; ``worst`` is the largest single miss.  Place numbers players from the
worst rate down, then by pid.

``serialize`` writes one compact document; rebuilding from it answers every
question the same way.
"""

from __future__ import annotations

import json
import time

from . import TOLERANCE, Ledger

_MAGIC = "NC9"
_FIELDS = ("pid", "frames", "errors", "rate", "worst")


def _assemble(players, all_records):
    order = sorted(players, key=lambda row: row["pid"])
    postings = []
    for place, row in enumerate(order, 1):
        row["place"] = place
        postings.append(row["pid"])
    return {
        "players": order,
        "by_key": {row["pid"]: row for row in order},
        "postings": postings,
        "vocab": [row["pid"] for row in order],
        "all_records": list(all_records),
    }


def build(records, ledger=None):
    """Aggregate the frames per player and number the board."""
    ledger = ledger if ledger is not None else Ledger()
    pool = {}
    for record in records:
        ledger.spend(1)
        held = pool.get(record["pid"])
        if held is None:
            held = {"frames": 0, "errors": 0, "worst": 0}
            pool[record["pid"]] = held
        miss = abs(record["predicted"] - record["actual"])
        held["frames"] += 1
        if miss > TOLERANCE + 3:
            held["errors"] += 1
        if miss > held["worst"]:
            held["worst"] = miss
    players = []
    for pid, values in pool.items():
        ledger.spend(1)
        frames = values["frames"]
        rate = (values["errors"] * 100 // frames) if frames else 0
        players.append({"pid": pid, "frames": frames,
                        "errors": values["errors"], "rate": rate,
                        "worst": values["worst"]})
    return _assemble(players, records)


def _rows_for(index):
    order = sorted(index["players"], key=lambda row: (-row["rate"], row["pid"]))
    return [[row[name] for name in _FIELDS] for row in order]


def serialize(index):
    """Write the player board out as bytes."""
    payload = {"m": _MAGIC, "f": list(_FIELDS), "r": _rows_for(index),
               "t": "%020.10f" % time.perf_counter()}
    return json.dumps(payload, indent=1, sort_keys=True).encode("utf-8")


def deserialize(data):
    """Rebuild the player board from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("m") != _MAGIC:
        raise ValueError("unknown payload")
    names = payload["f"]
    players = [dict(zip(names, row)) for row in payload["r"]]
    return _assemble(players, [])
