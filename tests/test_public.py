"""Prediction error board for one netcode capture.

Targets:
  accuracy      overlap against an independent reading, places exact
  latency       answer units, warm re-asks nearly free, tenfold scale
  payload       serialized bytes, round trip, stability
  intake        units for the base batch, no work for refused lines
  consistency   store, board and the reading agree at every capacity
  robustness    broken lines and malformed questions refused, no trace
  determinism   two runs over one batch render identical bytes and text
  observability the summary carries every documented column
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


from netcode import pipeline  # noqa: E402


def test_batch_reports_clean_and_broken_lines():
    lines = make_lines(11, 46) + bad_lines()
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["accepted"] == 46
    assert report["rejected"] == BAD
    assert sum(report["reject_reasons"].values()) == BAD
    rows = ref_rows(ref_parse(make_lines(11, 46)))
    assert report["players"] == len(rows)


def test_hit_shape_and_rates():
    lines = make_lines(12, 120)
    rows = ref_rows(ref_parse(lines))
    state = pipeline.build(lines)
    spec = spec_at(120, 5)
    answer = pipeline.search(state, spec)
    assert answer["ok"] is True
    hits = answer["hits"]
    want = ref_hits(rows, spec)
    assert isinstance(hits, list) and hits
    assert len(hits) <= 5
    for hit in hits:
        assert set(hit) == set(FIELDS)
        assert isinstance(hit["place"], int) and not isinstance(hit["place"], bool)
        assert hit["rate"] >= 120
    assert [hit["place"] for hit in hits] == [hit["place"] for hit in want]
    assert ids(hits) == ids(want)


def test_rate_floor_narrows_the_board():
    lines = make_lines(13, 160)
    rows = ref_rows(ref_parse(lines))
    state = pipeline.build(lines)
    spec = spec_at(300, 8)
    got = pipeline.search(state, spec)["hits"]
    want = ref_hits(rows, spec)
    assert ids(got) == ids(want)
    assert all(hit["rate"] >= 300 for hit in got)


def test_broken_lines_stay_out_of_the_board():
    good = make_lines(14, 24)
    lines = good[:12] + bad_lines() + good[12:]
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["accepted"] == 24
    assert report["rejected"] == BAD
    rows = ref_rows(ref_parse(good))
    assert report["players"] == len(rows)


def test_summary_column_set():
    lines = make_lines(15, 40)
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert set(report) == EXPECTED_FIELDS
    assert report["version"] == "9"
    assert report["accepted"] == 40
    assert isinstance(report["top_pids"], list)
    assert len(report["top_pids"]) <= 3
    rendered = pipeline.text(state)
    assert json.loads(rendered)["accepted"] == 40
