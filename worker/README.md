# Worker (Colab free T4)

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

## Job flow
`pending` → `claim_job(types)` → `running` → `done` (+ `result`) or `error` (+ `error`).
Only job types with a handler are claimed; others wait (e.g. furniture3d while `FURNITURE = False`).

## Outputs
- furniture3d: `outputs/<job>/model.glb`, `thumb.png` + `furniture` row.
- room_layout: `outputs/<job>/room.json`, `pano.jpg` (<=1 MB), `layout.jpg` (debug: detected corners) + `rooms` row. `scale.confidence` low (cues disagree or `layout_consistent` false) -> app asks one wall length.
- Local check of a captured room vs tape: `python scripts/eval_room.py captures/<room>` (HorizonNet clone at C:/dev/_ext/HorizonNet).
