"""Intake for one capture.

One line is one acknowledged frame::

    frame;pid;tick;predicted;actual

A frame id may appear once only: a replayed capture must not inflate a player's
error count.  A line is taken whole or refused under the code of the first rule
it broke, checked in this exact order:

    1. five semicolon-separated fields      -> ``bad_fields``
    2. frame id shaped ``F-`` plus 6 digits -> ``bad_frame``
    3. pid shaped ``P-`` plus 4 digits      -> ``bad_pid``
    4. tick a plain digit within range      -> ``bad_tick``
    5. both positions plain digits in range -> ``bad_pos``
    6. frame id not already acknowledged    -> duplicate, dropped without a code

A malformed line is always caught by its own rule before the frame-id check,
so a broken replay cannot hide behind a duplicate; a fully valid replay is the
only thing dropped, and the earliest report for the frame wins.

Only the whole line is stripped; individual fields are taken verbatim, so a
wrapped or signed number never parses.  Refused malformed lines are handed
back verbatim with their code, while a repeated frame id leaves no trace.
"""

from __future__ import annotations

import re

from . import POS_MAX, TICK_MAX, Ledger

_FRAME = re.compile(r"^F-[0-9]{6}$")
_PID = re.compile(r"^P-[0-9]{4}$")


def _plain_int(token):
    """Integer for a digit-only token, matching the reference reader.

    Accepts the same digit runs ``str.isdigit`` admits (including Unicode
    decimal digits such as Arabic-Indic, which ``int`` converts), but returns
    ``None`` for superscripts and the like where ``isdigit`` is true yet
    ``int`` cannot parse, so such a token is refused instead of raising.
    """
    if not token or not token.isdigit():
        return None
    try:
        return int(token)
    except ValueError:
        return None


def read(lines, ledger=None):
    """Turn raw lines into accepted frames.

    Returns ``(records, reasons, refusals, duplicates)`` where ``reasons`` maps
    the five refusal codes to counts, ``refusals`` holds the verbatim malformed
    lines alongside their code and ``duplicates`` counts repeated frame ids.
    """
    ledger = ledger if ledger is not None else Ledger()
    records = []
    reasons = {}
    refusals = []
    duplicates = 0
    seen = set()

    def refuse(code, line):
        reasons[code] = reasons.get(code, 0) + 1
        refusals.append({"line": line, "code": code})

    for line in lines:
        ledger.spend(1)
        raw = line
        if not isinstance(line, str):
            # A non-text entry cannot be a frame; refuse it without touching
            # any string operation that would raise.
            refuse("bad_fields", raw)
            continue
        parts = line.strip().split(";")
        if len(parts) != 5:
            refuse("bad_fields", raw)
            continue
        frame, pid, tick, predicted, actual = parts
        if not _FRAME.match(frame):
            refuse("bad_frame", raw)
            continue
        pid = pid.upper()
        if not _PID.match(pid):
            refuse("bad_pid", raw)
            continue
        tick_v = _plain_int(tick)
        if tick_v is None or not 0 <= tick_v <= TICK_MAX:
            refuse("bad_tick", raw)
            continue
        predicted_v = _plain_int(predicted)
        actual_v = _plain_int(actual)
        if predicted_v is None or actual_v is None:
            refuse("bad_pos", raw)
            continue
        if not (0 <= predicted_v <= POS_MAX and 0 <= actual_v <= POS_MAX):
            refuse("bad_pos", raw)
            continue
        if frame in seen:
            # Earliest report wins: only a fully valid replay reaches here, and
            # it is dropped without a refusal code or any malformed-line trace.
            duplicates += 1
            continue
        seen.add(frame)
        records.append({
            "id": len(records),
            "frame": frame,
            "pid": pid,
            "tick": tick_v,
            "predicted": predicted_v,
            "actual": actual_v,
        })
    return records, reasons, refusals, duplicates
