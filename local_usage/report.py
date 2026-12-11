"""Aggregate the usage cache into the collector's windowed JSON."""

from __future__ import annotations

from datetime import date, timedelta

WINDOWS = (("today", 0), ("7d", 6), ("30d", 29), ("6m", 182), ("1y", 364))
GROUPS = """
SELECT date(ts, 'unixepoch', 'localtime') AS day, provider, session, model,
       sum(input), sum(cache_read), sum(cache_write), sum(output), sum(reasoning)
FROM events
WHERE day >= ? AND day <= ?{providers}
GROUP BY day, provider, session, model
"""


def windows(connection, now, providers=None) -> dict:
    """The today, 7d, 30d, 6m and 1y windows, aggregated from the cache in one pass."""
    end = date.fromtimestamp(now)
    first = end - timedelta(days=max(span for _, span in WINDOWS))
    clause = "" if providers is None else " AND provider IN (%s)" % ",".join("?" * len(providers))
    rows = connection.execute(GROUPS.format(providers=clause),
                              [str(first), str(end), *(providers or ())]).fetchall()
    return {name: _window(rows, str(end - timedelta(days=span)), str(end), span) for name, span in WINDOWS}


def _window(rows, start, end, span):
    totals, sessions, models, days = {}, {}, {}, {}
    for day, provider, session, model, *buckets in rows:
        if day < start:
            continue
        summed = totals.setdefault(provider, [0] * 5)
        for index, value in enumerate(buckets):
            summed[index] += value
        sessions.setdefault(provider, set()).add(session)
        tokens = buckets[0] + buckets[2] + buckets[3] + buckets[4]
        models[provider, model] = models.get((provider, model), 0) + tokens
        days[day, provider] = days.get((day, provider), 0) + tokens
    stats = [(provider, inp + write + out + reasoning, out + reasoning, inp, read, write, out, reasoning)
             for provider, (inp, read, write, out, reasoning) in totals.items()]
    sessions = {provider: len(ids) for provider, ids in sessions.items()}
    breakdown = {
        "input": sum(row[3] for row in stats),
        "cacheRead": sum(row[4] for row in stats),
        "cacheWrite": sum(row[5] for row in stats),
        "output": sum(row[6] for row in stats),
        "reasoning": sum(row[7] for row in stats),
    }
    denominator = breakdown["input"] + breakdown["cacheRead"] + breakdown["cacheWrite"]
    window = {
        "tokens": sum(row[1] for row in stats),
        "output": sum(row[2] for row in stats),
        "sessions": sum(sessions.values()),
        "cacheHit": breakdown["cacheRead"] / denominator if denominator else 0.0,
        "breakdown": breakdown,
        "providers": sorted((_provider_summary(row, sessions) for row in stats),
                            key=lambda entry: (-entry["tokens"], entry["id"])),
        "models": sorted(({"name": model, "provider": provider, "tokens": tokens}
                          for (provider, model), tokens in models.items()),
                         key=lambda entry: (-entry["tokens"], entry["provider"], entry["name"])),
    }
    if span:
        window["days"] = _days(days, start, end, span, sorted(totals))
    return window


def _provider_summary(row, sessions):
    buckets = {"input": row[3], "cacheRead": row[4], "cacheWrite": row[5], "output": row[6], "reasoning": row[7]}
    denominator = buckets["input"] + buckets["cacheRead"] + buckets["cacheWrite"]
    return {
        "id": row[0],
        "tokens": row[1],
        "output": row[2],
        "sessions": sessions.get(row[0], 0),
        "cacheHit": buckets["cacheRead"] / denominator if denominator else 0.0,
        "breakdown": buckets,
    }


def _days(days, start, end, span, ids):
    if span > 31:
        return _weeks(days, start, end, ids)
    first = date.fromisoformat(start)
    filled = {(first + timedelta(days=offset)).isoformat(): dict.fromkeys(ids, 0) for offset in range(span + 1)}
    for (day, provider), tokens in days.items():
        if day in filled:
            filled[day][provider] = tokens
    return [{"date": day, "providers": filled[day]} for day in sorted(filled)]


def _weeks(days, start, end, ids):
    last = date.fromisoformat(end)
    count = ((last - date.fromisoformat(start)).days + 1) // 7
    first = last - timedelta(days=count * 7 - 1)  # whole weeks ending on `end`; the partial leading week is dropped
    filled = {(first + timedelta(days=offset * 7)).isoformat(): dict.fromkeys(ids, 0) for offset in range(count)}
    for (day, provider), tokens in days.items():
        bucket = (first + timedelta(days=((date.fromisoformat(day) - first).days // 7) * 7)).isoformat()
        if bucket in filled:
            filled[bucket][provider] += tokens
    return [{"date": day, "providers": filled[day]} for day in sorted(filled)]
