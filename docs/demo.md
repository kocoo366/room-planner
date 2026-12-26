# Room Planner demo (deadline 12/29, moved from 12/23)

**URL:** https://kocoo366.github.io/room-planner/ . The header shows the commit (`v<sha>`), so you can confirm the deployed version.
**Devices:**
- Insta360 X4 Air on a 1.4 m tripod (room and furniture capture).
- Laptop (home, RTX 2060): browser for the app, room worker (`worker/local_worker.py`), video worker.
- Furniture 3D: Colab free T4 (`worker/worker.ipynb`), or the home laptop in WSL2 (`worker/furniture_worker.py`, TRELLIS 512, setup 12/22). Only one of the two at a time.
- 사무실 PC (optional; on main since 12/26): the camera is plugged in here; the web page [카메라에서 가져오기] (12/26, Chrome/Edge; `import_360.py` is the backup) sends the walk-through video (.insv) + tripod photos to 집 PC by Syncthing (`C:\dev\rp-video`), 집 PC's video worker makes the room mesh (meeting room ~10 min).
- Phone (optional): furniture photo.
- Tablet T20: secondary only (viewer). Decided 12/21.

## Core value
No floor plan and no tape measure: capture the room, photograph the furniture, place it in 3D.

## Before the demo (checklist, ~20 min ahead)
1. **Laptop room worker** updated and running:
   `git pull` → `.venv\Scripts\python.exe -m pip install transformers==5.27.1` (once) → `.venv\Scripts\python.exe worker\local_worker.py`. The output shows `HorizonNet ready on cuda` and `worker started`. Only one room worker at a time (office PC worker off).
2. **Furniture worker (one of):**
   - Colab: open `worker/worker.ipynb` from GitHub, T4 GPU, Run all. The last cell prints `worker started; handlers=['furniture3d', 'ping']` (`ROOM = False` by default). Keep the tab open.
   - Home laptop (if the WSL setup passed its first test): Ubuntu window → `~/rp-venv/bin/python ~/room-planner/worker/furniture_worker.py` → `pipeline: 512`, `worker started`. Room and furniture jobs then share the 6 GB GPU: avoid making a room while a furniture item is generating.
   - **Laptop GPU rule:** no long job (video SfM, room mesh, 3DGS) running or planned during the demo; C: >= 10 GB free (worker/README "one GPU for everything").
3. **App**: open the URL, check the header sha = latest commit. Top bar ⚙ → [연결 테스트] → ping comes back "done".
4. **Camera**: charged, in-camera stitching ON, tripod at 1.4 m. USB mode "file transfer" for room import (never install the WinUSB driver on 2E1A:1005).
5. **Prepared data** (fallback if live capture fails): meeting room 2 (3 spots, merged 3.60 x 4.25 m, glass door found), the U lounge merge (f2803d67), furniture: air purifier from a tripod 360 photo (42.5 x 25 x 65 cm vs real 45 x 24 x 63), meeting chair.
6. No people in the photos: the web import always sends the originals to 집 PC, which fills people + shadows out and uploads only the filled copies (video worker on).
7. Video flow: 집 PC desktop [작업자 켜기] after any code update (the video worker runs the code it started with); Syncthing running on both PCs; capture hint: one slow lap + once through the middle.

## Scenario (about 10 min)
Rehearsed 12/26 with the user, steps 1-7 all ok after the fixes logged in CLAUDE.md section 10 (web camera import, modal confirms, fixed message areas, placed-furniture list).
1. **Landing → home "내 공간"**: the landing page shows the three steps; [시작하기] → home: "만드는 중" (jobs in progress and which worker they need), **배치한 방** first (plan with furniture footprints → step 3), room cards (size, area, ceiling, date; sort), my furniture (tap = detail: rename, resize without a new model). Lists are paged.
2. **New room (360)**: [+ 새 방 만들기] → method cards (360 camera recommended).
   1. Tripod in the room, one photo per spot (big / U rooms: 2 per rectangle).
   2. Plug the camera in (file transfer) → [📂 카메라에서 가져오기] → pick DCIM → groups by time → [집 PC로 보내기] (first time: pick `C:\dev\rp-video`). 집 PC hides people, uploads, makes the rooms; with a video also the mesh.
   3. The laptop worker makes each room in seconds (+ depth check, + door/window suggestions); the card appears on the home screen.
   - Meeting room result: 1.3-3.0 % mean wall error.
3. **Step 1 모양 확인** (card → plan):
   1. Plan + 3D preview with the photo; drag a corner or type a wall length; undo; "직각으로 정리".
   2. **[문·창문 자동 찾기]**: doors/windows suggested from the 360 photo (dashed); wrong ones deleted by tapping the wall.
   3. **[지점 합치기]**: opens with the spots taken within 15 min of the open room (or its import group) ticked; untick any spot to leave it out. Several spots → one room (meeting room automatic: 4.30 x 3.60; CEO office with a column: automatic from the video positions, '대표이사실 (자동 합침 12-24)'; U lounge: each rectangle shows its photo, move/turn by hand, save).
   4. Photo on the 3D preview is off by default ([사진 입히기], [크게 보기]). [다음: 가구 놓기 →].
4. **Furniture** ([+ 새 가구] in the place step, or home [+ 가구 추가]):
   1. **[🌐 360 사진에서 고르기]**: the tripod 360 photo of the item (1.5-2 m away) → drag to look around → box the item roughly → rough size at once → [이 가구로].
   2. Colab: background removal → the outline is cleaned (cables dropped) and the size is measured again from it (tripod height) → TRELLIS.2 → GLB ≤ 2 MB, about 3-7 min.
   3. Alternative: a phone photo + sizes typed in (blank = AI Hub 048 median, last resort).
5. **Step 2 가구 놓기**:
   1. Room size, area, ceiling, doors/windows and every wall length are shown.
   2. Tap a furniture item → placed in the middle; drag (5 cm snap), rotate 15 / 90°, [방에서 치우기] (furniture stays in 내 가구).
   3. Collisions and aisles < 0.9 m in colour; '방에 놓은 가구 n개' lists what is in the room (tap = select); warnings = one summary line, details folded (tap a line = select that item); save the layout.
   4. **[방 안에서 보기]**: stand at a capture point (photo exact), tap the floor or use W A S D / arrows to walk, E Q to go up/down, Shift faster. Rooms with a room mesh (CEO office '대표이사실 (자동 합침 12-24)', meeting room '360 12-24 11:27 지점1/1' from the video flow) walk inside the mesh with no fading, empty by default, [기존 가구 보이기] shows the original furniture; [3DGS로 보기] = the photoreal splats (31 MB download, the camera moves up to the video height where they are sharp). Rooms without a mesh: the photo fades to plain walls away from the capture point; blue rings = capture points.
   5. **[내보내기]**: room only / furniture only / room + layout as GLB (opens in Blender, Windows 3D Viewer); [⤓ 내려받기] = one furniture model.
   6. [완성 보기 →]: no automatic save; with unsaved changes a modal asks first ([취소] / [저장하지 않고 넘어가기], the last saved layout stays). Same when leaving by the step tabs, back or home.
6. **Step 3 완성 보기**: the finished layout without editing tools: 3D, room size, placed furniture grouped (e.g. chair x 8), warnings folded; [← 가구 배치 고치기].
7. **Housekeeping**: home [선택] → tick rooms/furniture → [삭제] → confirm in the modal (names listed). Deleting furniture is only here.

## AI Hub data fusion
- **048 (indoor spaces 3D, office S06, 46 spaces, labels only):**
  - Ceiling-height prior: median 2.845 m (`room_priors.json`). Second scale cue (M2); agreement between the cues sets the confidence shown to the user.
  - Furniture default sizes per category (`data/derived/furniture_dims.json`): only the last resort now (the tripod measurement replaces them), and the depth/width ratio for the one-view depth estimate.
- **35 (large/medium objects 2D-3D):** renders with camera parameters are the ground truth for Q1. One view is generated and the hidden views are scored.

## Evaluation summary (details: docs/eval.md)
- **Q1 furniture 3D** (34 tables/chairs):
  - IoU at the input view 0.848.
  - Mean over unseen views 0.752 (strict 0.725). Target 0.6.
  - 2 generation failures. About 5 min per object on a T4.
- **Q2 room size:**
  - 360 tripod: 1.3-3.0 % mean wall error on the meeting room. The guided tablet capture gave 4.8-13.9 %.
  - Video flow (12/26 final test, camera -> web import -> 집 PC -> web, 13 min): meeting room 4.20 x 3.56 m, 0.6 % mean wall error, ceiling +1.8 %.
  - Large open lounge: built-ins are read as walls (about 0.6x). A depth check (MoGe-2) cuts the main-room error from 35 % to 8 % (3 photos) and leaves the closed room unchanged.
- **Furniture size from the tripod photo**: air purifier (12/22) 42.5 x 25 x 65 cm vs 45 x 24 x 63 (-6 / +4 / +3 %); 12/23 with the silhouette fit (angled items): meeting chair 57 x 63 x 91 vs about 50 x 60 x 90, meeting table 288 x 123 x 81 vs about 300 x 110 x 70 (height includes a water bottle on the table).

## Architecture (free tier only)
- Web: Vite + TS + Three.js on GitHub Pages.
- Queue: Supabase `jobs` table.
- Workers:
  - Laptop: room_layout (HorizonNet, depth check, door/window suggestions) on the RTX 2060.
  - Colab T4: furniture3d (BiRefNet, outline size, TRELLIS.2).
- No tunnels: workers poll the queue, so a dropped worker only leaves jobs pending.

## Licenses / notes
- HorizonNet, BiRefNet and TRELLIS.2 are MIT. Grounding DINO tiny (doors/windows) is Apache-2.0.
- TRELLIS.2's DINOv3 conditioner is under the DINOv3 License (gated).
- MoGe-2 weights are **CC BY-NC-SA 4.0 (non-commercial only)**. They are used in a separate module (`worker/pipelines/depth_check.py`) and must be replaced before any commercial use.
- Photos with people are not uploaded. Walk-through videos are never uploaded (PC to PC by Syncthing, MPL).
- Insta360 MediaSDK (video frames) stays outside the repo, like the camera SDK.

## If something fails during the demo
- A job stays `pending` ("만드는 중" says which worker): start that worker again (worker/README.md).
- A door/window search errors with "need >= 6 up-row photos": the laptop worker runs old code → `git pull`, restart.
- Colab disconnects: re-run all cells. Pending jobs wait, nothing is lost.
- Room shape is wrong: fix it in **1 모양 확인** (move a wall or type its length). This manual fallback is designed into the app.
- Furniture size looks wrong: type the sizes in the 가구 추가 form before [3D 가구 만들기] (typed values are used as they are).
- Live capture fails: use the prepared rooms/furniture (checklist 5).
- Room mesh not made after a video was sent: the room card says "3D 메시 만드는 중" while 집 PC works; nothing happens -> 집 PC: is "영상 작업자 (집 PC)" open and Syncthing running? Close it and click [작업자 켜기]; send again from 사무실 PC (a new send is processed again).
- The page shows an old mesh: Ctrl + Shift + R.
