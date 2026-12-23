-- Room Planner (12/23): outputs bucket file limit 5 MB -> 25 MB.
-- Needed by the room mesh (GLB <= 15 MB, CLAUDE.md section 9 "12/23 ROOM MESH") and the optional 3DGS SOG (<= 20 MB).
-- Free plan: 50 MB per file, 1 GB total. Other outputs keep their own limits in code (furniture GLB <= 2 MB).
-- Allowed types unchanged here; add the SOG type when the 3DGS option is built.
update storage.buckets set file_size_limit = 26214400 where id = 'outputs';
