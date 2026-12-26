# Evaluation (CLAUDE.md section 6)

## Q1 Furniture 3D (photo -> GLB), AI Hub dataset 35

Setup:
- Objects: C20 table and C21 chair. 35 objects have a VP01 image; 34 are scored. The label of O0624 has no VP01 camera.
- Input: one image, VP01 (front render, 1440 px).
- Pipeline: BiRefNet -> TRELLIS.2 1024_cascade, seed 42, on a Colab T4 (fp16, low-VRAM patches, section 9).
- Scoring: `scripts/eval_furniture.py`.
  1. Yaw, scale and shift are searched at VP01 only.
  2. Silhouettes are rendered at VP01..VP05 with the dataset cameras. The camera convention was verified 12/18.
  3. IoU is computed against the background-removed ground truth.
- Depth shift: the distance to the object cannot be observed from one view, so the main IoU fits one depth shift on the unseen views. The VP01 image is kept fixed and this is a translation only. "Strict" uses no shift.

| category | n ok / n | VP01 (input) | VP02 back | VP03 right | VP04 left | VP05 top | unseen mean | unseen mean (strict) | gen s (mean) |
|---|---|---|---|---|---|---|---|---|---|
| table (C20) | 19 / 20 | 0.836 | 0.773 | 0.723 | 0.678 | 0.835 | 0.755 | 0.739 | 305 |
| chair (C21) | 13 / 14 | 0.866 | 0.798 | 0.699 | 0.699 | 0.841 | 0.748 | 0.704 | 332 |
| all | 32 / 34 | 0.848 | 0.783 | 0.714 | 0.686 | 0.837 | 0.752 | 0.725 | 316 |

- Failures (no GLB): 2 of 34 (5.9%), O0627_S02_C20 and O0388_S02_C21.
- Targets (reference): VP01 >= 0.85 gave 0.848 (just below). Unseen mean >= 0.6 gave 0.752 (0.725 strict), so it is met.
- Unseen side views (VP03/VP04, 0.69-0.71) score lowest. These are the sides the single input photo hides, and the shape there is the model's guess.
- Generation takes about 5 min per object on a free T4 (1024_cascade, including lazy model loads).
- **12/23: the service now runs TRELLIS 512 on the home laptop (Colab 1024 = backup only), so Q1 is re-run at 512 (`generate --local`, worker/README) and reported next to these 1024 numbers. Deferred until after the development tasks (user, 12/23); the script is ready.**
- Per-object values: Drive `room-planner/q1_out/q1.json`. Overlays: `q1_out/sheets/` (green = overlap, red = missed, blue = extra).

## Q2 Room dimensions vs tape / laser

Pipeline (M1 + M2, uncorrected):
1. Panorama: a stitched tablet capture or one 360 photo.
2. HorizonNet (mp3d) computes the layout. The pano is Manhattan-aligned first.
3. Scale comes from the camera height.
4. The 048 ceiling prior is fused by inverse variance. Agreement between the cues sets the confidence.

Wall error = |measured - tape| / tape, mean and max over all walls.

### Small closed room: meeting room 4.2 x 3.6 m, ceiling 2.7 m

| capture | device / height | result (m) | mean wall err | max | ceiling |
|---|---|---|---|---|---|
| room1b, handheld rows (T03, 12/14) | T20, 1.2 m (true) | 5.60 x 3.78 | 18.6 % | 33 % | 1.87 (-31 %) |
| guided capture test 1 (12/18) | T20, 1.5 m | 4.35 x 3.38 | 4.8 % | 6.1 % | 2.94 (+9 %) |
| room1c guided recapture (12/18) | T20, 1.5 m | 3.43 x 3.25 | 13.9 % | - | 2.71 (+0 %) |
| 360 spot 1 (12/21) | X4 Air, tripod 1.4 m | 4.39 x 3.65 | 3.0 % | 4.7 % | 2.75 (+2.0 %) |
| 360 spot 2 | same | 4.34 x 3.60 | 1.8 % | 3.4 % | 2.80 (+3.7 %) |
| 360 spot 3 | same | 4.17 x 3.53 | 1.3 % | 2.0 % | 2.71 (+0.3 %) |
| 360 spots 1-3 merged (stage 3, auto) | same | 4.30 x 3.60 | 1.2 % | 2.4 % | 2.75 (+2 %) |
| video flow, room mesh (12/26 13:34-13:47, final test: camera -> web import -> 집 PC -> web) | X4 Air video + 1 tripod photo 1.4 m | 4.20 x 3.56 | 0.6 % | 1.3 % | 2.75 (+1.8 %) |
| same capture, earlier run (12/25-26 via import_360) | same | 4.29 x 3.62 | 1.0 % | 1.9 % | 2.80 (+3.7 %) |
| earlier run, mesh wall planes only (report) | same | 4.36 x 3.94 | 6.6 % | 9.4 % | 2.82 (+4.4 %) |

Video flow rows (meeting room video 12/24, frames by camera motion). Final test 12/26 (user, real camera): web [카메라에서 가져오기] -> Syncthing -> 집 PC filled people, uploaded (2 min), room 831b9735, mesh done 13 min after sending; walls 4.198 / 3.555 / 4.196 / 3.568 m. Earlier run of the same capture: the room the site shows takes its walls from the tripod photo's 360 layout, placed in the mesh frame by the video SfM (walls 4.28 / 3.60 / 4.28 / 3.61 m); the TSDF mesh gives colour and the furniture. The mesh's own wall planes sit -0.04 / +0.11 / +0.29 / +0.03 m from those walls (split report), so the mesh alone would read the room 4.36 x 3.94 m: still inside the 10 % target, but the layout walls are closer to the tape, which is why they decide the walls (wall moves > 0.5 m are never automatic). The +0.29 m wall was not investigated further. Ceiling: structure 2.80 m, SfM ceiling layer 2.82 m.

Meeting room 2 (12/21, 3 spots, auto merge 3.60 x 4.25 m, ceiling 2.71-2.76) is not in the table: it could not be tape-measured (room in use). The user's estimate: same ceiling as meeting room 1 (2.7 m) and a depth of about 4.25-4.3 m. Consistent, but not a measurement.

- The target (mean wall error <= 10 %) is met by the 360 camera in every shot. The guided tablet capture met it in 1 of 2 captures. The stitched tablet pano is the weak part: per-shot tilt is unknown, the camera moves while turning, and the poles are missing.
- Multi-cue effect (M2), guided tablet test 1:
  - Camera-height cue only: 4.9 % at the true 1.5 m, 10.3 % at a wrong 1.35 m.
  - Camera height + 048 ceiling prior: 4.8 % and 9.0 %.
  - So the prior helps when the height is off. With a tripod the height is known (sigma 0.02), and the prior gets almost no weight.

### Large open U-shaped lounge: main 9.6 x 18.4 m, arms 2.0 m wide, ceiling 2.7 m (handheld laser)

- Capture: 6 photos, 2 per rectangle, from opposite corners, tripod 1.4 m.
- HorizonNet alone:
  - Arms: width 2.5 / 1.8 m (+25 % / -10 %).
  - Main room: 5.2 x 11.4 and 6.0 x 12.1 m (about 0.6x). Built-ins are read as walls: the edge of the window bench, the kitchen counter, and the edge of the dropped ceiling.
- Depth check: `worker/pipelines/depth_check.py` uses MoGe-2 metric points at wall height (1.6-2.4 m), with the scale fixed by the tripod height.
  - A wall moves only outward and only by 0.6 m or more.
  - It moves only when the evidence there beats the evidence at the HorizonNet wall by 1.5x. This keeps glass walls in place.
  - Run on a Colab T4 (`scripts/depth_batch.ipynb`).

| spot | truth (m) | HorizonNet (m) | mean err | + depth check (m) | mean err |
|---|---|---|---|---|---|
| meeting room spot 1 | 4.2 x 3.6 | 4.40 x 3.66 | 3.0 % | 4.39 x 3.65 | 3.0 % |
| meeting room spot 2 | 4.2 x 3.6 | 4.35 x 3.61 | 1.8 % | 4.34 x 3.60 | 1.7 % |
| meeting room spot 3 | 4.2 x 3.6 | 3.54 x 4.18 | 1.3 % | 3.53 x 4.17 | 1.4 % |
| lounge main, 13:03 spot 1 | 9.6 x 18.4 | 6.50 x 14.49 | 26.8 % | 8.88 x 17.30 | 6.7 % |
| lounge main, rect 2 photo 1 | 9.6 x 18.4 | 5.21 x 11.37 | 42.0 % | 9.23 x 17.80 | 3.6 % |
| lounge main, rect 2 photo 2 | 9.6 x 18.4 | 6.03 x 12.12 | 35.7 % | 7.20 x 18.02 | 13.5 % |
| lounge arms, width only (4 photos) | 2.0 | 2.58 / 2.50 / 1.80 / 1.80 | 18.5 % | 2.56 / 2.46 / 1.77 / 1.77 | 18.6 % |

- The depth check leaves the closed room unchanged.
- It fixes the open main room, where built-ins had been read as walls: mean error 35 % -> 8 % over the 3 photos.
- It does not change the arm widths.
- It makes the open ends of the arms longer (10.4 -> 14.7 m, 12.9 -> 17.6 m). There is no wall where an arm opens into the lounge, so both models close it at the far lounge wall.
- Earlier rule versions, and why they were changed:
  - v1 took the meeting table as the floor and doubled the room.
  - v2 allowed small moves and made 2 meeting-room spots worse.
- Merging: within a rectangle the two photos overlap automatically. Placing the rectangles relative to each other needed manual drag/turn in the merge screen. Auto placement was wrong in this space.

Limits:
- One photo sees one convex region.
- Built-ins (benches, counters) and dropped-ceiling edges are read as walls by the layout network. The 12/21 check showed that these walls were only 2.7-3.7 m from the camera, so the error is not caused by distance resolution.
- Rectangles of an open plan are placed by hand.

## Furniture size from a tripod 360 photo (12/22)
- Method: 360 photo with the camera on a 1.4 m tripod, 1.5-2 m in front of the item; the user boxes the item roughly; on Colab the BiRefNet outline is cleaned (thin parts such as a power cable removed) and measured: floor-contact rays (tripod height) give width and distance, the top edge gives height, depth = width x the 048 depth/width ratio of the category (estimate).

| item | truth (cm) | rough box (cm) | outline (cm) | error w / d / h |
|---|---|---|---|---|
| air purifier | 45 x 24 x 63 | 65 x 38 x 63 (box included the cable) | 42.5 x 25 x 65 | -6 % / +4 % / +3 % |

- One item only. Limit: items that touch or overlap others (a table surrounded by chairs, things on top) come out as one blob; the outline check then falls back to the rough box.

## Room mesh: method 1 vs method 3 (12/24, CEO office, branch recon)

Same SfM poses, same TSDF fusion (4 cm voxels, seen >= 3 times); only the depth differs. Measured against the checked auto room outline (2.30 x 7.05 m, ceiling 2.80 m) by `scripts/mesh_compare.py`.

| | method 1: MoGe-2 depth | method 3: depth from the 3DGS (Brush export-depth) |
|---|---|---|
| wall cover (mesh within 10 cm of the wall area) | **66 %** | 41 % |
| wall deviation, median / p90 | **0.09 / 0.31 m** | 0.19 / 0.35 m |
| mesh points > 0.3 m outside the room | **28 %** | 46 % |
| floor spread (sd) | 0.14 m | 0.15 m |
| ceiling | **2.77 m** | 2.91 m |
| GLB | 4.5 MB | 8.7 MB |

Method 1 stays the default. The 3DGS depth came out ~10 % short (semi-transparent splats in front of surfaces) and floaters became mesh (extent 11 x 22 m). The 3DGS used was trained 15k steps at 768 px from a video held at ~2.2 m; it is sharp only near that height.

## Video processing speed: frames by camera motion (12/26, meeting room, branch recon)

Meeting-room walk-through video (12/24, 85 s, 255 sharp frames at 3 fps), one tripod photo (1.4 m), 집 PC (RTX 2060). Before = every frame (mesh every frame); after = `recon/keyframes.py` (parallax after rotation >= 1.5 deg, >= 120 shared ORB features, <= 4 skipped; mesh frames >= 0.12 m apart). Times from 집 PC's video_worker.log.

| step (s) | before | after |
|---|---|---|
| SDK frames | 161 (first run) | 10 (reused) |
| frame selection | - | ~12 |
| cube faces | ~1 | ~7 |
| COLMAP features / matching (pairs) / global mapper | 23 / 67 (54,994) / 64 | 12 / 25 (19,326) / 19 |
| people search | ~400 (255 frames) | ~115 (77 frames) |
| mesh (MoGe depth + TSDF) | 647 (1,280 faces) | 201 (386 faces) |
| empty photo + textures + upload | ~41 | ~45 |
| **total from scratch** | **~1,420 (24 min)** | **~600 (10 min, estimate: this run + SDK 161 s)** |
| total of the actual run | 859 (COLMAP again, rest reused) | **452** (SDK frames reused) |

People search time = total minus the logged steps (not logged by itself).

| frames / quality | before | after |
|---|---|---|
| extracted / kept / registered / mesh / people searched | 255 / 255 / 255 / 255 / 255 | 255 / 129 / 129 / 77 / 77 |
| tripod photo registered / safety fallback | yes / - | yes / not needed |
| scale spread, ceiling | 0.0 %, 2.823 m | 0.0 %, 2.82 m |
| up direction spread, median / max | 0.68 / 1.82 deg | 0.66 / 1.80 deg |
| wall vs mesh offset (4.28 / 3.60 / 4.28 / 3.61 m walls) | -0.05 / 0.12 / 0.32 / 0.06 m | -0.04 / 0.11 / 0.29 / 0.03 m |
| mesh triangles / existing furniture (contents) | 208,301 / 18,437 | 152,265 / 18,834 |
| spacing of kept frames, median / max | 0.08 / 0.12 m | 0.16 / 0.37 m |

Side-by-side images (walls/floor/ceiling texture, 4 inside views, [기존 가구 보이기] views) showed no visible loss; the user checked them. Fewer mesh triangles = less of the corridor outside the glass wall. Calibration note: on white walls adjacent frames share only ~341 ORB matches (median), so a 250 floor kept 217/255 frames; 120 is used.
