"""Laptop busy flag (supabase/004_station.sql): read by the job loop, written by scripts/laptop_busy.py and the web.

paused counts only while `until` is in the future, so a crashed long job can't block the workers forever.
A missing table (SQL not run yet) means "not paused" with one warning, so this code is safe to deploy first.
"""
import time
from datetime import datetime, timedelta, timezone

DEFAULT_ID = 'laptop'
_cache: dict = {}
_warned = False


def _now():
    return datetime.now(timezone.utc)


def _parse(ts):
    if not ts:
        return None
    return datetime.fromisoformat(ts.replace('Z', '+00:00'))


def effective(row):
    """True if the row says paused and the pause has not run out."""
    if not row or not row.get('paused'):
        return False
    until = _parse(row.get('until'))
    return until is None or until > _now()


def read(sb, station_id=DEFAULT_ID):
    rows = sb.table('station').select('*').eq('id', station_id).execute().data or []
    return rows[0] if rows else None


def is_paused(sb, station_id=DEFAULT_ID, max_age=10.0):
    """Cached for max_age seconds (the loop polls every 3 s). Errors -> not paused."""
    global _warned
    hit = _cache.get(station_id)
    if hit and time.time() - hit[0] < max_age:
        return hit[1] if effective(hit[1]) else None
    try:
        row = read(sb, station_id)
    except Exception as e:  # table missing / network: never block the queue because of the flag
        if not _warned:
            print(f'station flag unavailable ({type(e).__name__}); running without it', flush=True)
            _warned = True
        row = None
    _cache[station_id] = (time.time(), row)
    return row if effective(row) else None


def set_paused(sb, minutes, reason, set_by='script', station_id=DEFAULT_ID):
    until = (_now() + timedelta(minutes=minutes)).isoformat()
    sb.table('station').update({'paused': True, 'reason': reason, 'until': until, 'set_by': set_by}).eq(
        'id', station_id).execute()
    _cache.pop(station_id, None)
    return until


def clear(sb, station_id=DEFAULT_ID):
    sb.table('station').update({'paused': False, 'until': None, 'set_by': None}).eq('id', station_id).execute()
    _cache.pop(station_id, None)
