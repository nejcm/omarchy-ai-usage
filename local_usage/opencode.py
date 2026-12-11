"""OpenCode message usage from its local SQLite database; opened read-only."""

from __future__ import annotations

import glob
import math
import os
import sqlite3

import local_usage.scan
from providers import opencode

ID = "opencode"
SELECT = """
SELECT id, session_id, time_created,
       coalesce(json_extract(valid, '$.model.id'), json_extract(valid, '$.modelID')),
       json_extract(valid, '$.tokens.input'),
       json_extract(valid, '$.tokens.output'),
       json_extract(valid, '$.tokens.reasoning'),
       json_extract(valid, '$.tokens.cache.read'),
       json_extract(valid, '$.tokens.cache.write')
FROM ({sources})
WHERE (current_schema OR json_extract(valid, '$.role') = 'assistant')
  AND json_type(valid, '$.tokens.input') IN ('integer', 'real')
  AND json_type(valid, '$.tokens.output') IN ('integer', 'real')
  AND json_type(valid, '$.tokens.reasoning') IN ('integer', 'real')
  AND json_type(valid, '$.tokens.cache.read') IN ('integer', 'real')
  AND json_type(valid, '$.tokens.cache.write') IN ('integer', 'real')
"""
LEGACY_SOURCE = """SELECT id, session_id, time_created,
       CASE WHEN json_valid(data) THEN data END AS valid, 0 AS current_schema
       FROM message WHERE time_created >= ?"""
CURRENT_SOURCE = """SELECT id, session_id, time_created,
       CASE WHEN json_valid(data) THEN data END AS valid, 1 AS current_schema
       FROM session_message WHERE type = 'assistant' AND time_created >= ?"""


def query(home: str, env: dict) -> local_usage.scan.Query:
    """The OpenCode database source; a missing database yields no events."""
    return local_usage.scan.Query(ID, (glob.escape(database_path(home, env)),), _events)


def database_path(home: str, env: dict) -> str:
    return os.path.join(opencode.data_directory(home, env), "opencode.db")


def _events(path, cutoff):
    with local_usage.scan.open_read_only(path) as connection:
        for source in (LEGACY_SOURCE, CURRENT_SOURCE):
            try:
                for row in connection.execute(SELECT.format(sources=source), (int(cutoff * 1000),)):
                    event = _event(*row)
                    if event:
                        yield event
            except sqlite3.Error:
                continue


def _event(message_id, session, created, model, input_tokens, output, reasoning, cache_read, cache_write):
    counts = [local_usage.scan.count(value) for value in (input_tokens, output, reasoning, cache_read, cache_write)]
    if not isinstance(message_id, str) or not message_id or not isinstance(session, str):
        return None
    if model is not None and not isinstance(model, str):
        return None
    if isinstance(created, bool) or not isinstance(created, (int, float)) or not math.isfinite(created) or None in counts:
        return None
    return {
        "key": "opencode:%s" % message_id,
        "ts": created / 1000,
        "session": session,
        "model": model or "",
        "input": counts[0],
        "output": counts[1],
        "reasoning": counts[2],
        "cache_read": counts[3],
        "cache_write": counts[4],
    }
