-- Room Planner (12/24): worker status + health check. Run once in Supabase Dashboard > SQL Editor, after 004.
-- One row per running worker (id = '<station>-<kind>', e.g. 'laptop-room', 'laptop-furniture', 'colab-furniture').
-- Workers (service key) write a heartbeat every 30 s and the job they are on. The web reads the rows (top bar menu)
-- and asks for a health check by setting check_requested_at; the worker answers within ~3 s in check_result,
-- also while a job runs (the check runs in its own thread).

create table if not exists public.worker_status (
  id text primary key,
  station text,                 -- 'laptop' (home PC) | 'colab' | other
  kind text,                    -- 'room' | 'furniture' | 'other'
  handlers text[],
  host text,
  version text,                 -- git commit of the worker code
  started_at timestamptz,
  last_seen timestamptz,        -- heartbeat
  job_id uuid,                  -- job in progress (null = idle)
  job_type text,
  job_started timestamptz,
  check_requested_at timestamptz,   -- set by the web
  check_answered_at timestamptz,    -- set by the worker
  check_result jsonb,
  updated_at timestamptz default now()
);

drop trigger if exists touch_worker_status on public.worker_status;
create trigger touch_worker_status before update on public.worker_status
  for each row execute function public.touch_updated_at();

alter table public.worker_status enable row level security;
drop policy if exists worker_status_select on public.worker_status;
create policy worker_status_select on public.worker_status for select to anon using (true);
drop policy if exists worker_status_check on public.worker_status;
create policy worker_status_check on public.worker_status for update to anon using (true) with check (true);

grant select on public.worker_status to anon;
grant update (check_requested_at) on public.worker_status to anon;   -- the web can only ask for a check
grant select, insert, update, delete on public.worker_status to service_role;
