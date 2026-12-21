# Room Planner demo (12/23)

**URL:** https://kocoo366.github.io/room-planner/ . The header shows the commit (`v<sha>`), so you can confirm the deployed version.
**Devices:**
- Insta360 X4 Air on a 1.4 m tripod (room capture).
- Laptop/PC: browser for the app, import program, room worker.
- Phone or PC (furniture photos).
- Colab free T4 (furniture 3D, depth check).
- Main devices: laptop + 360 camera, for capture, merge, editing and the demo.
- Tablet (T20): secondary only (viewer, optional guided capture). Decided 12/21.

## Core value
No floor plan and no tape measure: capture the room, photograph the furniture, place it in 3D.

## Scenario (about 10 min)
1. **Room capture (360).**
   1. Put the camera on the 1.4 m tripod in the room and take one photo. In-camera stitching must be ON.
   2. Plug the camera into the PC.
   3. `scripts/import_360.py` finds the DCIM drive, groups the photos by time, uploads them and creates the jobs.
   4. After about 5 s per photo on the local worker, the room appears in **방 편집**.
   - Meeting room result: 1.3-3.0 % mean wall error.
2. **Room editor (M3).**
   1. Show the plan and the 3D shell with the photo projected on the walls.
   2. Drag a corner or type a wall length; use undo.
   3. "직각으로 정리" (square up). Doors and windows. A low-confidence room asks for one wall length.
3. **Several spots (stage 3).** In **방 편집 → 지점 합치기**:
   1. The meeting room's 3 spots are merged automatically into 4.30 x 3.60 m.
   2. U-shaped lounge: each rectangle shows its photo unfolded on the plan. Move or turn a rectangle (or one photo) by hand, then "합쳐서 새 방 저장".
4. **Furniture (M4).**
   1. **가구 등록**: one photo, category, and size. Missing sizes are filled with 048 medians, for example desk 1.40 x 0.82 x 0.74.
   2. The Colab worker runs BiRefNet -> TRELLIS.2 -> a GLB under 2 MB, in about 4-5 min.
5. **Layout (M5).**
   1. **가구 배치**: pick the room and add the furniture.
   2. Drag it (5 cm snap) and rotate it in 15 or 90 degree steps.
   3. Collisions and aisles narrower than 0.9 m are shown in colour.
   4. Save. "방 안에서 보기" walks through the capture spots.

## AI Hub data fusion
- **048 (indoor spaces 3D, office S06, 46 spaces, labels only):**
  - Furniture default sizes per category (`data/derived/furniture_dims.json`).
  - Ceiling-height prior: median 2.845 m (`room_priors.json`). It is used as the second scale cue (M2). Agreement between the cues sets the confidence shown to the user.
- **35 (large/medium objects 2D-3D):** renders with camera parameters are the ground truth for Q1. One view is generated and the hidden views are scored.

## Evaluation summary (details: docs/eval.md)
- **Q1 furniture 3D** (34 tables/chairs):
  - IoU at the input view 0.848.
  - Mean over unseen views 0.752 (strict 0.725). Target 0.6.
  - 2 generation failures. About 5 min per object on a T4.
- **Q2 room size:**
  - 360 tripod: 1.3-3.0 % mean wall error on the meeting room. The guided tablet capture gave 4.8-13.9 %.
  - Large open lounge: built-ins are read as walls (about 0.6x). A depth check (MoGe-2) cuts the main-room error from 35 % to 8 % (3 photos) and leaves the closed room unchanged.

## Architecture (free tier only)
- Web: Vite + TS + Three.js on GitHub Pages.
- Queue: Supabase `jobs` table.
- Workers:
  - Local PC: room_layout with HorizonNet on CPU.
  - Colab T4: furniture3d with TRELLIS.2.
- No tunnels: workers poll the queue, so a dropped worker only leaves jobs pending.

## Licenses / notes
- HorizonNet, BiRefNet and TRELLIS.2 are MIT.
- TRELLIS.2's DINOv3 conditioner is under the DINOv3 License (gated).
- MoGe-2 weights are **CC BY-NC-SA 4.0 (non-commercial only)**. They are used in a separate module (`worker/pipelines/depth_check.py`) and must be replaced before any commercial use.
- Photos with people are not uploaded.

## If something fails during the demo
- A job stays `pending`: the worker is not running. Start it again (worker/README.md, "Start / restart").
- Colab disconnects: re-run all cells. Pending jobs wait, nothing is lost.
- Room shape is wrong: fix it in **방 편집** (move a wall or type its length). This manual fallback is designed into the app.
