# Workers (12/21: room = local PC, furniture = Colab free T4; 12/22: furniture can also run on the home laptop in WSL2)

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
Same worker as above, but on the GPU: HorizonNet takes about 1-2 s and the MoGe-2 depth check about 15-30 s per photo (estimate; CPU about 3 min). TRELLIS 1024_cascade (7.3 GB VRAM) does not fit; the 512 mode does, in WSL2 (next section).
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

**GPU notes for this laptop (12/22, also for the 3DGS/SfM tools):**
- Remote access: use Chrome Remote Desktop, not RDP. In an RDP session Vulkan does not see the NVIDIA GPU.
- The laptop has AMD integrated graphics + the RTX 2060. An old AMD Vulkan layer (`VK_LAYER_AMD_switchable_graphics` 1.2.133) breaks the GPU list. Turn it off once in an admin PowerShell: `setx DISABLE_LAYER_AMD_SWITCHABLE_GRAPHICS_1 1 /M`
- NVIDIA driver 580 or newer (CUDA COLMAP); now 621.47.
- Check: `vulkaninfo --summary` lists `NVIDIA GeForce RTX 2060 with Max-Q Design`.
- PowerShell: temporary variables are `$env:NAME="value"`; quote arguments that contain commas.

**Home PC one-click start (12/24):** `scripts\start_workers.bat` (desktop shortcut "작업자 켜기") runs `git pull`, then opens the room worker (PowerShell window) and the furniture worker (WSL window); a worker that is already running is skipped. Not registered to start with Windows (user decision). Make the shortcut once (PowerShell):
`$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\작업자 켜기.lnk'); $s.TargetPath='C:\dev\room-planner\scripts\start_workers.bat'; $s.WorkingDirectory='C:\dev\room-planner'; $s.Save()`

**Worker status + health check (12/24, needs supabase/006_worker_status.sql):** every worker writes a heartbeat row (id `<station>-<kind>`: laptop-room, laptop-furniture, colab-furniture) every 30 s from a background thread (worker/status.py). The web top bar [집 PC] menu lists them (on = signal within 90 s, job in progress); tapping one asks for a health check (DB / storage round trip, GPU memory if torch is loaded, free disk, job loop alive, code version), answered within ~3 s even during a job. Without the table the worker prints one warning and runs as before.

**Update after a code change (12/22: doors/windows):** stop the worker (Ctrl+C), then
```
cd C:\dev\room-planner; git pull
.venv\Scripts\python.exe -m pip install transformers==5.27.1
.venv\Scripts\python.exe worker\local_worker.py
```
The first door/window search downloads Grounding DINO tiny (about 0.7 GB, Apache-2.0). New 360 rooms get door/window suggestions automatically (`OPENINGS=0` in `worker/.env` turns that off); older rooms: [문·창문 자동 찾기] in the 모양 확인 step. An old worker still running gives "need >= 6 up-row photos" on those jobs: update it, failed jobs are retried once on start.

## Home laptop: one GPU for everything (rules, 12/23)
The home laptop (RTX 2060 6 GB) runs the room worker (Windows), the furniture worker (WSL) and the manual long jobs (video SfM, room mesh, 3DGS). They share 6 GB of VRAM.
1. **Before a long job** (SfM, room mesh, 3DGS): put it behind the busy flag, from the repo folder:
   `.venv\Scripts\python.exe scripts\laptop_busy.py run --reason "영상 SfM" -- <the long command ...>`
   It waits for running jobs to finish, pauses both laptop workers (jobs wait in the queue), runs the command and frees them afterwards (also on error / Ctrl+C; a closed window frees them within 15 min). The web top bar shows "노트북 작업 중" and has the same switch (30 min .. 4 h, or free now) for jobs started by hand (e.g. the OOOSplat app). Other commands: `laptop_busy.py status | busy --minutes 60 --reason ... | clear`.
   Needs supabase/004_station.sql (run 12/23) and workers from this version or later; older workers ignore the flag -> stop the furniture worker by hand (Ctrl+C in the Ubuntu window).
   If furniture must be made meanwhile, start the Colab worker (it ignores the flag). Never run two furniture workers at once (each requeues the other's running jobs).
2. **No long jobs right before a demo.**
3. **Disk:** check C: has >= 10 GB free before a long job (the lounge 3DGS stopped once on a full disk). Delete intermediate files (frames, depth maps) when the job is done.
4. After the long job: start the furniture worker again (and stop Colab if it was used).

## Home laptop furniture worker (WSL2 Ubuntu, TRELLIS 512, since 12/22)
Claims only `furniture3d`. **Never together with the Colab furniture worker** (each puts the other's running jobs back to pending). Rooms stay on the Windows `local_worker.py`; both share the 6 GB GPU, so avoid room and furniture jobs at the same moment.
1. Windows PowerShell, once: WSL memory 12 GB + swap 16 GB (TRELLIS needs ~7 GB RAM):
   `"[wsl2]`nmemory=12GB`nswap=16GB" | Out-File -Encoding ascii $env:USERPROFILE\.wslconfig; wsl --shutdown` (back up an existing .wslconfig first; 12/22 the old one was memory=2GB -> .wslconfig.bak).
2. `wsl --install -d Ubuntu-24.04`, pick a user name and password.
3. In Ubuntu: `bash <(wget -qO- https://raw.githubusercontent.com/kocoo366/room-planner/main/worker/setup_wsl.sh)` (log `~/setup_wsl.log`; re-run resumes):
   GPU check -> apt build tools -> repo clone in ~ + copies `C:\dev\room-planner\worker\.env` -> venv `~/rp-venv` + torch cu130 -> CUDA toolkit of the same version -> TRELLIS extensions (`trellis_install.sh` with ROOT=$HOME, ~30-60 min) -> `hf auth login` (paste the HF read token, hidden) + model download.
   - Step 4 is silent (`pip -q`, torch is several GB). If it ends with no message, run the pip lines by hand to see the error.
   - WSL keeps libcuda.so in `/usr/lib/wsl/lib`: without `LIBRARY_PATH` the nvdiffrec link (`-lcuda`) fails; the script sets it (also in ~/.bashrc).
4. Start: `~/rp-venv/bin/python ~/room-planner/worker/furniture_worker.py` -> `pipeline: 512`, `worker started; handlers=['furniture3d']`. `FURNITURE_PIPELINE=1024_cascade` overrides (does not fit 6 GB).
5. Update: `git -C ~/room-planner pull`, restart.

**Q1 eval at 512 on this laptop (12/23)** — eval.md Q1 was made with 1024_cascade on Colab; the service now runs 512, so Q1 is scored again at 512. Stop `furniture_worker.py` first (one TRELLIS on the 6 GB GPU at a time).
1. Data (~15 MB, AI Hub 35 subset; never into the repo): copy `35_q1_subset.zip` from the office PC `C:\dev\aihub-data\` or Drive `MyDrive/room-planner/` to the laptop, e.g. `C:\Users\<you>\Downloads\`. In Ubuntu: `mkdir -p ~/q1 && unzip -q /mnt/c/Users/<you>/Downloads/35_q1_subset.zip -d ~/q1`
2. Generate (35 objects, ~100 s each, about 1 h; resumable, re-run continues):
   `cd ~/room-planner && git pull && ~/rp-venv/bin/python scripts/eval_furniture.py generate ~/q1/35_q1_subset ~/q1/out_512 --local 2>&1 | tee ~/q1/gen_512.log` -> first lines `pipeline: 512`, then `[1/35] ...`.
3. Score (CPU, ~10-20 min): `~/rp-venv/bin/python scripts/eval_furniture.py score ~/q1/35_q1_subset ~/q1/out_512` -> `~/q1/out_512/q1.md` starts with `Pipeline: 512`. Copy `q1.md`, `q1.json`, `gen.json` and `sheets/` to Windows (`cp -r ~/q1/out_512 /mnt/c/Users/<you>/Downloads/`) for eval.md.

## 360 camera import from the web (12/26, main way)
User rule 12/26: nobody should type a command. New room page -> 360 card -> **[📂 카메라에서 가져오기]** (Chrome / Edge on a PC with the Syncthing folder):
1. Pick the camera's DCIM folder (camera in USB "file transfer"). Photos and videos are grouped by time (> 10 min gap = next room), new groups ticked, already sent ones marked (this browser's localStorage), video-only groups greyed out.
2. **[집 PC로 보내기]**: the first time it asks for `C:\dev\rp-video` (must hold `.stfolder`; remembered in IndexedDB, the browser may ask "allow" again after a restart). Originals + the first video (with its `_10_` twin) are copied to `C:\dev\rp-video\<YYYYMMDD_HHMM>\`, `manifest.json` last, always `hide_people` + `upload` (same format as `import_360.send_video`): 집 PC fills people + shadows out, uploads the filled photos with their room_layout jobs (params.source `web_import`), then makes the mesh.
3. Adds `(?d)*.crswap` to `.stignore` of that folder once (Chrome writes `<name>.crswap` while copying; Syncthing must not send those).
- Nothing goes to the cloud from the browser; originals stay on the camera SD card (not copied to captures/360 any more).
- If no room worker answers, the page says to turn 집 PC on ([작업자 켜기]); the files wait in the folder meanwhile.
- Not in the web: a video shot later in a room captured before (`--video-with`) -> the program below.

## 360 camera import (program B, PC; backup since 12/26)
1. Camera: in-camera stitching ON (.insp = unstitched, not accepted). Tripod 1.4 m (or pass `--tripod`).
2. Plug in the camera (USB file transfer), then: `.venv\Scripts\python.exe scripts\import_360.py --once`
   - Photos taken less than 10 min apart are treated as one room (spots 1..N). Default `--shape auto` (12/24: box or free outline, whichever follows the ceiling line; finds columns); `--shape free` for L/U rooms; `--per-rect 2` when a U room was shot rectangle by rectangle, 2 photos each.
   - Originals are copied to `captures/360/<time>/` (gitignored). Already imported files are listed in `captures/360/imported.json`.
   - Never upload photos showing people: use `--hide-people` (12/25: the originals go to 집 PC by Syncthing, people +
     their shadows are filled there on the GPU, only the filled copy is uploaded; the video worker must be on), or
     check first and mark them skipped in imported.json.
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

## Video reconstruction (branch `recon`, P1, off by default)
On the home laptop (PowerShell), once: `git -C C:\dev\room-planner fetch` then `git -C C:\dev\room-planner checkout recon`
(recon = main + the recon files), then `powershell -ExecutionPolicy Bypass -File C:\dev\room-planner\worker\setup_recon.ps1`
(COLMAP 4.2.1 CUDA + FFmpeg 9.1 LGPL into C:\dev\_ext; the COLMAP line must not say "without GPU support").
Run: `$env:RECON_ENABLED="1"; C:\dev\room-planner\.venv\Scripts\python.exe C:\dev\room-planner\scripts\recon_360_video.py --tag <name> --video <ERP.mp4> --spots <tripod photos...>`
Results stay in C:\dev\rp-data\recon\<name>\ (result.json: frames/spots registered, scale, ceiling, spot turns). Nothing is uploaded.
The mesh is in the reference spot room's plan frame: if that room's outline is re-read (12/24 CEO office, shape auto), rebuild the mesh with `--mesh` or shift it (12/24: the office PC copy was shifted 0.59 m, the laptop copy was rebuilt).

**3DGS option (12/24, branch recon, home PC; wrap long steps in `scripts\laptop_busy.py run --reason "..." --`):**
From 12/26 the web does this: walk view of a room whose mesh came from the video flow -> **[3DGS 만들기]** -> modal -> `room.splat_request` = requested; 집 PC's video worker (restart it after updating) runs `scripts/splat_make.py --tag <room.mesh.tag> --layout-room <room id>` under laptop_busy = steps 1-4 below (Brush at `BRUSH_EXE`, default the OOOSplat install), stages shown on the button, log `<work>\splat_worker.log`. Needs the recon work dir on 집 PC (rooms made there by the video worker). By hand:
1. `python scripts\splat_prepare.py --tag <name>` -> `<work>\splat` (our SfM as a classic COLMAP dataset; the splats land in the room mesh frame).
2. `"C:\Program Files\OOOSplat\engines\brush\brush_app.exe" <work>\splat --total-train-iters 15000 --max-resolution 768 --max-splats 1500000 --units-per-meter <1 / scale_m_per_unit> --export-every 5000` (CEO office: 2.09, 10 min 15 s).
3. `python scripts\splat_crop.py --tag <name> --ply <work>\splat_exports\export_15000.ply --layout-room <room id> --margin 100 --margin-up 100 --margin-down 100` (matrix only, no crop: cropping darkens and blurs 3DGS; run it on the PC whose SfM trained the splats).
4. `npx -y @playcanvas/splat-transform -w <work>\splat_crop.ply -N <work>\splat.spz` then `python scripts\splat_upload.py --tag <name> --layout-room <room id> --spz` (needs supabase/007; SOG looks blurred in Spark, use SPZ).
5. Method 3 check (optional): `brush_app.exe export-depth --ply ... --dataset <work>\splat --output <work>\gs_depth --max-resolution 768`, then `python scripts\mesh_compare.py --tag <name> --depth-dir <work>\gs_depth --layout-room <room id>`.
Room workers on the laptop pick up shape 'auto' only after `git pull` on branch recon (main still has rect/free).
Without RECON_ENABLED=1 the script refuses to run; the room/furniture workers never use it. RECON_GPU=0 forces CPU.

## Walk-through video -> room mesh, automatic (12/25, branch `recon`)
Roles: 사무실 PC = camera + `scripts/import_360.py`; 집 PC = processing (`worker/video_worker.py`, GPU).
Transfer = Syncthing (MPL, PC to PC, no cloud): folder "360 영상", ID `rp-video`, path `C:\dev\rp-video` on both PCs,
Send & Receive. Install once per PC: `winget install --id Syncthing.Syncthing -e`, run `syncthing`, settings at
http://127.0.0.1:8384 (usage reporting off), add the other PC's device ID, share the folder.
- 사무실 PC: import_360 finds `VID_*_00_*.insv` next to the tripod photos (same capture: within 10 min). Photos go up as
  usual (room_layout jobs, params.video -> room.video "sent"); the first video + the original photos are copied to
  `C:\dev\rp-video\<YYYYMMDD_HHMM>\` and `manifest.json` is written last. A video with no tripod photos is skipped
  (the scale comes from the tripod). `--no-video` leaves videos on the camera.
- 집 PC, once: MediaSDK (Insta360, outside the repo) unzipped so that
  `C:\dev\_ext\insta360-sdk\MediaSDK\bin\MediaSDKTest.exe` exists:
  `Expand-Archive -Path <MediaSDK-3.2.0-...zip> -DestinationPath C:\dev\_ext\insta360-sdk\MediaSDK`; plus
  `worker/setup_recon.ps1` (COLMAP CUDA + FFmpeg) and MoGe as for `--mesh`.
- 집 PC: `scripts/start_workers.ps1` starts Syncthing and the video worker (needs `C:\dev\rp-video`). The worker waits
  for the files and the spot rooms, then runs `recon_360_video.py --insv ... --mapper global --mesh --publish`
  under `laptop_busy.py` (room/furniture workers pause meanwhile). One spot: split + upload at once. Several spots:
  the poses go to the merge screen; once the user saves the merge, the merged room gets the mesh. Then the capture
  folder is deleted (also on 사무실 PC by Syncthing; the camera SD card keeps the originals).
- Web: room.video {status sent|processing|merge|done|error, stage} -> card tag "3D 메시 만드는 중" / "합치면 3D 메시";
  inside view: [기존 가구 보이기] / [3DGS로 보기] greyed out with the reason when the room has no mesh / 3DGS.
- State: `C:\dev\rp-data\recon\v_<tag>\video_state.json` + `video_worker.log`. A failed capture is retried once on
  worker restart; delete video_state.json to start it over. Fallback (SDK problem): Studio MP4 by hand,
  `recon_360_video.py --video <mp4>` (section above).
- **Code update on 집 PC = restart the worker.** The worker runs the code that was on disk when it started: close the
  window "영상 작업자 (집 PC)", then the desktop icon [작업자 켜기] (git pull + start). A capture sent before the
  restart is processed by the old code.
- **Send again:** a capture with a new manifest `made` is processed again (same `made` and status done = skipped).
  From 사무실 PC: `import_360.send_video(tag, [insv], [photos], [job ids], 1.4, hide=True)` (see the module).
- `--video-with <capture tag>`: a video shot later in a room captured before goes with that capture's tripod photos
  and jobs (jobs uploaded by 집 PC are looked up on the server by params.group).
- `--hide-people` (12/25, user: on 집 PC's GPU, the office CPU took 1-2 min per photo): manifest `hide_people` +
  `upload [{name, params}]`; `video_worker.prepare_spots` fills people + their shadows (`pipelines/hide_people.py`:
  Grounding DINO 'a person.' on wrapping tiles, shadow = smooth pieces 0.60-0.94 as bright as the wall beside the
  person, LaMa fill) into `<work>/spots/<same name>` + `<name>_people.png` (what was filled), uploads those copies with
  their room_layout jobs, frees the GPU, then recon. A capture without a video ends there. Originals never pass
  through the cloud and stay in `captures/360/<tag>/` on 사무실 PC.

What `recon_360_video.py` does inside a capture (12/25; each switch turns one step off for tests):
| Step | What | Switch |
|---|---|---|
| frames | MediaSDK stitches every 10th frame (3 fps, 3072 px), blurry ones dropped | |
| frame selection | `recon/keyframes.py`: parallax left after the best rotation between consecutive frames (ORB on a 1024 px copy); kept at >= 1.5 deg, before shared features drop under 120, never more than 4 skipped. If fewer frames do not register (< 90 % or a spot missing), SfM runs again on every sharp frame | `RECON_KEYFRAMES=0` |
| SfM | COLMAP global mapper on cube faces (rig), spots registered into the model | |
| mesh frames | by position: none within 0.12 m of an earlier one (second laps, standing still) | `RECON_KEYFRAMES=0` -> `--mesh-step` |
| people | Grounding DINO on the mesh frames only; masked out of depth + textures | `RECON_PEOPLE=0` |
| mesh | MoGe-2 depth per cube face + Open3D TSDF | |
| empty photos | `recon/defurnish.py` on every spot photo (UperNet ADE20K + LaMa) -> `<work>/empty/<photo>_empty.jpg` + `_empty_mask.png` (painted-out area, people area added) | `RECON_DEFURNISH=0` |
| textures | walls / ceiling from the empty photos; floor: where furniture or people were painted out -> the clean floor pattern; more than half guessed -> the whole floor from that pattern (no seams) | `RECON_FLOOR_PATTERN=0` |
| (off) tripod floor from the video | tried 12/25, pasted a mismatched patch into the filled floor | `RECON_TRIPOD_FLOOR=1` |

Reuse: the work folder `C:\dev\rp-data\recon\v_<tag>` keeps frames, faces, COLMAP, people masks and empty photos.
`inputs.json` records the inputs (video / spot photos: name, size, mtime; fps, face size, selection rule); when they
change, what was made from them is removed first (video -> all; face size or selection rule -> faces onward; spot
photos -> spot faces + COLMAP). `defurnish.VERSION` clears `<work>/empty/` when the mask rules change; a spot photo
newer than its empty photo is painted out again.

Meeting room (255 frames, 12/26, 집 PC RTX 2060): from scratch ~24 min before frame selection, ~10 min after
(SDK 161 s, selection 12 s, COLMAP 58 s with 129 frames / 19,326 pairs, people ~115 s on 77 frames, mesh 201 s,
empty photo + textures + upload ~45 s); quality the same (scale spread 0 %, ceiling 2.82 m, wall offsets
-0.04 / 0.11 / 0.29 / 0.03 m). Capture hint (web): one slow lap + once through the middle is enough.
