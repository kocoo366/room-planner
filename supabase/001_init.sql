-- Room Planner: initial schema (T04). Run once in Supabase Dashboard > SQL Editor.
-- No login: web uses the publishable/anon key (role anon); Colab worker uses service_role (bypasses RLS).
-- Contracts: CLAUDE.md section 3. Add fields OK; change/remove -> log in section 9 first.

-- ---------- tables ----------
create table if not exists public.jobs (
  id uuid primary key default gen_random_uuid(),
  type text not null check (type in ('ping', 'furniture3d', 'room_layout')),
  status text not null default 'pending' check (status in ('pending', 'running', 'done', 'error')),
  input_paths text[],
  params jsonb default '{}',
  result jsonb,
  error text,
  created_at timestamptz default now(),
  updated_at timestamptz default now()
);
create index if not exists jobs_pending_idx on public.jobs (created_at) where status = 'pending';

create table if not exists public.rooms (
  id uuid primary key default gen_random_uuid(),
  job_id uuid references public.jobs (id) on delete set null,
  name text,
  room jsonb not null,              -- room.json (version 1)
  created_at timestamptz default now(),
  updated_at timestamptz default now()
);

create table if not exists public.furniture (
  id uuid primary key default gen_random_uuid(),
  job_id uuid references public.jobs (id) on delete set null,
  name text,
  category text not null check (category in ('desk', 'table', 'chair', 'storage', 'sofa', 'partition', 'other')),
  dims_m jsonb not null,            -- {"w":..,"d":..,"h":..}
  glb_path text,
  thumb_path text,
  created_at timestamptz default now(),
  updated_at timestamptz default now()
);

create table if not exists public.layouts (
  id uuid primary key default gen_random_uuid(),
  room_id uuid references public.rooms (id) on delete cascade,
  name text,
  scene jsonb not null,             -- layouts.scene (version 1)
  created_at timestamptz default now(),
  updated_at timestamptz default now()
);

-- ---------- updated_at ----------
create or replace function public.touch_updated_at() returns trigger
language plpgsql set search_path = '' as $$
begin
  new.updated_at := now();
  return new;
end $$;

do $$
declare t text;
begin
  foreach t in array array['jobs', 'rooms', 'furniture', 'layouts'] loop
    execute format('drop trigger if exists touch_%1$s on public.%1$I', t);
    execute format('create trigger touch_%1$s before update on public.%1$I for each row execute function public.touch_updated_at()', t);
  end loop;
end $$;

-- ---------- worker: atomically claim the oldest pending job ----------
create or replace function public.claim_job() returns setof public.jobs
language sql set search_path = '' as $$
  update public.jobs set status = 'running'
  where id = (
    select id from public.jobs where status = 'pending'
    order by created_at limit 1 for update skip locked
  )
  returning *;
$$;
revoke execute on function public.claim_job() from public, anon, authenticated;
grant execute on function public.claim_job() to service_role;

-- ---------- RLS (minimal, no login) ----------
alter table public.jobs enable row level security;
alter table public.rooms enable row level security;
alter table public.furniture enable row level security;
alter table public.layouts enable row level security;

-- jobs: web may create pending jobs and read them (polling); only the worker updates.
drop policy if exists jobs_select on public.jobs;
create policy jobs_select on public.jobs for select to anon using (true);
drop policy if exists jobs_insert on public.jobs;
create policy jobs_insert on public.jobs for insert to anon
  with check (status = 'pending' and result is null and error is null);

-- rooms / layouts: web reads and saves edits (M3/M5). furniture: read + rename/resize.
drop policy if exists rooms_select on public.rooms;
create policy rooms_select on public.rooms for select to anon using (true);
drop policy if exists rooms_insert on public.rooms;
create policy rooms_insert on public.rooms for insert to anon with check (true);
drop policy if exists rooms_update on public.rooms;
create policy rooms_update on public.rooms for update to anon using (true) with check (true);

drop policy if exists furniture_select on public.furniture;
create policy furniture_select on public.furniture for select to anon using (true);
drop policy if exists furniture_update on public.furniture;
create policy furniture_update on public.furniture for update to anon using (true) with check (true);

drop policy if exists layouts_select on public.layouts;
create policy layouts_select on public.layouts for select to anon using (true);
drop policy if exists layouts_insert on public.layouts;
create policy layouts_insert on public.layouts for insert to anon with check (true);
drop policy if exists layouts_update on public.layouts;
create policy layouts_update on public.layouts for update to anon using (true) with check (true);

-- ---------- storage ----------
-- inputs: private; web uploads only (worker reads + deletes with service_role).
-- outputs: public read (GLB, textures, thumbs); only the worker writes.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values
  ('inputs', 'inputs', false, 10485760, array['image/jpeg', 'image/png', 'image/webp']),
  ('outputs', 'outputs', true, 5242880, array['model/gltf-binary', 'image/jpeg', 'image/png', 'image/webp', 'application/json'])
on conflict (id) do update set public = excluded.public,
  file_size_limit = excluded.file_size_limit, allowed_mime_types = excluded.allowed_mime_types;

drop policy if exists inputs_upload on storage.objects;
create policy inputs_upload on storage.objects for insert to anon
  with check (bucket_id = 'inputs');
