-- 12/24 3DGS option: the web view (Spark) shows SOG blurred and warped, the raw PLY fine -> upload SPZ
-- (Spark's own format, ~28 MB for the CEO office). SPZ has no image/json MIME type: allow
-- application/octet-stream in outputs and raise the file limit 25 MB -> 50 MB (free plan maximum per file).
-- Run once in the Supabase SQL editor. Re-running is harmless.
update storage.buckets
set allowed_mime_types = array(
      select distinct unnest(coalesce(allowed_mime_types, array[]::text[]) || array['application/octet-stream'])),
    file_size_limit = 52428800
where id = 'outputs';

select id, file_size_limit, allowed_mime_types from storage.buckets where id = 'outputs';
