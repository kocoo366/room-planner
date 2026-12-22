# CLAUDE.md — Room Planner MVP (AI Hub data project)
Talk to user in Korean. Solo dev, ≤2h/day incl. weekends, Claude usage-capped. Deadline 2026-12-23 (incl. testing). All free (no paid plans/APIs).

## 0. Session rules
1. Start: read last entry of §10 → pick ONE task from §7.
2. Task needs user input → ask the R-item in §8 verbatim, wait. No code first.
3. §3 is FIXED. To change: log reason in §9 + get user OK before coding.
4. End/near usage cap: append to §10 (done/left/next/blocked, 3-5 lines) + commit (`WIP:` if broken).
5. Never load whole AI Hub data (tens of GB). List/sample only; big outputs → file, read summary.
6. New ideas → §11 only, don't build.
7. No secrets in git. web/.env (gitignored), Colab Secrets.
8. Timebox: deadline fixed. Late → cut Could, then Should. Never cut Must; if Must blocked → replan with user.

## 1. Product
Web app. Tablet captures room (360°) → auto room model; photo of furniture → 3D; place furniture in 3D editor. Core value: "no floor plan, no tape measure, just capture".
Device: TABWEE T20 Android tablet (Unisoc T606, 8GB, 8MP, NO ARCore, weak GPU) via browser. Heavy compute on Colab only. (12/21: tablet dropped -> 360 camera + any browser, see section 9.)
Env: Windows 11 Home, `C:\dev`, tools: Claude Code (Python/server) + Antigravity (UI).

## 2. Flow
Room: 360° capture → equirect pano → HorizonNet → multi-cue scale → room.json + texture → user correction.
Furniture: 1 photo + dims (048 defaults) → BiRefNet → TRELLIS.2 → GLB normalize/scale.
Layout: drag/rotate/snap, collision + aisle check → save.
Eval: Q1 furniture 3D (dataset 35), Q2 room dims vs tape → docs/eval.md.

## 3. Architecture (FIXED)
```
web (Vite+TS+Three.js, no React, plain HTML/CSS) @ GitHub Pages
  ① upload to Storage + insert jobs  ④ poll jobs → load result
Supabase free: tables jobs, rooms, furniture, layouts; buckets inputs, outputs; no login, anon key + minimal RLS
  ② worker polls pending (3s)  ③ upload result + update status
Colab free T4: worker.ipynb (setup/secrets/loop cells only) + worker/pipelines/*.py (supabase-py)
```
- No tunnels (ngrok etc.). No HF Spaces / public Spaces (no HF Space eligibility; queue/downtime risk). Colab drop → jobs stay pending, rerun notebook. Keep restart steps in worker/README.md.
- Supabase free limits (DB 0.5GB, files 1GB, egress 5GB/mo, pauses after 7d idle): GLB ≤2MB, texture JPG ≤1MB, delete processed input photos.
- Libs: three GLTFLoader, @supabase/supabase-js v2, supabase-py, trimesh + fast_simplification, OpenCV. Pin versions at T01 (package.json / requirements.txt).

Models (licenses verified):
- BiRefNet (MIT) bg removal
- TRELLIS.2 microsoft/TRELLIS.2-4B (MIT) image→3D. DINOv3 conditioner may be HF-gated (R3). T4 OOM → low-vram mode / res 512.
- HorizonNet (MIT, pretrained) layout, input equirect 1024×512
- Could: MoGe-2 (code MIT, weights CC BY-NC-SA 4.0 since 12/21 -> non-commercial only, see section 9) 3rd scale cue; Gemini Flash free tier (text only)
- BANNED: Hunyuan3D (license excludes Korea), Depth Pro (research only), Pixal3D (unclear license)

Coordinates: meters, Y-up, right-handed (glTF/Three). Floor y=0. Plan coords (x,z), floor polygon CCW from top. 048 (Z-up) → three = (x, z, -y). Furniture GLB: bbox bottom-center at origin, per-axis scale to dims (w=x, d=z, h=y), front = +z. Rotation: y only (`rotation_y_deg`).

Contracts (add fields OK; change/remove → §9):
```sql
create table jobs(id uuid primary key default gen_random_uuid(), type text not null /*ping|furniture3d|room_layout*/,
 status text not null default 'pending' /*pending|running|done|error*/, input_paths text[], params jsonb default '{}',
 result jsonb, error text, created_at timestamptz default now(), updated_at timestamptz default now());
```
- room_layout params `{"capture":"pano|frames","camera_height_m":1.5}` → result room.json:
`{"version":1,"unit":"m","up":"y","floor_polygon":[[0,0],[4.2,0],[4.2,3.1],[0,3.1]],"ceiling_height":2.6,"openings":[{"type":"door","wall_index":0,"offset":1.2,"width":0.9,"height":2.1,"sill":0}],"scale":{"camera_height_m":1.5,"estimates":{"camera_height":1.0,"ceiling_prior_048":0.97},"final_factor":0.985,"confidence":"high|medium|low"},"texture":{"panorama_path":"outputs/<job>/pano.jpg","camera_position":[2.1,1.5,1.6]},"user_corrected":false}`
- furniture3d params `{"name":"책상","category":"desk","dims_m":{"w":1.4,"d":0.7,"h":0.72},"dims_source":"user|prior_048"}` → result `{"version":1,"glb_path":"outputs/<job>/model.glb","thumb_path":"...","dims_m":{...},"tri_count":40000,"gen_seconds":95}`
- layouts.scene `{"version":1,"room_id":"<uuid>","items":[{"furniture_id":"<uuid>","position":[1.2,0,0.8],"rotation_y_deg":90}]}`
- category enum: desk|table|chair|storage|sofa|partition|other

Folders (boundaries strict):
```
web/src/{capture,room,furniture,editor,api,shared}   UI only, no AI code
worker/{worker.ipynb, pipelines/{furniture3d,room_layout,scale}.py, README.md}   AI only, no UI
scripts/{aihub_048_stats,eval_furniture,eval_room}.py   run locally/Colab
data/derived/{furniture_dims,room_priors}.json   small JSON only
docs/{eval,demo}.md
```

## 4. Scope (MoSCoW)
Must:
- M1 auto room: 360° → pano → HorizonNet → room.json
- M2 multi-cue scale: (a) camera height 1.5m (b) est. ceiling height vs 048 ceiling distribution → agreement = confidence; low → ask user to confirm one wall length
- M3 room editor: move vertices, edit dims, add door/window; doubles as manual fallback
- M4 furniture 3D: 1 photo + dims → GLB ≤2MB
- M5 layout editor: drag/rotate/floor snap, wall/furniture collision, aisle <0.9m warning
- M6 048 data: furniture default dims per category, ceiling prior for M2
- Q1 furniture 3D eval, Q2 room dims eval (§6)
Should: S1 texture shell (pano projected on walls/floor/ceiling); S2 048 default dims vs R6 measured.
Could: C1 floor plan PNG; C2 MoGe-2 scale cue; C3 Gemini layout assistant.
Won't: Gaussian splatting/photoreal 3D, AR, dataset 039, login.
AI Hub fusion: 048 (real scanned dims → scale prior, furniture defaults) + 35 (multi-view furniture renders → 3D eval).

## 5. AI Hub data (already on user PC `C:\dev\aihub-data\`; don't re-download). Zip names cp949: `n.encode('cp437').decode('cp949')`.
048 실내 공간 3D 종합 (dims source):
- `048.실내 공간 3D 종합 데이터\01.데이터\1.Training\라벨링데이터\TL{n}.S{xx}.zip` = per-element JSON+OBJ+RVT. Ignore TS*.zip (point clouds).
- S code = space type (matches AI Hub order; S10=Complaint Center). S06 = office (assumed, verify) → TL6.S06.zip 2.1GB (R7). Known: S10 complaint center, S12 farm, S14 memorial, S18 transit, S21 butcher, S25 parking.
- Layout: `S_xx_nn_x_O/S_..._O.json` (PCD_SP_Info.description=space type) + `O_..._O/{grp}/O_{code}/O_{code}_{num}.json|obj|mtl`
- Element: `{"object":{"category_id":"O_303","label":"Desk","bboxMin":[x,y,z],"bboxMax":[x,y,z],"room_name":"Room B103"}}` m, Z-up. size=max-min; w=max(dx,dy), d=min(dx,dy), h=dz.
- Codes: O_101 Floor, 102 Wall, 103 Ceiling, 104 Column, 201 Door, 202 Window, 302 Table, 303 Desk, 306 Storage closet, 401 TV, 404 Fridge, 415 Water purifier, 507 Fire, 601 Other; also Chair, Sofa, Partition, Computer, Copy machine, Lighting.
- Caveats: Door w/d include swing → use height only. Ceiling height = ceiling z − floor z of same room_name.
- Sample medians (6 spaces): Desk 1.43×0.78×0.72 (n95), Table 1.80×0.58×0.75, Chair 0.65×0.61×0.80 (n278), Storage 0.70×0.45×1.31, Sofa 1.59×0.52×0.47, Partition 1.30×0.06×1.21, Door h 2.43.
- Map: Desk→desk, Table→table, Chair→chair, Storage closet→storage, Sofa→sofa, Partition→partition.
35 중대형 객체 2D-3D (eval):
- `35.중대형 객체 2D 이미지-3D 데이터\3.개방데이터\1.데이터\` Training TS.zip 1.38GB, TL.zip 3.8MB; Validation VS.zip 160MB, VL.zip 1.7MB. "Other" (100s GB split) NOT downloaded → no real photos, no FBX.
- Path: `05. 가상공간 촬영 2D 다각도 이미지/S0x.size/Cxx.cat/O{id}_S0x_Cxx/..._VP{nn}.jpg` (renders 1440²).
- Label: dataset.category, dataset.size (group code, not metric), v_images[]: rotation_matrix (3×3 flat), translation_vector, intrinsic (fx=fy≈1247, c=720), some KR/EN captions.
- Counts: C20 table 24, C21 chair 16 (eval targets); C22 24, C23 40.
039 가상 실내 공간: NOT USED.

## 6. Evaluation (Must)
Q1 furniture 3D: C20+C21 up to 40 (min 20, balanced). Input VP01 only → generate mesh → normalize bbox → align (search y-rot + scale maximizing IoU at VP01) → render silhouettes at VP02(back)/03(right)/04(left)/05(top) via projected triangles + cv2.fillPoly (no renderer) → IoU vs bg-removed GT. Verify camera matrix convention at VP01 first, log in §9. Report per-view IoU, per-category mean, gen time, fail rate. Targets (reference): VP01 ≥0.85, unseen mean ≥0.6. Report regardless.
Q2 room dims: 2-3 rooms (R8). Run M1+M2 uncorrected → compare all wall lengths + ceiling height vs tape. Report rel. error mean/max, per scale cue (camera-height-only vs +048) to show multi-cue effect. Target: mean wall error ≤10%.
S2: R6 measured furniture vs 048 medians.
All → docs/eval.md (tables + sample images).

## 7. Tasks (1 session ≤2h, 1 task/session). Dates = targets; if late apply cutlines, don't shift dates. UI→Antigravity, Python→Claude Code.
| # | Date | Task | Req | Done when |
|---|---|---|---|---|
| T01 | 12/10 | Repo skeleton (§3 folders) + Vite/TS/Three + Pages auto-deploy | R1 | T20 opens URL, cube renders |
| T02 | 12/11 | SPIKE TRELLIS.2 on Colab T4 (sample→GLB), log time/VRAM | R2,R3 | result logged; go/no-go |
| T03 | 12/12 | SPIKE pano capture (T20 pano mode or 12 shots→OpenCV stitch→equirect) + HorizonNet | R8 | 1 room polygon + rough error vs tape; go/no-go |
| T04 | 12/13 | Supabase tables/buckets + worker loop + web `ping` roundtrip | R4 | web→Colab→web "done" |
| T05 | 12/14 | Capture/upload UI (room pano/frames; furniture photo+category+dims) → jobs | R5 | both job types created from T20 |
| T06 | 12/15 | furniture3d.py: BiRefNet→TRELLIS.2→normalize/scale→GLB ≤2MB | R6 | real photo → GLB stored |
| T07 | 12/16 | room_layout.py + scale.py: stitch→HorizonNet→room.json; camera-height cue + ceiling prior (temp 2.6m, replaced T10) | — | pano → room.json |
| T08 | 12/17 | Room shell render + editor (M3) + S1 texture if time | — | show/edit/save room.json |
| T09 | 12/18 | Layout editor (M5), save layouts | — | MVP: room capture→furniture→layout on T20 |
| T10 | 12/19 | aihub_048_stats.py → furniture_dims.json, room_priors.json; wire defaults + real ceiling prior | R7 | defaults auto-fill, confidence shown |
| T11 | 12/20 | Q1 eval_furniture.py (Colab) | R9 | eval.md Q1 |
| T12 | 12/21 | FEATURE FREEZE. Q2 2-3 rooms + S2 + T20 integration test, bug list | R8,R10 | eval.md Q2, bug list |
| T13 | 12/22 | Bug fixes, UI copy, worker/README restart steps | — | 0 critical bugs |
| T14 | 12/23 | Rehearsal + docs/demo.md (URL, scenario, data fusion, eval summary) | R10 | done |

**12/21 replan (section 9): T11-T14 replaced by docs/room-planner-upgrade-plan-2026-12-18.md section 14:**
| Date | User | Claude Code | Output |
|---|---|---|---|
| 12/21 | Q1 on Colab; local worker key; tripod 360 shot of meeting room | U0 local room worker -> U1 360 pano + tripod height -> import program B | worker running, meeting-room 360 result, "plug in and done" |
| 12/22 | U-shaped lounge 2-3 spots (previous spot's walls partly visible) | U3 multi-spot upload + manual merge screen (auto merge if time) | U-room plan |
| 12/23 | T20 integration, rehearsal | Q1/Q2 -> docs/eval.md, bug fixes, docs/demo.md; stage 2 lighting if time | eval + demo |
Cut order if late: stage 2 -> auto merge (keep manual) -> Q1 objects 35 -> 20.

Cutlines:
- T02 fail → low-vram/res512 → move worker to Kaggle free GPU (same design) → else replan with user.
- T03 fail → try 1 alternative (multi-photo + MoGe-2 planes) → else replan with user (Must, don't drop).
- MVP not done by 12/18 → drop S1, S2, all Could; Q1 → 20 objects.
- After 12/21 no new features; Q1/Q2 still required.

## 8. User requests (ask right before task)
- R1 (T01): GitHub login, create public repo `room-planner` (or permit), local path (e.g. C:\dev\room-planner), Git installed?
- R2 (T02): open Colab, confirm T4 GPU runtime. User runs cells.
- R3 (T02, ask early 12/10): free HF account (not Space) + accept gated model terms TRELLIS.2 needs (e.g. DINOv3) + read token → Colab Secret `HF_TOKEN`. Never paste token in chat/code.
- R4 (T04): Supabase free project → URL+anon key in web/.env; service_role key ONLY in Colab Secret `SUPABASE_SERVICE_KEY`.
- R5 (T05): test URL on T20 (camera permission, upload); screenshot if fails.
- R6 (T06): 5-10 photos of real office furniture (front, plain bg if possible) + measured w/d/h each. No faces/documents.
- R7 (T10): unzip TL6.S06.zip in place (not TS6); Python 3 installed?
- R8 (T03 by 12/12; T12): 2-3 rooms, 360° at chest height ~1.5m (T20 pano mode or 12 shots @30°, include some floor/ceiling) + tape: all wall lengths, ceiling height, tablet height. Give user concrete capture guide.
- R9 (T11): upload 35 TL.zip + TS.zip (or C20/C21 subset; provide filter script) to Google Drive for Colab.
- R10 (T12,T14): run demo scenario on T20, report issues.
- R11 (only if C3): Gemini API free key (text only).

## 9. Decision log (log BEFORE changing §3)
- 12/09 Supabase job queue instead of tunnel (free, no fixed URL, survives Colab drops)
- 12/09 No HF ZeroGPU / public Spaces
- 12/09 Room = textured shell (L2), no photoreal 3D (T20 perf, simple geometry)
- 12/09 Use 048+35, drop 039 (size; 048 real dims better)
- 12/09 Auto room + eval are Must (core value, credibility)
- 12/09 (T02) TRELLIS.2 on T4: official min 24GB + flash-attn (no sm75). Colab = Py3.13 + CUDA13 → no xformers/torch2.6; use Colab torch + worker/pipelines/attn_shim.py (fake xformers.ops on torch SDPA, CPU-tested vs naive), ckpt dtype bf16→fp16 (T4 no bf16), low_vram=True. Its pipeline.json rembg = briaai/RMBG-2.0 (non-commercial) → patched to ZhengPeng7/BiRefNet (MIT, matches §3). Conditioner facebook/dinov3-vitl16-pretrain-lvd1689m is gated=manual, license "other" (DINOv3 License) → needs Meta approval (R3). Colab free RAM 12.7GB → stock from_pretrained (5×1.3B eager) crashes; use trellis_compat.load_pipeline_lazy (build on GPU on access, free flow models after each stage). FlexGEMM Triton autotune hangs on T4 (>45min in shape decoder) → trellis_compat replaces spconv fwd with chunked im2col+cuBLAS and grid_sample weighted-sum with torch (both CPU-tested vs naive).

- 12/18 (T11) Q1 camera convention VERIFIED (visual hull from VP01..05 GT masks; hull reprojection IoU 0.66-0.96, transposed R -> empty hull): AI Hub 35 v_images rotation_matrix = camera-to-world row-major, Blender camera (looks -Z, up +Y), translation_vector = camera centre, world Z-up, intrinsic_matrix K (f 1247, c 720, 1440 px). Objects roughly bbox-centred at origin but not always (chair O0257 off by 5.6 cm in depth). Depth is unobservable from VP01 -> report main IoU with one fitted depth shift (VP01 image kept fixed, translation only) + strict IoU without it. Generated GLB glTF (Y-up, front +z) -> world (x, -z, y).

- 12/21 UPGRADE (user decision, docs/room-planner-upgrade-plan-2026-12-18.md): implement upgrade stages 0-3 (must), 4 (goal); 3DGS later (moved from Won't to section 11). Deadline 12/23 kept; section 7 T11-T14 replaced by plan section 14 (no 12/21 freeze). Q1/Q2 still Must.
  - D1 worker split (changes section 3): room_layout runs on a local PC worker (worker/local_worker.py, CPU ok; for now this dev PC: AMD 740M, no CUDA), furniture3d + Q1 stay on Colab T4. loop.requeue_stale now requeues only its own job types (two workers).
  - D2/D3 360 input: Insta360 X4 Air on a tripod, one equirect JPG per spot (in-camera stitching ON; .insp = unstitched, not accepted). Uses existing capture=pano path; new param tripod_height_m (measured, log-sigma 0.02 -> 048 ceiling prior is near-zero weight, check only). Tripod height 1.4 m (user).
  - D4 Insta360 SDK kept outside the public repo (C:/dev/_ext/insta360-sdk), path via gitignored config; SDK work after deadline.
  - D5 import program B: camera USB "file transfer" -> program detects new JPGs on a DCIM drive -> groups into room/spots -> upload + job. D6 T20 = viewer if the Insta360 app is too slow there.
  - Contract additions (allowed): room_layout params tripod_height_m, spot list; room.json texture.panoramas[] {path, camera_position}; furniture3d params views[].
- 12/21 MoGe-2 (C2, user OK): weights moved to microsoft/moge-2-vitl-normal and relicensed CC BY-NC-SA 4.0 (non-commercial; code stays MIT) -> section 3 "MoGe-2 (MIT)" no longer true. User decision: use for this non-commercial project only, as a separate swappable module (one file returns wall distances), weights downloaded at run time (never in the repo); replace before any commercial use. Trial first (lounge main room vs laser 9.6 m window glass -> kitchen cabinets), wire in only if it helps.
- 12/21 TABLET DROPPED (user decision): room capture = Insta360 X4 Air on a tripod + PC import; viewing/editing/layout = any browser (demo on a laptop); furniture photos = phone or file upload. T20 no longer required (weak-GPU risk with 6-pano shell, saves 12/23 integration time). Tablet capture code (guided capture, accelerometer) stays as a secondary path; its results stay in eval as comparison. R5/R10 T20 checks become optional.
- 12/21 DEVICE ROLES (user decision, refines "tablet dropped"): MAIN = laptop + Insta360 (capture, import, room processing, spot merge, editing, demo); tablet T20 = SECONDARY (viewer / optional guided capture, no longer a target device for tests or demo).
- 12/22 FEATURES AFTER 12/21 (user decision, deadline 12/23 kept): from UI feedback, build today: automatic doors/windows (worker openings.py, Grounding DINO tiny Apache-2.0, weights at run time; results are suggestions with auto=true, user ones untouched; contract: openings[] items may carry auto/score, room.openings_auto added), walk mode A (tap the floor), export GLB (room / furniture / room + layout). 3DGS = review only. If 12/23 runs short: demo uses the parts that work; docs (eval/demo) still Must.

## 10. Progress log (append: date (Txx) / done / left / next / blocked)
- 12/09 planning: scope, architecture, contracts, eval design fixed; data surveyed. Next: T01 (ask R1). Prep: R3 by 12/10, R8 first room by 12/12.
- 12/09 (T01) DONE: repo github.com/kocoo366/room-planner (public), Pages via Actions → https://kocoo366.github.io/room-planner/ ; T20 shows cube + version (verified by user). Pinned: vite 8.4.2, typescript 7.0.2, three/@types 0.187.0, supabase-js 2.120.0; worker supabase 2.34.1, trimesh 5.2.3, fast_simplification 0.2.0, opencv-headless 5.1.0.95. gh CLI at "C:\Program Files\GitHub CLI\gh.exe" (scopes incl. workflow). Header shows commit sha → use to confirm deploy on T20.
  Left: Actions Node20 deprecation warning (harmless; bump action versions when convenient). Next: T02 (ask R2, R3). Blocked: R3 (HF token in Colab Secret) not yet confirmed.
- 12/09 (T02) DONE → GO. worker/spikes/t02_trellis2.ipynb on Colab T4 (torch 2.14.1+cu130, Py3.13, fp16). R2/R3 done (HF_TOKEN in Colab Secrets, DINOv3 approved). Example image (crown):
  512: gen 101s (≈45s = lazy model loads), peak VRAM 4.8GB, RAM 7.0GB, GLB 38.7k faces 2.15MB, no NaN. 1024_cascade: gen 311s, VRAM 7.3GB, RAM 8.2GB, GLB 38.4k faces 2.28MB.
  User visual check: 512 loses small parts (gems merged) + worse color/texture → tentative default 1024_cascade, 512 = fast option; confirm at T06 on real furniture (thin chair/desk legs).
  Left: GLB >2MB → T06 tune texture size/webp quality or decimation. Colab install = 32 min/session (CuMesh 17m, o-voxel 8m, FlexGEMM 7m) → DONE: worker/colab_ext_cache.py saved to Drive MyDrive/room-planner/trellis_ext.tar.gz (56MB, py3.13.16 + torch 2.14.1+cu130); restore() refuses on version change → rebuild once + save. Model reload 11s each per stage (consider keeping models if VRAM allows). Next: T03 (ask R8). Blocked: none.

- 12/14 (T03) IN PROGRESS. room1 = small meeting room 4.80×4.30 (walls 1,3 / 2,4), ceiling 2.70, glass door wall4 w0.9 h2.7; camera height: use 1.5 (user decision; measured ~1.2). Photos in captures/room1/{up 13, down 15, pano 2} + tape.json (gitignored). Local .venv (Py3.12, opencv 5.1, torch 2.15 cpu); HorizonNet cloned to C:\dev\_ext\HorizonNet + ckpt mp3d/panos2d3d (HF).
  Stitch OK: worker/spikes/t03_stitch.py (feature matching fails on white walls/tile ceiling → protocol prior: fixed pitch/row, per-pair NCC yaw, loop closure picks focal ≈2700px full-res, row offset by intensity NCC). Equirect covers polar 39..141° only (±51°).
  HorizonNet mp3d: FAIL (walls 8.7×14.5, ceiling 3.8). Cause: near wall's ceiling/floor lines outside ±51° (camera ~1m from wall1, beside table) + floor line hidden by table → follows table top.
  Next: recapture room1 with better protocol (stand ≥1.5m from every wall; rows at ±30-35° tilt, 2 rows; optional 3rd row level), rerun. panos2d3d ckpt load blocked (torch weights_only) → needs user OK or safe_globals. Behind schedule (T03 target 12/12).
- 12/14 (T03) room1b recapture (beside table long side, nearest wall ~1.3m, up 15 / down 14, ~30° tilt). Stitch clean (corners/TV/door continuous). HorizonNet mp3d --force_cuboid, floor @1.5m: 5.09×7.42, ceiling 2.38 (true 4.30×4.80, 2.70 → +18%/+55%/-12%); nearest wall 1.30 = tape ✓. @1.2m: 4.07×5.94. Ceiling-based dims disagree (6.8×10.2) → vertical angles wrong: stitcher picked up pitch 15° (user tilted ~30°); loop closure barely constrains pitch. Floor line partly = table top.
  Camera height for eval = 1.2 (user 12/14; tape.json updated); app default stays 1.5.
  Tried per-shot pitch/roll from vertical VP (LSD+RANSAC; synthetic test exact) → real photos only 4-8 vertical segments/shot, estimates −45..+55° → reverted. Shots with enough lines say up ≈13°, down ≈−21° → grid choice (15/−25) was roughly right; pitch was NOT the main error.
  Result @true cam 1.2: walls 4.07 (−5%) / 5.94 (+24%) → mean 14.6%; ceiling 1.90 (−30%). HorizonNet ceiling/camera ratio 1.59 vs true 2.25 → floor boundary sits too high (table/chairs hide floor; long axis = table axis). Camera-height cue vs ceiling prior would disagree → M2 confidence "low" → ask one wall length (designed fallback).
- 12/14 (T03) DONE → GO (user decision, option A). Pipeline works end-to-end (photos → stitched equirect → HorizonNet cuboid → dims); accuracy 14.6% mean wall error on room1b (target 10%) → improve in T07 (floor occlusion handling, ceiling+floor joint fit, M2 confidence + one-wall-length prompt, M3 manual edit as fallback). Capture protocol for T05 UI: portrait, chest height, 2 rows (up ~15-30°, down ~20-30°), ~14 shots/row half overlap, clockwise, stand away from walls.
  Left: rooms 2-3 for Q2 (R8, by T12); panos2d3d ckpt (weights_only block) optional. Next: T04 (ask R4). 2 days behind → apply cutlines if MVP slips past 12/18.

- 12/14 (T04) DONE: T20 ping roundtrip web→Supabase→Colab→web = 4.4s (verified by user). Supabase project (Seoul, free): SQL in supabase/001_init (tables, RLS, buckets inputs private/outputs public-read, claim_job), 002_grants (new projects don't auto-grant tables to anon/service_role → explicit grants), 003_claim_types (claim_job(p_types): worker claims only types it has handlers for; others stay pending). Keys: web/.env + GitHub repo variables VITE_SUPABASE_URL / VITE_SUPABASE_ANON_KEY (publishable key, sb_publishable_); Colab Secrets SUPABASE_URL, SUPABASE_SERVICE_KEY. Worker: worker/loop.py (register(type, fn), requeue running on start) + worker.ipynb (3 cells) + README restart steps. Web: web/src/api/client.ts (createJob, waitForJob, outputUrl) + header ping button.
  Left: test file inputs/test/t.jpg in storage (delete anytime). Next: T05 (ask R5). Still ~2 days behind.

- 12/14 (T05) DONE: verified on T20 (R5): camera capture (input capture=environment) + gallery multi-select; room_layout job (29 photos, rows up15/down14, camera_height 1.2, capture=frames) and furniture3d job created, both pending (handlers at T06/T07). Web: tabs 방 촬영/가구 등록/3D 보기; photos shrunk on-device to long side 1600 JPEG 0.85 (~300KB) before upload; paths inputs/<uuid>/{up,down}/NN.jpg | pano.jpg | photo.jpg; room params add `rows` {up,down}; furniture dims blank → 048 sample medians (web/src/shared/furniture-defaults.ts, TEMP until T10), dims_source user only if all 3 given. Optional 2:1 pano upload (capture=pano).
  Note: done by Claude Code (not Antigravity) at user request. Browser check skipped (Chrome extension not connected). The room_layout job cbfa5b57… = room1b test input for T07.
  Next: T06 (ask R6). Still ~2 days behind.

- 12/14 (T06) DONE: real photo (회의 의자, T20) → GLB stored + furniture row. 1024_cascade gen 207s (total 222s), 28.7k tris, tex 1024 webp, 1.22 MB (first GLB_STEP (30k,1024) fits ≤2MB). Front = +z verified from colored projections (FRONT_FIX_DEG=0); y-up OK; thin parts (5-star base, armrests, headrest) kept. Code: worker/pipelines/{trellis_setup (cache restore/build, model dl + BiRefNet/fp16 patch, lazy load), furniture3d (preprocess → run → to_glb → normalize per-axis to dims, bottom-center origin, 90° turn if w/d footprint swapped → upload model.glb + thumb.png (BiRefNet cut, black bg) → furniture insert → delete input)}; worker.ipynb cell 3 FURNITURE flag; loop retries failed jobs of handled types once on start.
  Fixes: BiRefNet remote code now loads fp16 → run it fp32 (rembg.model.float()). Colab runtime moved to Py 3.13.18 → Drive ext cache rebuilt (39 min) and re-saved; expect this again when Colab updates Python/torch.
  Left: R6 more furniture (5-10, measured dims) for thin desk legs + S2 — user uploads via 가구 등록 tab anytime. Next: T07 (room_layout.py + scale.py; test input = room1b job cbfa5b57…).

- 12/17 (T07) DONE: room_layout on Colab: job cc0f87f1 (29 photos) -> room.json + rooms row in 74s (stitch 44s). Code: worker/pipelines/{stitch (from t03 spike), horizon (HorizonNet mp3d, pinned commit, ckpt from HF, own inference w/o inference.py; distutils shim), scale (cues camera_height + ceiling prior temp 2.6, |ln ratio| <=0.05 high, <=0.12 medium else low -> final = camera cue only), room_layout (ceiling corners -> plan, wall 0 = wall the first shot faced, CCW = positive shoelace in (x,z) like the contract example, cam at pano centre, pano.jpg <=1MB + layout.jpg debug)}; notebook cell 3b; scripts/eval_room.py (local Q2). Synthetic room test exact.
  Accuracy (room1b, local, cam 1.2): walls 5.60/3.78/5.54/3.76 vs 4.8/4.3 -> mean 14.2%, ceiling 1.87 (-31%); cuboid fit puts corners >180 deg apart (camera outside) -> new flag layout_consistent=false forces confidence low. Root cause = stitch: per-shot pitch/roll unknown (one pitch per row, 5 deg grid), handheld turn moves the camera (parallax), poles empty. Tried: filling empty poles, general (non-cuboid) layout -> worse, not kept.
  Colab run was much worse than local on the same photos (up-row NCC 0.18 vs 0.49; TV/door doubled): local test with app-like 1600px shrink is fine -> gallery order from Android picker lastModified scrambled the row. Fixed: web sorts by timestamped file name (IMG_yyyymmdd_hhmmss). Re-upload from T20 to verify.
  T20 has an accelerometer (auto-rotate works) -> idea in section 11.
  Next: T08 (room shell + editor M3; low confidence -> ask one wall length). Behind: MVP cutline 12/18 -> S1/S2/Could likely dropped.

- 12/17 (T08) code done, T20 check pending: tab 방 편집 = web/src/room/{model.ts (room.json types + pure edits: scale whole room by one measured wall -> scale.user_wall, set one wall length keeping right angles, move/split/remove vertex, doors/windows, finalize = contract orientation + user_corrected), shell.ts (floor + walls with opening holes; reused by T09), editor.ts (SVG plan drag w/ 5cm grid + axis snap, side panel, 3D preview on-demand render, undo, save to rooms, "새 방 직접 그리기" manual fallback)}, api/rooms.ts. Model functions tested with node (13 checks). Browser check skipped (Chrome extension not connected). S1 texture not done (cutline).
  T07 follow-up: 2nd T20 capture (camera, 13/12 shots) tilted ~35 deg -> rows didn't overlap (down_offset_ncc -1) -> garbage 2.0x2.2 m; now flagged (down_aligned false -> confidence low) and capture hint says ~20 deg, max 30.

- 12/17 (T08) DONE (show/edit/save works on T20, user). UX fixes: editor fills screen (no page scroll), height box on top, wall menu at top right, 3D toggle; sensor check button in 3D tab. User: overall usability still poor -> collect + fix later (T13), not now.
  Next: T09 (layout editor M5) = MVP. Then candidate: guided auto-capture (section 11).

- 12/17 (T09) code done, T20 check pending: tab 가구 배치 (was 3D 보기; T01 cube removed, ping/sensor under 도구) = web/src/editor/{geom.ts (footprints, inside-room, SAT overlap, gaps; aisle <0.9 m warning, gaps <5 cm = placed against, chairs excluded from aisle; 8 node checks), layout.ts (room + layout pickers, catalog of finished furniture, GLB via GLTFLoader with placeholder box, drag on floor plane with 5 cm snap, rotate 15/90, remove, warnings list + footprint colors, top view, save layouts.scene insert/update)}, api/layouts.ts.

- 12/17 (T09) DONE = MVP done (before 12/18 cutline -> S1/S2 stay): T20 add chair, drag, save layout OK (user). Chair looked odd: GLB metallic ~0.88 (TRELLIS texture) renders dark without env map -> web forces metalness 0 on load (worker unchanged). User: usability issues to be collected and fixed later.
  Next: T10 (048 stats, ask R7) or guided auto-capture (section 11) -> user decides.

- 12/17 (T10) DONE: scripts/aihub_048_stats.py on TL6.S06 (unzipped by user; 46 office spaces, 5587 label JSONs, labels only) -> data/derived/furniture_dims.json (median m: desk 1.40x0.82x0.74 n55, table 1.23x0.49x0.70 n237, chair 0.65x0.63x0.92 n986, storage 0.68x0.40x0.65 n86, sofa 1.56x0.87x0.74 n49, partition 0.83x0.05x1.30 n7; filters: plausible single-piece widths, merged desk clusters dropped (180), partitions only near-axis-aligned d<=0.15 since rotated bbox inflates d) + room_priors.json (ceiling median 2.845, p10 2.50, p90 3.50, std_log 0.127, 52 rooms; door h 2.21). Web defaults read the JSON (+ note "048 n개 중간값"); worker scale: inverse-variance cue fusion (camera sigma 0.07, prior 0.127), confidence high <=0.5 sigma, medium <=1 sigma.
  Note: 048 office ceilings vary a lot (+-13%) -> ceiling cue is weak; one-wall-length prompt stays the main fix. Chair GLB: left back support modeled as a cylinder (single-photo guess of unseen side; Q1 will quantify). Next: guided auto-capture (user decided to do it) then T11 (R9).

- 12/17 (guided auto-capture, from section 11; user go) code done, T20 test pending: web/src/capture/auto.ts = full-screen live camera (getUserMedia) + accelerometer tilt guide (targets up +20 / down -20, tol 7 deg, roll 6) + turn tracking from a 96-px preview column-edge profile (NCC, sub-px; HFOV 44 assumed) -> auto shot every ~22 deg when still (preview still, or accelerometer jitter low on blank walls); ImageCapture.takePhoto (4 s timeout, sideways result -> preview frames from then on); manual "지금 찍기"; row ends at 360+11 deg. params.guided + params.shots {up,down: [{pitch, roll, yaw, source}]}.
  Worker stitch: rot(yaw, pitch, roll); guided = per-shot measured pitch/roll, search shared pitch offset (-4..4), roll sign (once, by NCC) and focal (aspect-scaled grid, frames 9:16 ok); expected yaw steps = 0.5 tracking + 0.5 even split, window +-12 deg; aliased matches (|step - expected| > 7 deg or NCC < 0.35) replaced before loop closure. Synthetic test (room1b pano re-shot with pitch sd 4, roll sd 3, uneven yaw, noisy meta): pano NCC vs truth 0.77 guided vs 0.25 unguided; recovers roll sign, focal 3000, offset -2. Unguided path unchanged (room1b eval identical).

- 12/18 CORRECTION (user): room1/room1b true size is 4.2 x 3.6 m (walls 1,3 = 4.2; 2,4 = 3.6), not 4.8 x 4.3; ceiling 2.7 ok. tape.json fixed. Re-eval room1b (unguided, local): walls 5.60/3.78/5.54/3.76 -> mean 18.6%, max 33% (earlier 14.2% figures used the wrong tape). Added room shape option (rect = cuboid / free = general layout for L/U rooms). Next: re-capture room1b with guided capture + a large U-shaped room (Q2, R8).

- 12/18 guided capture T20 test 1 (room1b, 14+11 photos via takePhoto): pano much cleaner (continuous walls/ceiling line), down rows joined (ncc 0.77); measured pitch up 15..25, down -17..-27 (varies per shot -> worth recording). But room 4.93x2.39 (layout_consistent false). ROOT CAUSE of bad layouts since T03: HorizonNet post-processing (gen_ww) votes walls as constant x or y -> needs a Manhattan-aligned pano (its preprocess.py); ours start at the first shot. Fix: horizon.infer estimates the dominant wall angle from the ceiling boundary (circular mean of 4*angle), rolls the pano, infers, maps corners back; build_room rotates the plan axis-aligned (texture.pano_forward follows). Same pano now: corners on the real corners, consistent, 3.51x2.73, ceiling 2.38 -> shape ok, scale ~-18% (ceiling/camera ratio says camera was ~1.36 m, entered 1.2) -> ask user to measure real height. One-wall fix would give ~5% mean.
  Capture fixes: yaw counted from the first shot; row ends on loop closure (first view seen again after 250 deg) since tracking under-counts (~315 per turn); speed warning only >~50 deg/s; stitcher rescales tracked yaw steps. Room inputs kept (KEEP_INPUTS) during eval for local re-runs.

- 12/18 guided test 1 re-run with real tablet height 1.5 m (user; same pano, local): walls 4.35/3.38/4.35/3.38 vs 4.2/3.6 -> mean 4.8%, max 6.1% (Q2 target <=10% met for room1b); ceiling 2.94 (+9%); confidence high. Cue check: camera-only 4.9% vs fused 4.8% (at a wrong 1.35 m: 10.3% vs 9.0%) -> the 048 ceiling cue helps a little when the height is off. Capture guide/app should state the real holding height (~1.5 m at chest) -> default 1.5 is right. Next: U-shaped room (shape free) + room1b recapture to confirm on Colab.

- 12/18 room2 (large U lounge, guided job cc60cbb0, shape uploaded as rect by mistake -> re-run local as free): truth main 9.6x18.4 + two 2 m wide arms to 17.4 total, ceiling 2.7, camera near centre. Auto free: 6 corners but ~rect 7.5-7.7 x 17.3 (long -6%, short -20..22%, window side wall distance 4.25 vs 5.7 = bulkhead/exposed ceiling read as wall line), arms not modeled (hidden from centre), ceiling 2.91 (+8%). Rect upload was 7.7x4.2 (corners bunched, low). Next: build U in room editor from auto result (M3 fallback), Q2 = auto vs tape + after edit.

- 12/18 editor: squareUp button ("직각으로 정리"), wall resize keeps right angles, vertex X/Y inputs + prev/next. User: building the U room by hand (split + 8 coordinates) is too tedious = hand-drawing a floor plan, against the core value. Decision proposed: stop hand-building room2; Q2 uses its auto result as a documented limitation (single pano, rect-ish rooms only); MVP scope = single roughly rectangular rooms. Next: T11 (Q1, R9).

- 12/18 (T11) prep: user OK on direction (stop U-room hand-build; revisit complex rooms after overall review - user says it is important, not optional). Q1 subset extracted locally (no full unzip): C:\dev\aihub-data\35_q1_subset/{C20,C21}/<obj>/{VP01..05.jpg,label.json} from TS+TL+VS (views split across train/val; some VPs only in undownloaded "Other"). 40 objects, 35 with VP01 (C20 21, C21 14) -> eval set; zip 35_q1_subset.zip ~15MB for Drive (R9). Next: scripts/eval_furniture.py (verify camera convention at VP01 first), run on Colab.

- 12/18 (T11) code done, Colab run pending: scripts/eval_furniture.py (check = convention test; generate = VP01 -> TRELLIS.2 1024_cascade seed 42 -> Drive q1_out/<obj>.glb + gen.json, resumable; score = yaw/scale/shift search at VP01 on 5k-face mesh @360 px, IoU @720 px for VP01..05 by per-triangle fillConvexPoly (cv2.fillPoly is even-odd), q1.json/q1.md/sheets overlays) + scripts/eval_furniture.ipynb. Local tests: hull mesh disturbed (yaw 40, scale) -> yaw recovered, unseen mean 0.87 (strict 0.76); wrong chair (T06 GLB) -> VP01 0.53 / unseen 0.48 -> metric discriminates. Next: user uploads 35_q1_subset.zip to Drive MyDrive/room-planner/, runs notebook (~2 h), then eval.md Q1.

- 12/18 room1c (guided recapture of room1, T20, CPU worker, job 5c039902; photos via room_layout.export_inputs -> captures/room1c): Colab = local: 3.43x3.25 (mean wall err 13.9%), ceiling 2.71 (ok), conf high. Pano looks clean, corners plausible. Down row: 10 shots, gaps 40-50 deg -> no overlap (down ncc 0) -> placed by sensors only. Up row picks grid edges (focal 2700, pitch offset -4). Experiments (one sample, not conclusive): fixed offset 0 -> 10.2-11.1% for f 2500-2900, f 3100 -> 29%; wider grid -> 18.8%. => vertical geometry (pitch offset / focal) weakly determined; results vary 5-14% between captures. Fix now: capture blocks turning more than 32 deg past the last shot ("go back"). Next: more captures before changing the stitcher (consider trusting sensor pitch, offset 0); eval_room reads params.json guided meta.

- 12/18 S1 texture shell (code done, T20 check pending): shell.ts pano ShaderMaterial projects the equirect pano from texture.camera_position (lon = atan2(dx, -dz) - atan2(fwd.x, -fwd.z), v = 0.5 + lat/pi, uncovered poles -> flat colour) onto floor, walls and a new ceiling; surfaces seen from outside the room are discarded (dollhouse view). Room editor + layout editor load the pano (cached) with an on/off button. Check: projected corners of room1c land on the HorizonNet corner pixels exactly. Editing walls without moving the capture point keeps projecting from it (expected drift).

- 12/18 S1 T20/laptop check (room1c, room2): projection geometrically right (walls, AC, kitchen, door in place) but outside (dollhouse) view smears off-wall objects (table, chairs, sofa) onto floor/walls = inherent to a single pano on a box. Bug fixed: dark objects (TV screen, chair legs) were replaced by the pole fallback colour -> fallback only near the poles. Added layout editor "방 안에서 보기" (camera at the capture point, look around, fov 75) where the pano looks undistorted.

- 12/18 UI restyle (user request, outside plan; CSS-only, low risk before freeze): dark Apple-like look via apple-design skill principles. style.css rewritten with tokens (iOS dark surfaces #000/#1c1c1e/#2c2c2e, systemBlue #0a84ff, green/orange/red/yellow), system font + negative tracking on large text, segmented tab control, 44 px buttons with press feedback (scale 0.97), filled inputs with focus ring, grouped cards, no backdrop blur (weak GPU), reduced-motion/contrast media queries; 3D viewer/plan colours aligned. Gotcha: SVG plan is in metres -> inherited px letter-spacing/stroke widths explode -> reset on .plan. Checked with headless Chrome screenshots of all 4 tabs.

- 12/21 (U0/U1) DONE: local room worker on this PC (CPU, ~5 s per 360 room; ping roundtrip ok); scripts/import_360.py ("plug in and done": DCIM drive auto-detect, time grouping 10 min, originals -> captures/360/<tag>/, 4096 px upload, room_layout job with tripod_height_m). X4 Air DCIM layout: DCIM/Camera01/IMG_YYYYMMDD_HHMMSS_00_NNN.{jpg|insp} (~13 MB, 2:1). First 360 test, meeting room 4.2x3.6 (ceiling 2.7), tripod 1.4 m, 3 spots: mean wall error 3.0 / 1.8 / 1.3 % (max 4.7 %), ceiling +2.0 / +3.7 / +0.3 % vs tablet 4.8-14 %. A desk test shot with a person (002) was skipped (privacy). Next: U3 multi-spot merge (these 3 spots = known-answer test), Q1 running on Colab.

- 12/21 (U3) code done: web/src/room/merge.ts (spot pose = 90-deg turns guessed from pano_forward headings + 2D shift by voting coinciding walls with the same interior side, penalising walls that cross floor another spot saw open, least-squares refine; union on a 5 cm grid with walls measured by several spots averaged; texture.panoramas[] {path, camera_position, pano_forward}, merged_from) + merge-ui.ts ("지점 합치기" in room editor: auto align, drag + snap, 90-deg turn, save as new room). Shell shader takes up to 4 panos (nearest camera on the interior side; interior from polygon orientation, floor/ceiling fixed). Layout editor inside view walks through spots. Tests: meeting room 3 spots -> 4.30 x 3.60 (true 4.2 x 3.6); synthetic U (wing spot seeing part of the main room) -> correct; wing-only polygon can still mis-snap -> manual. Worker stores params.group as room.capture_group.

- 12/21 U3 lounge test (4 spots, shape free, import_360 --shape): per-spot HorizonNet poor in this open space with mixed exposed/flat ceilings: main-room spot 6.5 x 14.5 vs 9.6 x 18.4; corridor spots 2.7 / 1.8 m wide vs 2.0. Camera headings not kept (44, -3, 6, -37 deg) -> 90-deg turn guess ambiguous; auto merge not U-like even after squaring spot outlines (added). Multi-pano shell: one photo per wall, one photo for floor/ceiling in convex rooms (no seams through furniture). Q1 on Colab 17/35 when disconnected (resumable).

- 12/21 U3 photo-based spot alignment (user: judge from the photos, no capture rules): worker/pipelines/spot_align.py = each pano -> top-down metric floor + ceiling images (tripod height, layout ceiling) -> per quarter turn masked NCC over all shifts (FFT) -> turn + shift; trusted only if score >= 0.45 and margin over 2nd turn >= 1.25 (SIFT tried first: too few matches). Runs as room_layout job with params.mode=spot_align (jobs.type check allows 3 types; no SQL change). Merge UI asks it on open/auto, confident spots use the photo pose, others wall voting. Tests: meeting room 1<->2 ok (= wall result within 10 cm), lounge 1<->2 ok (exposed-ceiling strip + ACs coincide in overlay); corridor spots (plain white) not decided -> wall voting/manual; wrong pairs all rejected by the thresholds.

- 12/21 U3 fixes (user review of lounge spot 2): (1) sawtooth on the right = two corners nearly in line with the camera came out of HorizonNet in swapped order -> fix_corner_order (worker) / fixCornerOrder (web, for stored rooms) swaps a neighbour pair when that makes the walls axis-aligned; (2) the long protrusion of spot 2 = corridor where spot 3 stands (width 2.68 vs 2.70): autoAlign now tries all 4 quarter turns (headings unreliable), best-matching spot first, intrusion weight 1.5 -> 1.0 -> spot 3 lands in the protrusion; meeting room unchanged; (3) merge preview (white dashed) was drawn without undoing mergeSpots min-0 shift -> fixed. Spot 4 (narrow corridor) placement unverified.

- 12/21 correction (user): lounge spot 2 right side is ONE flat wall (user fixed the room: x 16.74, z 5.65..13.2); my staircase reading was wrong. HorizonNet ceiling AND floor boundaries both follow the flat wall; the false notch (corners at x 14.5) came from its corner-peak post-processing (gen_ww). Fix: horizon.infer(return_boundary) + room_layout.prune_false_corners (general layouts): drop runs of 1-3 corners (closing with one right-angle corner) while the polygon fits the ceiling boundary better (ray depth vs boundary depth, mean clipped |log| error). Spot 2 re-run: right wall 16.78 flat, bottom 12.80 (user 13.2); small 0.9 m step at the top-left also removed (user kept it). Other lounge/meeting spots unchanged. User asked whether manual merges teach the system: no automatic learning; saved corrections/merges are used as answer keys to fix rules and for Q2.

- 12/21 new U-room capture rule (user, agreed): treat the U room as 3 rectangles, shoot rectangle by rectangle, 2 photos each from opposite corners (>= 1 m off the walls; narrow arms: centre line, 1.5-2 m from the ends), shape rect. import_360 --per-rect 2 -> label "사각형r", group.rect; autoAlign matches a spot against its rectangle partner first; mergeSpots weights each wall by 1/distance^2 from the spot that measured it (far walls near the horizon are unreliable). Check found: lounge main-room spot sees ~6.5 m width in BOTH ceiling and floor boundaries (true 9.6) -> built-ins (window bench / counter) read as walls; re-shooting will not fix that part. Merge UI: late photo result no longer overwrites manual moves (the "jump"). Q2 truth for the lounge = user approximation 12/18 (main 9.6 x 18.4, arms 2 m, total 17.4, ceiling 2.7).

- 12/21 lounge re-shoot by rectangles (6 photos, order arm A, main, arm B; import --per-rect 2): rect results arm A 2.57x8.08 / 2.47x12.84 (width +25-28% vs 2.0; length 8.1 vs ~7.8 approx, 2nd leaks out the open end), main 5.21x11.37 / 6.03x12.12 (both ~0.6x of the approx 9.6x18.4, ceilings 2.77/2.63), arm B 1.80x8.72 / 1.80x10.95 (width -10%). Within-rectangle pairs: arms overlap well; main pair was turned 90 deg by wall voting -> partner turn now chosen by outline overlap (IoU). Between rectangles auto placement still wrong (arm B laid across) -> merge UI drags/turns a whole rectangle (both photos) together for manual placement.

- 12/21 lounge main room truth 9.6 x 18.4 = handheld laser (user) -> auto main-room size ~0.6x is a real error (open: far walls compressed? to investigate). Merge UI (user: could not tell rectangles apart or their facing): list grouped by rectangle ("사각형 r", spots r-1/r-2, one colour per rectangle, rectangle 1 = fixed reference), each rectangle shows its 360 photo unfolded on its plan (web/src/room/spot-photo.ts: floor from above inside, walls folded outward in a 1.6 m band) so windows/doors show which side is which; chosen rectangle opaque, others faint.

- 12/21 user saved the U lounge merge (room f2803d67, 6 spots, manual placement = answer key). Bug: textured shell took max 4 panos -> photos 5-6 (arm B) missing, its walls painted from far cameras ("room photo looks strange") -> MAX_PANOS 8, shader samplers generated. Arm B photos disagree in length (8.72 vs 10.95: the open end into the lounge is read at different depths).

- 12/21 MoGe-2 trial (CPU, ~22 s per 640 px view, 8 views per pano; local worker stopped meanwhile: RAM commit nearly full because of 2 qemu VMs ~11 GB not ours): lounge main-room photo 006, points rescaled by tripod height (MoGe floor 1.421 m vs 1.4 -> its own metric scale is ~2% off). Wall evidence at 1.6-2.4 m height: window wall 5.15 m + kitchen wall 3.85-4.35 m -> width ~9.2 m vs laser 9.6 (-4%); length ~18.2 vs 18.4 (-1%). HorizonNet same photo 6.5 x 14.5 (bench edge / counter read as walls). MoGe sees past built-ins -> promising as per-wall distance correction.

- 12/21 depth_check Colab batch v1 (13 spots): meeting room broke (8.7 x 7.4) because the floor-scale step took the meeting table (0.7 m below camera) as the floor -> scale x2. Fixed: floor = horizontal layer closest to the tripod height in the model's own metric units (MoGe within 3 % on all photos), else keep model scale; walls move only >= 0.3 m; search up to 6 m (8 m pushed an arm's open end into the lounge). Cached-point check: meeting 4.40 x 3.66 kept, main room 2-1 5.22 x 11.37 -> 9.08 x 17.45 (truth 9.6 x 18.4), arm B 1.80 x 10.95 -> 1.87 x 12.72 (open end still too long). Needs Colab re-run for the full table.

- 12/21 depth_check Colab batch v2 (rules: floor layer, >= 0.3 m, 6 m): lounge main room fixed (13:03 spot 1 8.88 x 17.82, 2-1 17.75 x 9.23, 2-2 7.2 x 18.02 vs 9.6 x 18.4) but meeting room spots 2/3 got worse (4.34 x 3.27, 4.06 x 4.17: 0.34 m inward / 0.52 m outward moves), arm open ends longer (up to 17.6). Rule v3: walls move only outward, >= 0.6 m, and only when the outer wall evidence beats the evidence at the current wall by 1.5x (meeting room glass wall: the corridor behind it must not win). Cached check: meeting 4.39 x 3.65 (unchanged), main 2-1 17.55 x 9.08. Tablet dropped (section 9).

- 12/21 evening: home laptop (RTX 2060) = room worker now (worker/setup_local.ps1 one-shot setup; GPU, DEPTH_CHECK=1; ping 2.7 s); office PC worker stopped. Depth check was applied to 8 of today's rooms, then REVERTED on user report of broken photos (cause was actually the merged room, not depth); corrected outlines kept in room.depth_check_off. Merged-room photos: outside view = one photo per captured rectangle (rect stored per pano), inside view = that spot's photo only. Merge: trimSeenThrough cuts a spot's outline at another rectangle's wall it was seen through (kept); tried clipEntering (cut an arm where it looks into the lounge, also in alignment scoring) -> broke good manual merges, reverted. Auto merge of the U lounge still fails (one arm turned/placed wrong); manual placement in the merge UI is the working path.

- 12/21 night: meeting room 2 (3 spots, 18:03) end-to-end: import_360 -> laptop GPU worker (3 rooms in 62 s incl. depth check, no wall moved) -> 3.56x4.17 / 4.21x3.59 / 3.66x4.42, ceiling 2.71-2.76 -> auto merge 3.60x4.25 saved as "회의실 2 (3지점 합침)"; inside view corners match the photo. Tape truth pending (user). Added: delete room/furniture (soft: room.deleted / dims_m.deleted flag, since anon has no delete grant; files stay), furniture photo from laptop webcam (getUserMedia overlay; touch devices keep input capture). Big-room photos of the U merge: depth outline re-applied to spots 3/6, 4/6 (16.7x9.2, 7.5x18.0); saved U merge f2803d67 rect-2 photos turned (user still could not get it to match).

- 12/21 night: Insta360 SDK received (C:\dev\insta360, CameraSDK 2.2.4 + MediaSDK 3.2.0 + MetaData 2.0.2) -> camera + metadata unzipped to C:\dev\_ext\insta360-sdk (outside repo; MediaSDK 970 MB zip not unzipped, stitching not needed). Findings: X4 Air supported (camera_conf_Insta360_X4_Air.json: FisheyesA0B = single lens, PHOTO_SINGLE 3840x3840, fov ULTRAWIDE/DEWARP/LINEAR; SphereA0B = 360); SetActiveSensor(FRONT|REAR|ALL) switches single lens; TakePhoto + DownloadCameraFile; desktop SDK is USB only (official FAQ). Prebuilt CameraSDKDemo.exe reads menus from stdin -> scripts/furniture_shot.py drives it (front lens -> photo -> download to captures/furniture -> lenses ALL), no C++ build (no MSVC on this PC). Probe: camera found (2e1a:1005) but libusb_open NOT_SUPPORTED in file-transfer mode -> needs USB mode "Android". FOV type has no SDK setter -> set LINEAR once on the camera. Driver: Android mode = 2e1a:0002 had no driver (camera fell back to file transfer after 14 s) -> Zadig 2.9 (signed, user OK) "Create New Device" 2E1A:0002 -> WinUSB; file-transfer 1005 untouched. Real shot OK: front lens -> photo -> download -> lenses ALL, ~20 s. SDK single-lens photo = 3840x3840 round fisheye JPEG named .insp (camera LINEAR setting not applied) -> furniture_shot.py flattens the centre 90 deg (equidistant, circle edge 100 deg) to <name>_flat.jpg 2000 px. Test shot had a person -> local copies deleted (original still on the camera SD).
- 12/21 night UX pass (user: screens hard to use, no flow; look at 오늘의집 3D / IKEA Kreativ / Planner 5D; apply without asking): tabs replaced by a flow. Home "내 공간" = hero with the 3 steps, "만드는 중" (pending/running jobs of the last day, which worker must be on), room cards (plan thumbnail SVG, size/area/ceiling, tags merged/checked/needs size check, [모양 확인] / [가구 놓기 →]), spot rooms of multi-spot captures folded under "합치기 전", my furniture cards + add. Room workspace = header back + breadcrumb + step switch (1 모양 확인 / 2 가구 놓기), room pickers hidden (room chosen on home), "다음: 가구 놓기 →", delete -> home. 새 방 만들기 = method cards (360 camera recommended with 3 steps, direct pano upload folded; draw by hand; tablet as secondary). 가구 추가 = numbered steps (photo incl. 360 single-lens how-to, name/type, size) and reachable from the layout panel (+ 새 가구, empty state CTA) with back to the room. Routes #home #new #furniture[/room] #room/<id>/{shape|place}; old tab hashes redirect. Checked by headless screenshots (home, new, shape, place, furniture, phone width).

- 12/22 UI feedback round 1 (user): done now (small): home "선택" mode -> tick rooms/furniture, delete together (soft delete, 2-tap confirm); room card plan opens step 1 (모양 확인) instead of placing; place step shows size/area/ceiling + door/window count and every wall length on the floor (screen-sized labels); doors/windows drawn filled; outside view starts without the photo (smears from outside), inside view always textured, outside photo optional with a warning. Meeting room 2 not measurable (room in use) -> Q2 note only (user estimate ceiling 2.7, depth 4.25-4.3). Parked (section 11): free walk, export, automatic doors/windows, furniture size from the 360 photo, replacing 048 default sizes. Next: demo.md for the new flow, rehearsal.

- 12/22 (user go) built: (1) export: place step [내보내기] room only / placed furniture only / room + layout as GLB (GLTFExporter, browser; photo projection is a live shader -> plain surfaces), per-furniture GLB download in the catalog. (2) walk mode A: inside view faces the room centre; tap the floor to glide there (clamped 0.6 m before walls), photo of the nearest spot fades to plain away from its capture point (full within 0.3 m, plain from 1.5 m), blue rings = capture points (tap snaps). (3) doors/windows: worker/pipelines/openings.py unrolls each wall from the 360 photo into a metric straight-on image (nearest interior-side camera for merged rooms) -> Grounding DINO tiny "door/window" + distractors (whiteboard, TV, cabinet) -> boxes in metres; doors judged by top edge 1.8-3.0 m (bottoms hidden by tables), windows not floor-to-ceiling, whole wall + 3x-height tiles (wide walls get squashed), window pieces joined, doors inside raised windows dropped. Job room_layout mode=openings + automatic on new 360 rooms (OPENINGS env). Tests (CPU ~1 min/room): meeting room 2 -> the glass door only (whiteboard/TV false hits removed); lounge 14:25 -> 3 real doors + the 10.2 m window band + 3 weak false windows; lounge 13:03 -> doors ok, window band partly (3.6 of ~10 m, wall placed on the bench). Web: [문·창문 자동 찾기] in 모양 확인, auto ones dashed + "확인" label. Home laptop worker still on old code -> update steps in worker/README (it failed one openings job).
  3DGS review (C): RTX 2060 6 GB is borderline but plausible with gsplat (Apache-2.0, ~4x less memory than the original Inria code, which is non-commercial anyway): downscaled images, 7k iterations, capped Gaussian count, images on CPU. Input = X4 Air video (stabilisation/horizon levelling off) -> sharp frames -> cubemap faces -> COLMAP (BSD) poses -> train. Room size: SfM is scale-free -> scale from the tripod height / existing 360 room; the dense points could measure walls behind furniture like MoGe (glass stays hard). Not before the deadline.

- 12/22 user: furniture by 360 single lens (SDK + furniture_shot.py) is too cumbersome to use -> removed its how-to from the 가구 추가 page (script stays in scripts/). Furniture photo = phone / file; next direction = tripod shots (section 11). End-to-end furniture3d test from the new page still pending (needs Colab).

- 12/22 (user: 360 furniture capture must work now, the easy way) 가구 추가 -> [360 사진에서 고르기]: tripod 360 photo (normal stitched JPG, 1.5-2 m in front of the item) -> full-screen viewer (drag/zoom, scene.background equirect, 4096 px) -> user boxes the item -> size from the tripod height (web/src/furniture/measure.ts: bottom corners' rays hit the floor -> width + distance; top edge at dist (+0.85 depth when seen from above); depth = width x 048 depth/width ratio, marked as estimate) -> square level crop aimed at the box = furniture3d photo, dims filled in (editable), dims_source tripod_360 + tripod_height_m. Synthetic checks exact (chair/desk/tall storage). Real check NOT done: meeting-room chairs all stand behind the table (box bottom = backrest, not floor) -> needs a free-standing item shot by the user; also pedestal tables break the "bottom edge = front" assumption. Viewer/box/crop/fill tested headless on a lounge photo. End-to-end furniture3d still needs Colab.

- 12/22 tripod 360 furniture, real test (air purifier, user truth 45 x 24 x 63 cm, tripod 1.4 m): picker gave 63 x 37 x 62 because the user's box included the power cable; a tight box gives 44 x 26 x 63 -> geometry OK. Fix now (user: not later): Colab furniture3d re-measures from the BiRefNet outline when dims_source = tripod_360 (worker/pipelines/furniture_measure.py: opening drops thin parts like cables, largest blob, width from the lowest 4 % band since a top seen from above looks wider (synthetic 45 cm box: 58 -> 46), same ray geometry; web sends pano_view {dir, fov_deg, size} + depth_ratio; sanity 0.5-2x of the picker; result.measured). Synthetic box + cable: 46 x 24 x 65 vs 45 x 24 x 63. Bug fixed: deleting a furniture in the place step left its placed copies on screen.

- 12/22 follow-up (user): (1) "빼기" (remove from this layout) vs catalog "삭제" (delete the furniture) were confused -> place step has no delete any more: selection button "방에서 치우기" + hint; deleting furniture only on home [내 가구] → [선택]; furniture deleted on home is also taken out of an open unsaved layout. (2) outline re-measure did NOT run on Colab (2nd air purifier: measured None): BiRefNet wrapper sits on the CPU outside preprocess_image (low VRAM) -> now moved to cuda/back like preprocess_image, errors stored in result.measured.error; the cleaned outline (cable removed: largest blob after opening, grown back to the original edge) is also given to TRELLIS as the alpha, so the cable is not in the 3D/thumbnail either (it only fixed the size before). Needs a Colab restart + re-upload to verify.

## 11. Parked ideas (don't build)
inpainting existing furniture, elevation drawings, multi-room, login
- (12/17) per-shot tilt from T20 accelerometer (DeviceOrientation/DeviceMotion in capture UI, saved in params) -> stitcher uses measured pitch/roll instead of a per-row guess; main fix for stitch distortion (T07). Try after MVP if time.
- (12/17, user) guided auto-capture: live camera (getUserMedia) + orientation sensors -> app auto-shoots at each yaw/tilt slot and guides (slower / tilt up / down), like phone pano mode; stores pitch/roll per shot. Subsumes the accelerometer idea; fixes both UX (manual 29 taps) and stitch accuracy (Q2). T20 sensor check (12/17, in-app): accelerometer only, NO gyro, NO compass -> tilt/roll guidance from accelerometer; turn (yaw) trigger must come from frame-to-frame image tracking of the low-res preview (risk: white walls); fallback = timed shots at a guided pace, yaw still solved by the stitcher. Photos: ImageCapture.takePhoto (full-res, ~0.5-1 s, 'hold still') -> no quality issue (shrunk to 1600 px anyway). Estimate ~2 sessions (UI + preview tracking + stitcher using measured tilt). Candidate first task after T09 (before T12 freeze).
- (12/18, user) large U-shaped room: one pano cannot see every wall (inner side walls of the arms are hidden). Idea: capture 2 panos at different spots and merge the layouts (shared walls/corners). Not before freeze; now = best standing spot + HorizonNet Manhattan fill + room editor fix.
- (12/18) editor shortcuts for complex rooms: "add wing/recess" tool (pick wall, enter offset/width/depth), rectangle by W x D input. Only with multi-pano merge does a U room fit the core value.
- (12/21) user corrections as training data: saved room edits + merged_from poses could fine-tune HorizonNet / tune merge rules later (needs many examples + GPU).
- (12/21) furniture3d on the home laptop (RTX 2060 6 GB): 512 mode fits (4.8 GB peak), 1024_cascade (7.3 GB) does not; TRELLIS CUDA extensions need a Linux build -> WSL2. After the deadline.
- (12/21, user) laptop-driven capture: press "촬영" on the laptop -> 360 camera (ideally wireless) switches to single-lens mode, shoots, file comes back and is processed. = upgrade plan 7 "C 현장 원클릭". Paths: Camera SDK (Windows, USB only, C++, zip received but not installed) or OSC over Wi-Fi (no internet on the same Wi-Fi adapter -> needs a 2nd network: Ethernet / USB tethering / USB Wi-Fi). Unverified: whether SDK or OSC can switch the X4 Air to single-lens mode. After the deadline.
- (12/21) furniture from the room's 360 photo: tap a furniture item in the inside view -> perspective crop of the pano (depth_check._views code) -> furniture3d job. No separate furniture shot. Risk: a chair 3 m away is ~300 px in the crop. 360 single-lens photos for furniture (user's intent above): very wide lens -> shape distortion, keep the item centred and step back.
- (12/22, user) furniture size without a tape: 360 shooting of furniture is too cumbersome, and 048 medians are not meaningful as a size. Idea: measure the item in the room's 360 photo (tripod height fixes the scale: floor contact points -> metres; MoGe-2 metric depth for height/depth), or one phone photo with a known-size reference. Joins the "furniture from the room's 360 photo" idea above. 048 medians stay only as the last fallback (M6 Must; also used for the ceiling prior).
- (12/18) S1 v2: per-pixel depth (MoGe-2, C2) to lift furniture off the floor in the textured shell, or mask furniture out of the floor/wall texture (segmentation) and inpaint; capture-point inside view is the honest default meanwhile.
