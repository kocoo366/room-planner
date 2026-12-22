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

## Home laptop room worker (RTX 2060 6 GB, recommended for the depth check)
Same worker as above, but on the GPU: HorizonNet takes about 1-2 s and the MoGe-2 depth check about 15-30 s per photo (estimate; CPU about 3 min). TRELLIS (7.3 GB VRAM) does not fit, so furniture stays on Colab.
**Run only one room worker at a time.** Both would claim `room_layout`, and the office PC (no DEPTH_CHECK) would give uncorrected rooms.
1. Install Git and Python 3.12 (python.org, tick "Add to PATH").
2. In PowerShell:
   ```
   cd C:\dev; git clone https://github.com/kocoo366/room-planner.git; cd room-planner
   py -3.12 -m venv .venv
   .venv\Scripts\python.exe -m pip install --upgrade pip
   .venv\Scripts\python.exe -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu126
   .venv\Scripts\python.exe -m pip install -r worker\requirements.txt -r worker\requirements-local.txt
   ```
   Then install the three MoGe lines from `worker/requirements-local.txt`.
3. Install HorizonNet: `git clone https://github.com/sunset1995/HorizonNet.git C:\dev\_ext\HorizonNet`, then `git -C C:\dev\_ext\HorizonNet checkout 43b7fdea131e306f781a57b5476dd37390040fa5`. The checkpoint downloads on the first run.
4. Create `worker/.env` from `.env.example`. Paste the service key yourself, and add `DEPTH_CHECK=1`.
5. Check the GPU: `.venv\Scripts\python.exe -c "import torch; print(torch.cuda.is_available(), torch.cuda.get_device_name(0))"` must print `True ... RTX 2060`.
6. Start: `.venv\Scripts\python.exe worker\local_worker.py`. The output must show `HorizonNet ready on cuda`. The first room downloads MoGe-2 (about 1.3 GB).
7. 360 import also runs here, with the camera plugged into this laptop (see above).

**Update after a code change (12/22: doors/windows):** stop the worker (Ctrl+C), then
```
cd C:\dev\room-planner; git pull
.venv\Scripts\python.exe -m pip install transformers==5.27.1
.venv\Scripts\python.exe worker\local_worker.py
```
The first door/window search downloads Grounding DINO tiny (about 0.7 GB, Apache-2.0). New 360 rooms get door/window suggestions automatically (`OPENINGS=0` in `worker/.env` turns that off); older rooms: [문·창문 자동 찾기] in the 모양 확인 step. An old worker still running gives "need >= 6 up-row photos" on those jobs: update it, failed jobs are retried once on start.

## 360 camera import (program B, PC)
1. Camera: in-camera stitching ON (.insp = unstitched, not accepted). Tripod 1.4 m (or pass `--tripod`).
2. Plug in the camera (USB file transfer), then: `.venv\Scripts\python.exe scripts\import_360.py --once`
   - Photos taken less than 10 min apart are treated as one room (spots 1..N). `--shape free` for L/U rooms; `--per-rect 2` when a U room was shot rectangle by rectangle, 2 photos each.
   - Originals are copied to `captures/360/<time>/` (gitignored). Already imported files are listed in `captures/360/imported.json`.
   - Never upload photos showing people: check first, and mark them skipped in imported.json.
3. The local room worker must be running; rooms appear in the app within seconds.

## 360 camera control (furniture photo from the laptop, SDK, PC)
- SDK (Camera SDK 2.2.4, X4 Air supported) unzipped OUTSIDE the repo: C:\dev\_ext\insta360-sdk\camera\... (never commit it).
- Desktop SDK = USB only (no Wi-Fi). On plugging in, pick "Android" on the camera's USB prompt (not "file transfer").
  In file-transfer mode the SDK sees the camera but libusb cannot open it (LIBUSB_ERROR_NOT_SUPPORTED).
- Driver (once per PC): Android mode is USB 2E1A:0002 with no Windows driver -> Zadig (github pbatard/libwdi)
  Device > Create New Device, USB ID 2E1A 0002, WinUSB, Install Driver. Never install on 2E1A:1005 (file transfer).
- Check: `.venv\Scripts\python.exe scripts\furniture_shot.py --probe` -> "Succeed to open camera".
- Shoot: `.venv\Scripts\python.exe scripts\furniture_shot.py` -> front lens only, one photo, downloaded to captures/furniture/ and flattened to <name>_flat.jpg,
  lenses back to both. Then 가구 등록 -> 갤러리에서 선택.
- Room 360 import still needs "file transfer" mode (import_360.py reads the DCIM drive).

## Depth check (MoGe-2, Colab T4)
`scripts/depth_batch.ipynb`: re-measures rooms named `360 12-21...` with `worker/pipelines/depth_check.py` and prints HorizonNet vs + depth. The database is unchanged unless `--update` is given. MoGe-2 weights are CC BY-NC-SA 4.0 (non-commercial): downloaded at run time, never committed. On this PC the model needs about 3 GB of free RAM and takes about 3 min per photo on CPU.

## Job flow
`pending` → `claim_job(types)` → `running` → `done` (+ `result`) or `error` (+ `error`).
Only job types with a handler are claimed; others wait (e.g. furniture3d while `FURNITURE = False`).

## Outputs
- furniture3d: `outputs/<job>/model.glb`, `thumb.png` + `furniture` row.
- room_layout (`capture` frames | pano; 360 camera: `capture=pano` + `tripod_height_m`): `outputs/<job>/room.json`, `pano.jpg` (<=1 MB), `layout.jpg` (debug: detected corners) + `rooms` row. `scale.confidence` low (cues disagree or `layout_consistent` false) -> app asks one wall length.
- Local check of a captured room vs tape: `python scripts/eval_room.py captures/<room>` (HorizonNet clone at C:/dev/_ext/HorizonNet).
