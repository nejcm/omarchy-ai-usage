"""Antigravity CLI per-call usage from its conversation SQLite databases; opened read-only."""

from __future__ import annotations

import os
import pathlib

import local_usage.scan

ID = "antigravity"
MAX_FILES = 1000
MAX_ROWS = 10000
MAX_BLOB_BYTES = 4 * 1024 * 1024
BUDGET_BYTES = local_usage.scan.BUDGET_BYTES


def query(home: str, env: dict) -> local_usage.scan.Query:
    """The Antigravity conversations source; a missing directory yields no events."""
    allowance = [MAX_FILES, BUDGET_BYTES]  # conversations and gen_metadata bytes left to start new ones this run
    patterns = (os.path.join(conversations_directory(home), "*.db"), os.path.join(acp_conversations_pattern(home), "*.db"))
    return local_usage.scan.Query(ID, patterns, lambda path, cutoff: _events(path, allowance))


def conversations_directory(home: str) -> str:
    return os.path.join(home, ".gemini", "antigravity-cli", "conversations")


def acp_conversations_pattern(home: str) -> str:
    """T3 Code runs agy over ACP with a per-install data dir instead of ~/.gemini."""
    return os.path.join(home, ".t3", "userdata", "providers", "antigravity", "*", "antigravity-acp", "conversations")


def _events(path, allowance):
    """One conversation, streamed so memory stays bounded by one row."""
    if allowance[0] <= 0 or allowance[1] <= 0:
        raise local_usage.scan.Exhausted
    allowance[0] -= 1
    with local_usage.scan.open_read_only(path) as connection:
        yield from _conversation(connection, pathlib.Path(path).stem, allowance)


def _conversation(connection, session, allowance):
    row = connection.execute("SELECT data FROM trajectory_metadata_blob WHERE length(data) <= ?", (MAX_BLOB_BYTES,)).fetchone()
    started = _created(_first(row), 2)
    rows = connection.execute("SELECT idx, data, length(data) FROM gen_metadata WHERE length(data) <= ? LIMIT ?",
                              (MAX_BLOB_BYTES, MAX_ROWS))
    spent = 0
    for index, data, size in rows:
        spent += size
        allowance[1] -= size
        if spent > BUDGET_BYTES:
            return  # larger than a whole run's budget: keep what fit rather than retry it forever
        try:
            event = _generation(connection, data, started)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError, UnicodeDecodeError):
            continue
        if event:
            event.update(key="antigravity:%s:%d" % (session, index), session=session)
            yield event


def _step_metadata(connection, index):
    row = connection.execute("SELECT metadata FROM steps WHERE idx = ? AND length(metadata) <= ?", (index, MAX_BLOB_BYTES)).fetchone()
    return _first(row)


def _generation(connection, data, started):
    generation = _fields(_fields(data)[1][0])
    usage = _fields(generation[4][0])
    labels = dict(_entry(entry) for entry in generation.get(20, ()))
    step = labels.get("last_step_index")
    moment = _created(_step_metadata(connection, int(step)), 1) if step and step.isdigit() else None
    moment = moment or started
    if moment is None:
        return None
    output, reasoning = _count(usage, 3), _count(usage, 9)
    return {
        "ts": moment,
        "model": _first(generation.get(19), b"").decode(),
        "input": _count(usage, 2),
        "cache_read": _count(usage, 5),
        "cache_write": _count(usage, 4),
        "output": max(output - reasoning, 0),
        "reasoning": min(reasoning, output),
    }


def _count(usage, field):
    value = _first(usage.get(field), 0)
    if not isinstance(value, int) or value > local_usage.scan.MAX_INT:
        raise ValueError("count")
    return value


def _entry(data):
    fields = _fields(data)
    return fields[1][0].decode(), fields[2][0].decode()


def _created(metadata, field):
    """Seconds of the google.protobuf.Timestamp in `field`, or None."""
    if not isinstance(metadata, bytes):
        return None
    try:
        seconds = _first(_fields(_fields(metadata)[field][0]).get(1))
    except (ValueError, KeyError, IndexError, TypeError):
        return None
    return float(seconds) if isinstance(seconds, int) and seconds > 0 else None


def _first(values, default=None):
    return values[0] if values else default


def _fields(data):
    """Top-level protobuf fields as {number: [int | bytes]}; fixed-width values are skipped."""
    fields, index = {}, 0
    while index < len(data):
        key, index = _varint(data, index)
        number, wire = key >> 3, key & 7
        if wire == 0:
            value, index = _varint(data, index)
        elif wire == 2:
            length, index = _varint(data, index)
            value, index = bytes(data[index:index + length]), index + length
            if index > len(data):
                raise ValueError("truncated")
        elif wire in (1, 5):
            index += 8 if wire == 1 else 4
            continue
        else:
            raise ValueError("wire type %d" % wire)
        fields.setdefault(number, []).append(value)
    return fields


def _varint(data, index):
    result = shift = 0
    while True:
        byte = data[index]
        index += 1
        result |= (byte & 0x7F) << shift
        if byte < 0x80:
            return result, index
        shift += 7
        if shift > 63:
            raise ValueError("varint")
