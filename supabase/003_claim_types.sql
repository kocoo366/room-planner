-- Room Planner (T04): worker claims only job types it has a handler for,
-- so e.g. room_layout jobs created before T07 stay 'pending' instead of failing.
drop function if exists public.claim_job();

create or replace function public.claim_job(p_types text[]) returns setof public.jobs
language sql set search_path = '' as $$
  update public.jobs set status = 'running'
  where id = (
    select id from public.jobs where status = 'pending' and type = any (p_types)
    order by created_at limit 1 for update skip locked
  )
  returning *;
$$;
revoke execute on function public.claim_job(text[]) from public, anon, authenticated;
grant execute on function public.claim_job(text[]) to service_role;
