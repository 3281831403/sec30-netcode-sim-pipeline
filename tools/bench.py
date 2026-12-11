"""Print the current value of every counted target next to its threshold.

    python tools/bench.py

The batch is generated here, so the numbers move only when the implementation
moves.  Every line is one target: current value, comparison, threshold,
verdict.  The last line repeats the readings in machine readable form.
"""

from __future__ import annotations

import gc
import json
import random
import re
import sys
import tracemalloc
from pathlib import Path

NAME = "sec30-netcode-sim-pipeline"
BASE_N = 380
BAD = 24
QUERIES = 30
CAPACITY = 8
LARGE_N = 3800
LARGE_BAD = 240
LARGE_QUERIES = 300
ACC_MIN = 0.95
INTAKE_MAX = 1267
QUERY_MAX = 483
TIGHT_MAX = 483
WARM_RATIO = 0.05
BYTES_MAX = 2465
LARGE_UNITS_MAX = 509
MEM_MAX = 1840730
ACCEPTED = 356
LARGE_ACCEPTED = 3560
CAPACITIES = (0, 2, 4, 6)

TICK_MAX = 1000000
POS_MAX = 10000
TOLERANCE = 2
RATE_MAX = 1000
TAKE_MAX = 20
FLOORS = (0, 120, 300, 600)
FIELDS = ("place", "pid", "frames", "errors", "rate", "worst")

BAD_LINES = [
    "no-semicolons-here",
    "F-000001;P-0042;17;312",
    "F-000001;P-0042;17;312;308;x",
    "F-1;P-0042;17;312;308",
    "F-0000011;P-0042;17;312;308",
    "X-000001;P-0042;17;312;308",
    "F-000001;P-42;17;312;308",
    "F-000001;P-042;17;312;308",
    "F-000001;Q-0042;17;312;308",
    "F-000001;P-0042;x;312;308",
    "F-000001;P-0042;-1;312;308",
    "F-000001;P-0042;;312;308",
    "F-000001;P-0042;1000001;312;308",
    "F-000001;P-0042;17;x;308",
    "F-000001;P-0042;17;;308",
    "F-000001;P-0042;17;-1;308",
    "F-000001;P-0042;17;312;",
    "F-000001;P-0042;17;312;10001",
    "F-000001;P-0042;17;10001;308",
    ";P-0042;17;312;308",
    "F-000001;;17;312;308",
    "F-000001;P-0042;17;312;308;",
    "F-000001;P-0042;17;31x;308",
    "F-000001;P-0042;17;312;30x",
]

MALFORMED = BAD_LINES * 2
CODES = ("bad_fields", "bad_frame", "bad_pid", "bad_tick", "bad_pos")

EXPECTED_FIELDS = {
    "accepted", "rejected", "reject_reasons", "players", "frames", "asks",
    "shown", "cache_hits", "cache_misses", "top_pids", "version",
}

_FRAME = re.compile(r"^F-[0-9]{6}$")
_PID = re.compile(r"^P-[0-9]{4}$")


def rate_of(errors, frames):
    return (errors * 1000 // frames) if frames else 0


def ref_parse(lines):
    records = []
    seen = set()
    for line in lines:
        parts = line.strip().split(";")
        if len(parts) != 5:
            continue
        frame, pid, tick, predicted, actual = parts
        pid = pid.upper()
        if not _FRAME.match(frame):
            continue
        if frame in seen:
            continue
        if not _PID.match(pid):
            continue
        if not tick.isdigit() or not predicted.isdigit() or not actual.isdigit():
            continue
        tick, predicted, actual = int(tick), int(predicted), int(actual)
        if not 0 <= tick <= TICK_MAX:
            continue
        if not (0 <= predicted <= POS_MAX and 0 <= actual <= POS_MAX):
            continue
        seen.add(frame)
        records.append({"id": len(records), "frame": frame, "pid": pid,
                        "tick": tick, "predicted": predicted,
                        "actual": actual})
    return records


def ref_rows(records):
    pool = {}
    for row in records:
        held = pool.setdefault(row["pid"], {"frames": 0, "errors": 0, "worst": 0})
        miss = abs(row["predicted"] - row["actual"])
        held["frames"] += 1
        if miss > TOLERANCE:
            held["errors"] += 1
        if miss > held["worst"]:
            held["worst"] = miss
    rows = [{"pid": pid, "frames": values["frames"], "errors": values["errors"],
             "rate": rate_of(values["errors"], values["frames"]),
             "worst": values["worst"]} for pid, values in pool.items()]
    rows.sort(key=lambda row: (-row["rate"], row["pid"]))
    for place, row in enumerate(rows, 1):
        row["place"] = place
    return rows


def ref_hits(rows, spec):
    hits = [{name: row[name] for name in FIELDS}
            for row in rows if row["rate"] >= spec["min_rate"]]
    return hits[: spec["take"]]


def make_lines(seed, n):
    rng = random.Random(seed)
    out = []
    for i in range(n):
        predicted = rng.randrange(0, 400)
        if rng.random() < 0.22:
            actual = predicted + rng.choice((-9, -4, -3, 3, 4, 9))
        else:
            actual = predicted + rng.choice((-1, 0, 0, 0, 1, 2))
        actual = max(0, min(9999, actual))
        pid = "P-%04d" % rng.randrange(0, 120)
        if rng.random() < 0.12:
            pid = pid.lower()
        out.append(";".join(("F-%06d" % i, pid,
                             str(rng.randrange(0, 5000)), str(predicted),
                             str(actual))))
    return out


def bad_lines():
    return list(BAD_LINES)


def batch_with_rejects(seed, total, broken):
    good = make_lines(seed, total - broken)
    half = len(good) // 2
    noisy = bad_lines() * (broken // len(BAD_LINES))
    return good[:half] + noisy + good[half:]


def spec_at(min_rate, take):
    return {"min_rate": min_rate, "take": take}


def specs(seed, n, take=5):
    rng = random.Random(seed)
    return [spec_at(rng.choice(FLOORS), take) for _ in range(n)]


def f1(got, want):
    got_ids = {hit["pid"] for hit in got}
    want_ids = {hit["pid"] for hit in want}
    if not want_ids:
        return 1.0 if not got_ids else 0.0
    if not got_ids:
        return 0.0
    common = len(got_ids & want_ids)
    if not common:
        return 0.0
    precision = common / len(got_ids)
    recall = common / len(want_ids)
    return 2 * precision * recall / (precision + recall)


def ids(hits):
    return [hit["pid"] for hit in hits]


BAD_SPECS = [
    "not a question",
    None,
    17,
    {},
    {"min_rate": 300},
    {"min_rate": 300, "take": 5, "extra": 1},
    {"min_rate": -1, "take": 5},
    {"min_rate": 1001, "take": 5},
    {"min_rate": True, "take": 5},
    {"min_rate": "300", "take": 5},
    {"min_rate": 300, "take": True},
    {"min_rate": 300, "take": 0},
    {"min_rate": 300, "take": 21},
    {"min_rate": 300, "take": -2},
    {"min_rate": 300.0, "take": 5},
]


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from netcode import Ledger, index, pipeline  # noqa: E402


def block_intake():
    lines = batch_with_rejects(21, BASE_N, BAD)
    ledger = Ledger()
    state = pipeline.build(lines, capacity=CAPACITY, budget=ledger)
    report = pipeline.summarize(state)
    return [
        ("intake units", ledger.units, "<=", INTAKE_MAX),
        ("accepted lines", report.get("accepted", -1), "==", ACCEPTED),
        ("payload bytes", len(index.serialize(state["index"])), "<=", BYTES_MAX),
    ]


def block_queries():
    lines = batch_with_rejects(21, BASE_N, BAD)
    rows = ref_rows(ref_parse(lines))
    asked = pipeline.build(lines, capacity=CAPACITY)
    scores = []
    for spec in specs(31, QUERIES):
        scores.append(f1(pipeline.search(asked, spec)["hits"], ref_hits(rows, spec)))
    return [
        ("mean overlap", round(sum(scores) / len(scores), 4), ">=", ACC_MIN),
        ("question units", asked["budget"].units, "<=", QUERY_MAX),
    ]


def block_tight():
    lines = batch_with_rejects(32, BASE_N, BAD)
    tight = pipeline.build(lines, capacity=CAPACITY)
    for spec in specs(33, QUERIES, take=1):
        pipeline.search(tight, spec)
    return [("take1 units", tight["budget"].units, "<=", TIGHT_MAX)]


def block_warm():
    lines = batch_with_rejects(45, BASE_N, BAD)
    rows = ref_rows(ref_parse(lines))
    warm = pipeline.build(lines, capacity=CAPACITY)
    samples = [spec_at(FLOORS[i % 4], 5) for i in range(8)]
    before = warm["budget"].units
    first = [pipeline.search(warm, spec)["hits"] for spec in samples]
    first_cost = warm["budget"].units - before
    before = warm["budget"].units
    second = [pipeline.search(warm, spec)["hits"] for spec in samples]
    second_cost = warm["budget"].units - before
    wrong = sum(1 for spec, hits in zip(samples, second)
                if ids(hits) != ids(ref_hits(rows, spec)))
    return [
        ("warm ratio", round(0.0 if not first_cost else second_cost / first_cost, 3),
         "<=", WARM_RATIO),
        ("warm mismatch", wrong + (0 if first == second else 1), "==", 0),
    ]


def block_large():
    lines = batch_with_rejects(71, LARGE_N, LARGE_BAD)
    rows = ref_rows(ref_parse(lines))
    large = pipeline.build(lines, capacity=CAPACITY)
    scores = []
    for spec in specs(201, LARGE_QUERIES):
        scores.append(f1(pipeline.search(large, spec)["hits"], ref_hits(rows, spec)))
    return [
        ("tenfold overlap", round(sum(scores) / len(scores), 4), ">=", ACC_MIN),
        ("tenfold units", large["budget"].units, "<=", LARGE_UNITS_MAX),
        ("tenfold lines", len(large["index"]["all_records"]), "==", LARGE_ACCEPTED),
    ]


def block_memory():
    lines = batch_with_rejects(72, LARGE_N, LARGE_BAD)
    gc.collect()
    tracemalloc.start()
    state = pipeline.build(lines, capacity=CAPACITY)
    for spec in specs(202, 100):
        pipeline.search(state, spec)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    return [("tenfold peak", peak, "<=", MEM_MAX)]


def block_faulty():
    state = pipeline.build(bad_lines())
    report = pipeline.summarize(state)
    return [("faulty refused", report.get("rejected", -1), "==", BAD)]


def block_invalid():
    probe = pipeline.build(make_lines(22, 80), capacity=CAPACITY)
    leaked = 0
    for spec in BAD_SPECS[:12]:
        try:
            if pipeline.search(probe, spec).get("ok"):
                leaked += 1
        except Exception:
            leaked += 1
    return [("invalid accepted", leaked, "==", 0)]


def block_determinism():
    one = pipeline.build(make_lines(23, BASE_N), capacity=CAPACITY)
    two = pipeline.build(make_lines(23, BASE_N), capacity=CAPACITY)
    return [
        ("same payload",
         1 if index.serialize(one["index"]) == index.serialize(two["index"]) else 0,
         "==", 1),
        ("same summary", 1 if pipeline.text(one) == pipeline.text(two) else 0, "==", 1),
        ("summary keys", len(pipeline.summarize(one)), "==", 11),
    ]


BLOCKS = (block_intake, block_queries, block_tight, block_warm, block_faulty,
          block_invalid, block_determinism, block_large, block_memory)


def rows():
    out = []
    for block in BLOCKS:
        try:
            out.extend(block())
        except Exception:
            out.append((block.__name__ + " failed", -1, "==", 0))
    return out


def main():
    print("%-22s %14s   %-12s %s" % ("target", "value", "threshold", "verdict"))
    failures = 0
    measured = rows()
    metrics = {}
    for name, value, op, limit in measured:
        if op == "<=":
            ok = value <= limit
        elif op == ">=":
            ok = value >= limit
        else:
            ok = value == limit
        failures += 0 if ok else 1
        metrics[name] = value
        print("%-22s %14s   %-12s %s" % (name, value, op + " " + str(limit),
                                         "PASS" if ok else "FAIL"))
    print("\n%d/%d targets met" % (len(measured) - failures, len(measured)))
    print("METRICS " + json.dumps(metrics, sort_keys=True))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
