"""Incremental scan of local agent log files into a SQLite usage cache."""

from __future__ import annotations

import contextlib
import glob
import json
import math
import os
import pathlib
import sqlite3
import stat
import time
from collections import namedtuple

STATE_DAYS = 366
MAX_INT = 2 ** 63 - 1
MAX_LINE_BYTES = 16 * 1024 * 1024
BUDGET_BYTES = 256 * 1024 * 1024
BUSY_TIMEOUT_MS = 5000

SCHEMA = """
CREATE TABLE IF NOT EXISTS files(
    path TEXT PRIMARY KEY, inode INTEGER NOT NULL, size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL, offset INTEGER NOT NULL, state TEXT NOT NULL,
    attempted REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS events(
    key TEXT PRIMARY KEY, ts REAL NOT NULL, provider TEXT NOT NULL,
    session TEXT NOT NULL, model TEXT NOT NULL,
    input INTEGER NOT NULL, cache_read INTEGER NOT NULL, cache_write INTEGER NOT NULL,
    output INTEGER NOT NULL, reasoning INTEGER NOT NULL
);
"""

Source = namedtuple("Source", "id patterns parse merge", defaults=(None,))
Query = namedtuple("Query", "id patterns run")
Scan = namedtuple("Scan", "read pending")


class Exhausted(Exception):
    """Raised by a Query's run(path, cutoff) once its per-run allowance is spent; the database is retried next run."""


def cache_directory(home: str, env: dict) -> str:
    xdg = str(env.get("XDG_CACHE_HOME") or "").strip()
    return os.path.join(os.path.expanduser(xdg) if xdg else os.path.join(home, ".cache"), "omarchy-ai-usage")


def database_path(home: str, env: dict) -> str:
    return os.path.join(cache_directory(home, env), "usage.db")


def open_database(path: str) -> sqlite3.Connection:
    """Open the usage cache, creating its private directory and schema."""
    directory = os.path.dirname(path)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    if os.path.islink(directory):
        raise OSError("cache directory is a symlink: " + directory)
    os.chmod(directory, 0o700)
    try:
        connection = _open(path)
        if connection.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok":
            return connection
        connection.close()
    except sqlite3.OperationalError:
        raise
    except sqlite3.DatabaseError:
        pass
    try:
        os.unlink(path)
    except OSError:
        pass
    return _open(path)


def _open(path):
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA busy_timeout = %d" % BUSY_TIMEOUT_MS)
    connection.executescript(SCHEMA)
    return connection


def discover(source, cutoff: float) -> list:
    """Regular files matching the source patterns with an mtime inside the window, once per inode."""
    found, seen = {}, set()
    for pattern in source.patterns:
        # Shallowest first, so a file reached again through a symlinked directory keeps its plain path.
        for path in sorted(glob.glob(pattern, recursive=True), key=lambda path: (path.count(os.sep), path)):
            try:
                metadata = os.stat(path)
            except OSError:
                continue
            identity = (metadata.st_dev, metadata.st_ino)
            if stat.S_ISREG(metadata.st_mode) and metadata.st_mtime >= cutoff and identity not in seen:
                seen.add(identity)
                found[path] = metadata
    return sorted(found.items())


def count(value):
    """A token count as a non-negative int, 0 when missing, or None when invalid."""
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and (not math.isfinite(value) or not value.is_integer()):
        return None
    number = int(value)
    return number if 0 <= number <= MAX_INT else None


def open_read_only(path):
    """Another program's SQLite database, opened read-only and closed on exit."""
    uri = pathlib.Path(os.path.abspath(path)).as_uri() + "?mode=ro"
    return contextlib.closing(sqlite3.connect(uri, uri=True))


def scan(connection: sqlite3.Connection, sources, now=None, budget: int = BUDGET_BYTES) -> Scan:
    """Scan each source once; report the new bytes read and whether budgeted work remains."""
    moment = time.time() if now is None else now
    cutoff = moment - STATE_DAYS * 86400
    attempted = dict(connection.execute("SELECT path, attempted FROM files"))
    known = {row[0]: row[1:] for row in connection.execute("SELECT path, inode, size, mtime_ns FROM files")}
    files, queries = [], []
    for source in sources:
        if isinstance(source, Query):
            queries.append(source)
        else:
            files.extend((path, metadata, source) for path, metadata in discover(source, cutoff)
                         if not _unchanged(connection, known.get(path), path, metadata))
    read_bytes = 0
    pending = False
    ordered = sorted(files, key=lambda entry: (attempted.get(entry[0], 0), entry[0]))
    for index, (path, metadata, source) in enumerate(ordered):
        if read_bytes >= budget:
            pending = pending or any(_has_work(connection, item[0], item[1]) for item in ordered[index:])
            break
        consumed, finished = _scan_file(connection, path, metadata, source, budget - read_bytes, moment)
        read_bytes += consumed
        pending = pending or not finished
    for source in queries:
        pending = _scan_queries(connection, source, cutoff, moment) or pending
    connection.execute("DELETE FROM events WHERE ts < ?", (cutoff,))
    connection.commit()
    _forget_missing(connection)
    return Scan(read_bytes, pending)


def _unchanged(connection, stored, path, metadata) -> bool:
    """Fully read and untouched since; skipping it avoids a commit (an fsync) per file per scan."""
    current = (metadata.st_ino, metadata.st_size, metadata.st_mtime_ns)
    return stored == current and not _has_work(connection, path, metadata)


def _has_work(connection, path, metadata) -> bool:
    offset, skip, _ = _resume(connection, path, metadata)
    return offset + skip < metadata.st_size


def _scan_queries(connection, source, cutoff, moment) -> bool:
    """Re-read only databases whose file or -wal changed since their last read, newest first; True if some wait."""
    for path, metadata in sorted(discover(source, cutoff), key=lambda entry: (-entry[1].st_mtime_ns, entry[0])):
        stamp = _database_stamp(path, metadata)
        if connection.execute("SELECT inode, size, mtime_ns, state FROM files WHERE path = ?", (path,)).fetchone() == stamp:
            continue
        outcome = []
        for event in _read(source, path, cutoff, outcome):
            _write_event(connection, source.id, event, None)  # a cache error propagates; the database stays unread
        if outcome == [Exhausted]:
            connection.commit()
            return True
        if outcome:
            connection.rollback()  # still recorded below, so a broken database cannot keep the scan pending
        connection.execute(
            "INSERT OR REPLACE INTO files(path, inode, size, mtime_ns, offset, state, attempted) VALUES(?,?,?,?,?,?,?)",
            (path, *stamp[:3], metadata.st_size, stamp[3], moment))
        connection.commit()
    return False


def _read(source, path, cutoff, outcome):
    """The source's events; a failure reading the source ends them and lands in outcome."""
    try:
        yield from source.run(path, cutoff)
    except Exhausted:
        outcome.append(Exhausted)
    except Exception as error:
        outcome.append(error)


def _database_stamp(path, metadata):
    try:
        wal = os.stat(path + "-wal")
        journal = [wal.st_size, wal.st_mtime_ns] if wal.st_size else []  # our own read-only open leaves an empty one
    except OSError:
        journal = []
    return metadata.st_ino, metadata.st_size, metadata.st_mtime_ns, json.dumps(journal)


def _scan_file(connection, path, metadata, source, budget, moment):
    offset, skip, state = _resume(connection, path, metadata)
    remaining = [budget]
    progress = {"offset": offset, "skip": skip}
    try:
        with open(path, "rb") as handle:
            handle.seek(offset + skip)
            for line in _lines(handle, MAX_LINE_BYTES, remaining, progress):
                if line is None:
                    continue
                start = progress["offset"] - len(line)  # _lines left progress at the end of this line
                try:
                    events = list(source.parse(line, state, start) or ())
                except Exception:
                    continue  # one unparseable line must not pin the whole file
                for event in events:
                    _write_event(connection, source.id, event, source.merge)
            finished = remaining[0] > 0 or not handle.peek(1)
    except Exception:
        connection.rollback()
        if budget - remaining[0]:
            _mark_attempted(connection, path, metadata, moment)  # a doomed file must not starve the rest
        return budget - remaining[0], remaining[0] > 0
    if progress["skip"]:
        state["_skip"] = progress["skip"]  # bytes discarded from an oversized line, resumed by _resume
    connection.execute(
        "INSERT OR REPLACE INTO files(path, inode, size, mtime_ns, offset, state, attempted) VALUES(?,?,?,?,?,?,?)",
        (path, metadata.st_ino, metadata.st_size, metadata.st_mtime_ns, progress["offset"], json.dumps(state), moment))
    connection.commit()
    return budget - remaining[0], finished


def _mark_attempted(connection, path, metadata, moment) -> None:
    if connection.execute("UPDATE files SET attempted = ? WHERE path = ?", (moment, path)).rowcount:
        connection.commit()
        return
    connection.execute(
        "INSERT INTO files(path, inode, size, mtime_ns, offset, state, attempted) VALUES(?,?,?,?,0,'{}',?)",
        (path, metadata.st_ino, metadata.st_size, metadata.st_mtime_ns, moment))
    connection.commit()


def _resume(connection, path, metadata):
    row = connection.execute("SELECT inode, offset, state FROM files WHERE path = ?", (path,)).fetchone()
    if not row or row[0] != metadata.st_ino:
        return 0, 0, {}
    try:
        state = json.loads(row[2])
    except ValueError:
        state = None
    if not isinstance(state, dict):
        return 0, 0, {}
    skip = state.pop("_skip", 0)
    if not isinstance(skip, int) or skip < 0 or metadata.st_size < row[1] + skip:
        return 0, 0, {}
    return row[1], skip, state


def _lines(handle, limit, budget, progress):
    skipping = progress["skip"] > 0
    while budget[0] > 0:
        room = min(limit + 1, budget[0])
        line = handle.readline(room)
        if not line:
            return
        budget[0] -= len(line)
        if line.endswith(b"\n"):
            if skipping:
                skipping = False
                progress["skip"] = 0
            elif len(line) <= limit:
                progress["offset"] = handle.tell()
                yield line
                continue
            progress["offset"] = handle.tell()
            yield None
            continue
        if skipping:
            progress["skip"] += len(line)
            continue
        if len(line) < room:
            return  # trailing partial line; it waits for the next run
        if room <= limit:
            return  # budget cut the line; it is re-read next run
        skipping = True
        progress["skip"] = len(line)


def _forget_missing(connection) -> None:
    paths = [row[0] for row in connection.execute("SELECT path FROM files")]
    for path in paths:
        if not os.path.exists(path):
            connection.execute("DELETE FROM files WHERE path = ?", (path,))
    connection.commit()


def _write_event(connection, provider, event, merge) -> None:
    values = (event["key"], event["ts"], provider, event.get("session") or "", event.get("model") or "",
              int(event.get("input") or 0), int(event.get("cache_read") or 0), int(event.get("cache_write") or 0),
              int(event.get("output") or 0), int(event.get("reasoning") or 0))
    verb = "INSERT OR REPLACE INTO events" if merge is None else "INSERT INTO events"
    suffix = "" if merge is None else " " + merge
    connection.execute(verb + "(key, ts, provider, session, model, input, cache_read, cache_write, output, reasoning)"
                       " VALUES(?,?,?,?,?,?,?,?,?,?)" + suffix, values)
