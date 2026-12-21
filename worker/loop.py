"""Job loop: claim pending jobs from Supabase, run the pipeline for their type, store the result.

Used by worker.ipynb (Colab). Contract: CLAUDE.md section 3 (jobs table).
  pending --claim_job()--> running --handler ok--> done (result)
                                    --exception--> error (error text)
Only types with a registered handler are claimed; others stay 'pending' (supabase/003).
A Colab drop leaves a job 'running'; on start we put those of our own types back to 'pending'.
"""
import json
import time
import traceback
from typing import Callable

from supabase import Client, create_client

POLL_SECONDS = 3


def handle_ping(sb: Client, job: dict) -> dict:
    """Roundtrip test: writes a tiny JSON to outputs/ so storage is exercised too."""
    path = f"{job['id']}/ping.json"
    body = json.dumps({"pong": True, "echo": job.get("params") or {}}).encode()
    sb.storage.from_("outputs").upload(path, body, {"content-type": "application/json", "upsert": "true"})
    return {"version": 1, "pong": True, "echo": job.get("params") or {}, "output_path": f"outputs/{path}"}


HANDLERS: dict[str, Callable[[Client, dict], dict]] = {"ping": handle_ping}


def register(job_type: str, fn: Callable[[Client, dict], dict]) -> None:
    """Pipelines add themselves here (e.g. furniture3d at T06, room_layout at T07)."""
    HANDLERS[job_type] = fn


def connect(url: str, service_key: str) -> Client:
    return create_client(url, service_key)


def requeue_stale(sb: Client, retry_errors: bool = False) -> int:
    """'running' (Colab dropped mid-job) -> 'pending'. With retry_errors, also failed jobs of types we
    handle (a restart usually follows a fix), so each restart retries them once."""
    # only our own job types: with two workers (PC = room_layout, Colab = furniture3d) the other one's
    # running jobs must not be put back (they'd run twice)
    rows = sb.table("jobs").update({"status": "pending"}).eq("status", "running").in_(
        "type", sorted(HANDLERS)).execute().data or []
    if retry_errors:
        rows += sb.table("jobs").update({"status": "pending", "error": None}).eq("status", "error").in_(
            "type", sorted(HANDLERS)).execute().data or []
    return len(rows)


def run_one(sb: Client) -> bool:
    """Claim and process one job. Returns False if the queue was empty."""
    rows = sb.rpc("claim_job", {"p_types": sorted(HANDLERS)}).execute().data
    if not rows:
        return False
    job = rows[0]
    t0 = time.time()
    print(f"[{time.strftime('%H:%M:%S')}] {job['type']} {job['id']} ...", flush=True)
    try:
        fn = HANDLERS.get(job["type"])
        if fn is None:
            raise ValueError(f"no handler for job type {job['type']!r} (handlers: {sorted(HANDLERS)})")
        result = fn(sb, job)
        sb.table("jobs").update({"status": "done", "result": result, "error": None}).eq("id", job["id"]).execute()
        print(f"  done in {time.time() - t0:.1f}s", flush=True)
    except Exception as e:  # keep the loop alive; the job carries the error
        traceback.print_exc()
        msg = f"{type(e).__name__}: {e}"[:2000]
        sb.table("jobs").update({"status": "error", "error": msg}).eq("id", job["id"]).execute()
        print(f"  error: {msg}", flush=True)
    return True


def run_forever(sb: Client, poll_seconds: float = POLL_SECONDS, retry_errors: bool = True) -> None:
    n = requeue_stale(sb, retry_errors)
    print(f"worker started; handlers={sorted(HANDLERS)}; requeued {n} stale/failed job(s). Stop: interrupt the cell.", flush=True)
    idle_since = time.time()
    while True:
        try:
            if run_one(sb):
                idle_since = time.time()
                continue
        except Exception:  # network hiccup etc. -> wait and retry
            traceback.print_exc()
        if time.time() - idle_since > 600:
            print(f"[{time.strftime('%H:%M:%S')}] idle, polling...", flush=True)
            idle_since = time.time()
        time.sleep(poll_seconds)
