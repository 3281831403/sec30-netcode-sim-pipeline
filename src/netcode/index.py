"""Player board rebuilt from the accepted frames.

A player's rate is mispredictions per thousand acknowledged frames, rounded
down; ``worst`` is the largest single miss.  Place numbers players from the
worst rate down, then by pid, so equal permille rates never swap between runs.

``serialize`` writes one compact, clock-free document; rebuilding from it
answers every question the same way and rewriting the rebuilt board yields the
identical bytes.
"""

from __future__ import annotations

import json

from . import TOLERANCE, Ledger

_MAGIC = "NC9"
# Compact single-letter column tags keep the payload small and free of any
# clock or trace token.  Order is the board order: pid, frames, errors, rate.
_TAGS = ("p", "f", "e", "r", "w")
_FIELDS = ("pid", "frames", "errors", "rate", "worst")
_TAG_TO_FIELD = dict(zip(_TAGS, _FIELDS))


def _assemble(players, all_records):
    order = list(players)
    postings = []
    # Keys aligned position-for-position with the worst-first board.  Because
    # rates descend along the board, their negation ascends, so bisect_left on
    # (-floor, "") yields the first row whose rate is at or above the floor.
    floor_keys = []
    for place, row in enumerate(order, 1):
        row["place"] = place
        postings.append(row["pid"])
        floor_keys.append((-row["rate"], row["pid"]))
    return {
        "players": order,
        "by_key": {row["pid"]: row for row in order},
        "postings": postings,
        "vocab": list(postings),
        "floor_keys": floor_keys,
        "all_records": all_records,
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
        if miss > TOLERANCE:
            held["errors"] += 1
        if miss > held["worst"]:
            held["worst"] = miss
    players = []
    for pid, values in pool.items():
        ledger.spend(1)
        frames = values["frames"]
        rate = (values["errors"] * 1000 // frames) if frames else 0
        players.append({"pid": pid, "frames": frames,
                        "errors": values["errors"], "rate": rate,
                        "worst": values["worst"]})
    players.sort(key=lambda row: (-row["rate"], row["pid"]))
    return _assemble(players, records)


def _rows_for(index):
    return [[row[name] for name in _FIELDS] for row in index["players"]]


def serialize(index):
    """Write the player board out as deterministic compact bytes."""
    payload = {"m": _MAGIC, "c": list(_TAGS), "r": _rows_for(index)}
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def deserialize(data):
    """Rebuild the player board from :func:`serialize` output.

    Any foreign, truncated or misshapen payload raises :class:`ValueError`.
    """
    try:
        text = data.decode("utf-8") if isinstance(data, (bytes, bytearray)) else str(data)
        payload = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError, AttributeError) as exc:
        raise ValueError("undecodable payload") from exc
    if not isinstance(payload, dict) or payload.get("m") != _MAGIC:
        raise ValueError("unknown payload")
    tags = payload.get("c")
    raw_rows = payload.get("r")
    if not isinstance(tags, list) or not isinstance(raw_rows, list) \
            or tuple(tags) != _TAGS:
        raise ValueError("malformed payload")
    players = []
    for raw in raw_rows:
        if not isinstance(raw, list) or len(raw) != len(_TAGS):
            raise ValueError("malformed row")
        row = {_TAG_TO_FIELD[tag]: value for tag, value in zip(tags, raw)}
        if not isinstance(row.get("pid"), str) \
                or any(not isinstance(row.get(name), int)
                       or isinstance(row.get(name), bool)
                       for name in _FIELDS if name != "pid"):
            raise ValueError("malformed row")
        players.append({name: row[name] for name in _FIELDS})
    board = _assemble(players, [])
    if [(r["rate"], r["pid"]) for r in board["players"]] != \
            sorted(((r["rate"], r["pid"]) for r in players),
                   key=lambda item: (-item[0], item[1])):
        raise ValueError("rows out of board order")
    return board
