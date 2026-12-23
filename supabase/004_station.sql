-- Room Planner (12/23): home laptop busy flag. Run once in Supabase Dashboard > SQL Editor, after 001-003.
-- One row per worker machine ('laptop'). While paused (and until is in the future) the laptop workers
-- (local_worker, furniture_worker) claim no new jobs: jobs stay 'pending' and run after the pause.
-- Set by scripts/laptop_busy.py (long jobs: video SfM, room mesh, 3DGS) or by the web top bar toggle.
-- The Colab worker ignores it (it is the stand-in while the laptop is busy).

create table if not exists public.station (
  id text primary key,
  paused boolean not null default false,
  reason text,
  until timestamptz,          -- pause ends by itself after this (a crashed script can't block forever)
  set_by text,                -- 'web' | 'script'
  updated_at timestamptz default now()
);
insert into public.station (id) values ('laptop') on conflict (id) do nothing;

drop trigger if exists touch_station on public.station;
create trigger touch_station before update on public.station
  for each row execute function public.touch_updated_at();

alter table public.station enable row level security;
drop policy if exists station_select on public.station;
create policy station_select on public.station for select to anon using (true);
drop policy if exists station_update on public.station;
create policy station_update on public.station for update to anon using (id = 'laptop') with check (id = 'laptop');

grant select on public.station to anon;
grant update (paused, reason, until, set_by) on public.station to anon;
grant select, insert, update, delete on public.station to service_role;
