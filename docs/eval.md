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
- Same main-room photo (13:03 spot 1): HorizonNet 6.5 x 14.5 m, + depth check (MoGe-2, wall evidence at 1.6-2.4 m) 8.96 x 17.97 m (-7 % / -2 %).
- Full table (all spots, HorizonNet vs + depth check): (pending, Colab scripts/depth_batch.ipynb)
- Merging: within a rectangle the two photos overlap automatically. Placing the rectangles relative to each other needed manual drag/turn in the merge screen. Auto placement was wrong in this space.

Limits:
- One photo sees one convex region.
- Built-ins (benches, counters) and dropped-ceiling edges are read as walls by the layout network. The 12/21 check showed that these walls were only 2.7-3.7 m from the camera, so the error is not caused by distance resolution.
- Rectangles of an open plan are placed by hand.
