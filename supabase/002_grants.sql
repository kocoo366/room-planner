-- Room Planner: table privileges (T04). Run after 001_init.sql.
-- New Supabase projects do not auto-grant tables to anon/service_role, so grant only what is used.
-- RLS policies (001) still restrict rows; these grants only open the doors that policies guard.

grant usage on schema public to anon, service_role;

-- web (anon): create + poll jobs; read/save rooms and layouts; read/edit furniture
grant select, insert on public.jobs to anon;
grant select, insert, update on public.rooms to anon;
grant select, insert, update on public.layouts to anon;
grant select, update on public.furniture to anon;

-- worker (service_role, bypasses RLS)
grant select, insert, update, delete on public.jobs, public.rooms, public.furniture, public.layouts to service_role;
