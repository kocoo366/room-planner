# Workers (12/21: room = local PC, furniture = Colab free T4)

Polls Supabase `jobs` every 3 s, runs the pipeline for the job type, uploads results.
Code: `loop.py` (claim → run → done/error), `pipelines/*.py` (one per job type), `worker.ipynb` (setup / secrets / loop cells only).

## One-time setup
1. Supabase SQL Editor: run `supabase/001_init.sql`, `002_grants.sql`, `003_claim_types.sql` in order.
2. Colab ▸ 🔑 Secrets (notebook access ON):
   - `SUPABASE_URL` — https://xxxx.supabase.co
   - `SUPABASE_SERVICE_KEY` — service_role / secret key (only here; never git, never chat)
   - `HF_TOKEN` — for TRELLIS.2 (T02)

## Start / restart
1. Open `worker/worker.ipynb` in Colab (File ▸ Open notebook ▸ GitHub ▸ kocoo366/room-planner).
2. Runtime ▸ Change runtime type ▸ T4 GPU (ping alone works on CPU).
3. Runtime ▸ Run all. Cell 3 (furniture) needs T4 + Drive access; set `FURNITURE = False` for ping only. Cell 3b (room layout, HorizonNet) needs no Drive; `ROOM = False` to skip. Last cell prints `worker started; handlers=[...]`.

If Colab disconnects: nothing is lost. Jobs stay `pending` (or `running` → put back to `pending` on start). Reopen and Run all.

## Local room worker (PC, since 12/21)
Handles `room_layout` (+ `ping`) only; CPU is enough (~1 min per room). Colab keeps `furniture3d` → in worker.ipynb set `ROOM = False`.
1. Once: copy `worker/.env.example` → `worker/.env` (gitignored) and paste the service_role key yourself. `SUPABASE_URL` is the same as in web/.env.
2. Once: HorizonNet clone at `C:/dev/_ext/HorizonNet` (checkpoint downloads on first run) — or set `HORIZONNET_DIR` in worker/.env.
3. Start: `C:\dev\room-planner\.venv\Scripts\python.exe worker\local_worker.py` from the repo folder. Prints `worker started; handlers=['ping', 'room_layout']`. Stop: Ctrl+C. Restart any time: pending jobs wait, our own `running` jobs are put back to `pending`.

## 360 camera import (program B, PC)
1. Camera: in-camera stitching ON (.insp = unstitched, not accepted). Tripod 1.4 m (or pass `--tripod`).
2. Plug in the camera (USB file transfer), then: `.venv\Scripts\python.exe scripts\import_360.py --once`
   - Photos taken less than 10 min apart are treated as one room (spots 1..N). `--shape free` for L/U rooms; `--per-rect 2` when a U room was shot rectangle by rectangle, 2 photos each.
   - Originals are copied to `captures/360/<time>/` (gitignored). Already imported files are listed in `captures/360/imported.json`.
   - Never upload photos showing people: check first, and mark them skipped in imported.json.
3. The local room worker must be running; rooms appear in the app within seconds.

## Depth check (MoGe-2, Colab T4)
`scripts/depth_batch.ipynb`: re-measures rooms named `360 12-21...` with `worker/pipelines/depth_check.py` and prints HorizonNet vs + depth. The database is unchanged unless `--update` is given. MoGe-2 weights are CC BY-NC-SA 4.0 (non-commercial): downloaded at run time, never committed. On this PC the model needs about 3 GB of free RAM and takes about 3 min per photo on CPU.

## Job flow
`pending` → `claim_job(types)` → `running` → `done` (+ `result`) or `error` (+ `error`).
Only job types with a handler are claimed; others wait (e.g. furniture3d while `FURNITURE = False`).

## Outputs
- furniture3d: `outputs/<job>/model.glb`, `thumb.png` + `furniture` row.
- room_layout (`capture` frames | pano; 360 camera: `capture=pano` + `tripod_height_m`): `outputs/<job>/room.json`, `pano.jpg` (<=1 MB), `layout.jpg` (debug: detected corners) + `rooms` row. `scale.confidence` low (cues disagree or `layout_consistent` false) -> app asks one wall length.
- Local check of a captured room vs tape: `python scripts/eval_room.py captures/<room>` (HorizonNet clone at C:/dev/_ext/HorizonNet).
