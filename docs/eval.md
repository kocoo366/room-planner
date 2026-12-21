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

## Q2 Room dimensions (360 camera on a tripod, 1.4 m)

(to be completed 12/22-23)
