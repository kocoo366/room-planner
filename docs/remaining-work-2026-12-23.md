# Room Planner — 남은 작업 정리 (2026-12-23)

> 이 문서는 Claude Code가 읽고 **무엇이 끝났고 무엇이 남았는지 직접 확인해 정리**하기 위한 문서입니다.
> 아래 목록은 12/22까지의 문서(CLAUDE.md, status.md, eval.md, demo.md)와 사용자와의 논의를 기준으로 만들었습니다.
> 그 뒤 진행분은 반영되지 않았을 수 있으니, **각 항목을 저장소·문서와 대조해 상태를 판정**하세요.

함께 볼 문서:
- `docs/room-planner-upgrade-plan-2026-12-18.md` — 고도화 정리(결정 D1~D9, 집 PC 중심 구조 명세 15절)
- `docs/room-planner-3dgs-sfm-guide.md` — 360 영상 SfM 지점 자동 배치 + 3DGS 실사 보기 구현 가이드(P0~P4)
- 저장소 `CLAUDE.md`, `status.md`, `eval.md`, `demo.md`

---

## 0. 먼저 할 일 (Claude Code에게)

1. 이 문서의 1~7절 항목을 하나씩 저장소 코드·문서와 대조합니다.
2. 각 항목의 상태를 `완료 / 일부 / 미착수 / 확인 불가` 중 하나로 판정하고, 근거(파일 경로, 커밋, 측정값)를 적습니다.
3. 결과를 `status.md`에 반영하고, 9절의 우선순위 제안을 참고해 다음 작업 순서를 사용자에게 제안합니다.
4. 판정이 애매하면 추측하지 말고 사용자에게 확인을 요청합니다.

---

## 1. 전제와 결정 사항 (변경 금지, 바뀌면 사용자 확인)

| 항목 | 내용 |
|---|---|
| 마감 | **2026-12-29(화)로 연기.** 더 밀릴 수 있음. 이전 12/23 기준 문구는 고칠 것 |
| 고도화 목표 | 4단계(차별화)까지 목표, 최소 3단계(여러 지점 합치기) 도달 |
| 3DGS | P0~P4 **전부 진행**. 단 별도 브랜치 + `RECON_ENABLED` 뒤에 두어 기존 데모 경로를 보호 |
| 구조 우선 (12/23) | 방 구조 개선은 3DGS가 아니라 **SfM 평면 검출(A) → 필요 시 깊이 추정 + TSDF 융합 메시(B)** 로 함. 3DGS는 실사 보기 전용, 효용은 나중에 판단. 순서: P1 → P1b(구조 교정) → P2·P3 |
| 구조 | 집 PC(RTX 2060 Max-Q 6GB, RAM 16GB) = 처리·360 원본 저장, Supabase = 완성 결과만 게시. 가구 3D = 집 PC WSL 512(주), Colab T4 1024 = 예비(12/23 사용자 결정). Q1은 512로 다시 측정(개발 작업 뒤로 미룸) |
| 기기 | Insta360 X4 Air + 삼각대(실제 높이 **1.4 m**). T20 태블릿은 결과 보기 전용 |
| 가구 | 사진측량은 **하지 않음**, 밑면 촬영 없음. 한 바퀴 돌며 찍은 여러 장 입력(모델 검증 필요) |
| IMU 스케일 추정 | 논의 주제로 유지(구현 확정 아님) |
| 보안·운영 | 비밀키 git 금지(SUPABASE_SERVICE_KEY는 집 PC `worker/.env.local`만), SDK는 저장소 밖(`C:\dev\_ext\insta360-sdk`), 터널·포트 개방 금지, 사람이 찍힌 사진 업로드 금지, 360 원본·영상은 로컬 보관 |
| 라이선스 | 비상업(NC)·AGPL 모델 사용 금지. 예외는 문서화된 MoGe-2 하나 |

---

## 2. 3DGS·SfM 파이프라인 (`docs/room-planner-3dgs-sfm-guide.md`)

| ID | 항목 | 완료 기준 | 확인할 곳 |
|---|---|---|---|
| G0 | **P0 파일럿 (OOOSplat 수동)** | 작은 공간 30초 360 영상으로 스플랫 생성 | 사용자 확인: **12/22 완료** — `final.ply` 생성, SuperSplat·splat-transform으로 확인함. 등록 프레임 비율·품질 수치는 미기록 → 사용자에게 받아 eval.md에 기록 |
| G1 | P1 스크립트화 | `scripts/recon_360_video.py`로 프레임 추출 → 큐브맵(아래 면 제외) → COLMAP/GLOMAP → Brush가 한 번에 실행됨 | `scripts/`, `worker/pipelines/recon/` |
| G2 | 정렬·지점 자동 배치 (가이드 P1) | 삼각대 사진을 SfM에 등록, 위쪽·크기(1.4 m)·벽 방향 정렬, 지점 위치를 merge 초기값으로 사용 | `register_spots.py`, `align.py`, `spot_poses.py`, room.json `spots[].pose_source` |
| G2b | **구조 교정 (가이드 P1b, 12/23 추가)** | (A) SfM 점 평면 검출로 벽 위치·천장 높이 교정 → 부족하면 (B) MoGe-2 깊이 + TSDF 융합 메시(Open3D)에서 평면 검출. 0.5 m 초과 이동은 자동 적용 안 함, 교정 전 값 보관 | `structure.py`, `depth_fusion.py`, room.json `structure` |
| G3 | 3DGS 학습·웹 실사 보기 (가이드 P2·P3) | Brush 학습 → 방 범위 자르기 → SOG, Spark로 표시, 자유 이동(walk), 방 메시와 전환. **G2b 이후** | `splat_train.py`, `splat_post.py`, `web/src/room/splat-view.ts`, `walk.ts` |
| G4 | 게시·자동화 (가이드 P4) | SOG를 Supabase에 게시하고 room.json `recon`/`splat` 연결, `RECON_ENABLED=0`이면 기존 흐름 그대로 | `publish.py`, `.env.local` 항목, room.json 스키마 |
| G5 | 통과 기준 측정 | **대표이사실 일관성 기준(12/23, 실측값 없음)** — 지점 배치: 방향 잔차 ≤ 2°, 겹치는 벽 어긋남 ≤ 10 cm, 지점별 배율 편차 ≤ 5 %. 구조 교정: 지점 간 벽 위치 차이 감소, 천장 SfM↔HorizonNet ≤ 3 %, 기둥 오인 지점 022 자동 표시, 0.5 m 초과 자동 이동 없음. SOG ≤ 20 MB. 참고(영상이 생기면): 회의실 실측 4.2 × 3.6 m 3 % 이내, 라운지 정답지(room f2803d67) 0.3 m | `eval.md` |

---

## 3. 사용자가 짚은 핵심 남은 작업

| ID | 항목 | 내용 | 관련 |
|---|---|---|---|
| R1 | **영상 SfM 결과를 방에 중첩해 정확도 올리기** | SfM 점군·카메라 위치를 방 좌표계에 맞춰 지점 배치·치수 정확도 향상 | G2와 같은 축 |
| R2 | **방 모델 교정** | **스플랫이 아니라** SfM 평면(A)·깊이 융합 메시(B)와 HorizonNet 레이아웃을 비교해 벽 위치·천장 높이 보정 (ㄷ자형, 불균일 천장 포함). 유리 구간은 수동 보정 유지 | G2b와 같은 축 |
| R3 | **가구·사람 지우기** | 스플랫: 방 범위 밖 자르기(crop), 객체 영역 삭제. 텍스처 방 모델: 인페인팅 | `splat_post.py`, 텍스처 파이프라인 |

---

## 4. 고도화 4단계(차별화)와 360 활용 기능

| ID | 항목 | 비고 |
|---|---|---|
| U4-1 | 문·창문 자동 인식 | Grounding DINO / OWLv2 / SAM·SAM2(Apache), Florence-2(MIT)만 사용. YOLO-World(GPL)·YOLOE/YOLO26(AGPL) 금지 |
| U4-2 | 사진 속 가구 미리보기 | 사진에서 가구 인식 → 방에 배치 |
| U4-3 | 가구 여러 장 입력 | A안(토큰 이어붙이기) → C안(시드 선택), 모델 검증 포함 |
| F1 | 사진에서 바로 재기 | 360 사진 위에서 길이 측정 |
| F2 | 조명 맞추기 | |
| F3 | 질감 입히기 | |

진행 순서는 사용자 결정(12/18): 문·창문 자동 인식 → 사진에서 바로 재기 → 조명 맞추기 → 가구 미리보기 → 질감 입히기.

---

## 5. 집 PC 중심 구조·자동화 (`docs/room-planner-upgrade-plan-2026-12-18.md` 15절)

| ID | 항목 | 확인할 곳 |
|---|---|---|
| S1 | `import_360.py` "꽂으면 끝" (DCIM 감지, 10분 간격 그룹, 4096px 업로드) | `scripts/` |
| S2 | SDK 연결 시 바로 처리, 아니면 나중 가져오기 | SDK 설치 상태(`C:\dev\_ext\insta360-sdk`, Zadig WinUSB), `furniture_shot.py` |
| S3 | `worker/station` 모듈, `004_station.sql`, `station_status`, `room_rebuild` — **마감 뒤로 미룸(12/23 사용자 결정)** | `worker/`, `supabase/` |
| S4 | T20 결과 보기 전용 화면 | `web/` |

---

## 6. 집 PC 환경 메모 (12/22 해결, 가이드에 아직 미반영)

3DGS 도구(OOOSplat·Brush)가 GPU를 못 잡던 문제의 원인과 해결:

- **원격 접속은 RDP 대신 Chrome 원격 데스크톱.** RDP 세션에서는 Vulkan에 NVIDIA가 안 보임.
- **AMD 전환 그래픽 레이어 끄기:** 집 PC는 AMD 내장 그래픽 + RTX 2060 구조이고, 오래된 `VK_LAYER_AMD_switchable_graphics`(1.2.133, AMD 드라이버 20.10)가 GPU 목록을 깨뜨림(`vkEnumeratePhysicalDevices INCOMPLETE`).
  - 시스템 적용(관리자 PowerShell): `setx DISABLE_LAYER_AMD_SWITCHABLE_GRAPHICS_1 1 /M`
- **NVIDIA 드라이버 580 이상** 필요(COLMAP CUDA 조건). 현재 621.47.
- **확인:** `vulkaninfo --summary`에 `NVIDIA GeForce RTX 2060 with Max-Q Design`이 보여야 함.
- **집 PC 터미널은 PowerShell:** 임시 환경 변수는 `$env:이름="값"`, 쉼표가 들어간 인자는 따옴표로 감쌀 것(예: `-V "opacity,gt,0.1"`).
- **splat-transform 설치됨**(npm 전역). 경량 확인용 변환 예:
  ```
  splat-transform final.ply -V "opacity,gt,0.05" web_clean.html
  ```
- 작업할 일: 위 내용을 `docs/room-planner-3dgs-sfm-guide.md`의 집 PC 준비 단계와 저장소 문서(설치 안내)에 추가. 방 워커도 GPU를 쓰므로 같은 주의사항 적용.

---

## 7. 문서 정리

| ID | 항목 |
|---|---|
| D1 | CLAUDE.md §4 Won't에 남은 "Gaussian splatting" 삭제, §11에 3DGS(P0~P4, `RECON_ENABLED`) 추가 |
| D2 | status.md 최신화(12/22 이후 진행, 이 문서의 판정 결과 반영) |
| D3 | demo.md 갱신: 구 탭 이름, "로컬 PC CPU" 문구 → 집 PC 워커·Colab 구조로 |
| D4 | `docs/room-planner-upgrade-plan-2026-12-18.md`의 삼각대 기본값 1.50 → **1.4** 수정, 15절에 "목표 구조" 표시 |
| D5 | 마감일 표기 12/23 → **12/29(연기 가능)** 로 전 문서 일괄 수정 |
| D6 | 6절 집 PC 환경 메모를 가이드·설치 문서에 반영 |

---

## 8. 상태 판정 표 (12/23 Claude Code 판정, 12/26 갱신)

> 경로 메모: `plan/` 폴더는 없고 문서는 `docs/`에 있습니다. 저장소의 고도화 계획은 결정 D1~D8, 15절 = 참고 링크라서 "D9·15절 집 PC 중심 구조 명세"는 저장소에 없습니다(S3·D4 근거).

| ID | 상태 | 근거(파일·커밋·수치) | 메모 |
|---|---|---|---|
| G0 | 완료 | OOOSplat, 대표이사실 23.9 s: 144/144 등록, 학습 6분 17초, 1,096,196 스플랫, 전체 11분 40초 (CLAUDE.md §10, 커밋 caefe5e·978495d) | 수치는 기록돼 있음. 화질 스크린샷만 보류. 파일럿은 회의실이 아니라 대표이사실 |
| G1 | 일부 | `recon` 브랜치 3aac1ea + c952e3f: `scripts/recon_360_video.py`, `worker/pipelines/recon/{cubemap,sfm,align}.py`, `worker/setup_recon.ps1` | 12/23: COLMAP GPU 자동 감지, `RECON_ENABLED=1`일 때만 실행, 집 PC에 COLMAP CUDA + FFmpeg 설치됨(사용자). 집 PC GPU 실행은 라운지 OOOSplat 끝난 뒤. 12/24: Brush는 OOOSplat의 `brush_app.exe`(CLI)로 실행, 앞뒤 단계 스크립트 `splat_prepare.py`·`splat_crop.py`·`splat_upload.py`. 한 명령으로 묶는 자동화는 없음 |
| G1+ | 완료(12/25~26, `recon`) | `worker/video_worker.py`, `import_360.send_video`, `recon/{people,keyframes}.py`, `pipelines/hide_people.py` | 영상 → 방 메시 자동(Syncthing, 손 단계 없음), 장면 고르기로 회의실 처음부터 약 24분 → 약 10분 |
| G2 | 완료(12/24) | 대표이사실 3지점 등록, 방향 잔차 ≤ 1.1°; 합치기 화면이 `recon_pose`에서 시작(`pose_source`), 걸은 경로 조건; '자동' 모양 + 거리 가중 투표로 대표이사실 자동 합침(23222380) | 라운지 본실 2장은 영상 등록 실패 → 걸은 경로로 배치 |
| G2b | 일부(12/24) | 방 메시(MoGe-2 + TSDF) + 벽별 메시 어긋남 검사(`split.py` wall_check) | 자동 이동 없이 보여 주기만(자를 순서대로). 대표이사실 자동 합침은 모든 벽 9 cm 이내 |
| G3 | 완료(12/24, `recon`) | Spark 2.4.0(MIT), `web/src/editor/layout.ts` [3DGS로 보기], 대표이사실 SPZ 31.2 MB | 걷기 기본은 방 메시, 3DGS는 선택 옵션. SOG는 Spark에서 흐려져 SPZ 사용, 잘라내기 안 함, 영상 높이에서 보기. 사용자 확인: 원본처럼 보임 |
| G4 | 완료(12/24) | `recon_360_video.py --upload-mesh`(outputs/<방>/mesh.glb 1.96 MB + room.mesh), `splat_upload.py --spz`(room.splat), `supabase/007`(50 MB) | 업로드는 명령 단계(자동 작업 아님) |
| G5 | 일부(12/24) | `scripts/mesh_compare.py`: 방법 1 vs 3 (벽 채움 66 % 대 41 %, 벽 어긋남 0.09 대 0.19 m) | 방법 1 유지. 3DGS 자체의 통과 기준 측정은 안 함 |
| R1 | 일부 | = G2 | |
| R2 | 일부 | `depth_check.py`(MoGe-2), `room_layout.prune_false_corners` | SfM 기반 교정 없음. 022 기둥 오인은 SfM 점으로 손 확인만 |
| R3 | 일부(12/24) | `recon/split.py`(구조/가구 분리), `recon/defurnish.py`(가구 지운 사진) + `texture.build_panos`, 웹 [기존 가구 보이기/숨기기] | 빈 방 메시·숨기기 버튼 완료. 3DGS 자르기는 화질이 나빠져 **하지 않기로 결정**(12/24 사용자). 12/23 사용자 결정: 마감 전에 **빈 방 메시**(구조/기존 가구 분리, 숨기기 버튼)와 **3DGS 방 바깥 자르기**만 함. 사람 지우기·스플랫 속 가구 지우기·인페인팅은 마감 뒤. **12/25 앞당김(사용자):** 사람·그림자 지우기(삼각대 사진은 집 PC GPU에서 지운 사본만 업로드, 영상 장면은 메시·질감에서 사람 부분 제외), 영상 흐름 빈 방 질감 + 바닥 무늬. 스플랫 속 가구 지우기는 여전히 마감 뒤 |
| U4-1 | 완료(제안 수준) | `worker/pipelines/openings.py`, Grounding DINO tiny(Apache-2.0) | |
| U4-2 | 미착수 | — | |
| U4-3 | 미착수 | 계약에 furniture3d `views[]`만 허용, 코드 미사용 | 실제 가구 방향은 360 사진에서 고르기 + `furniture_fit.py` |
| F1 | 일부 | `web/src/furniture/measure.ts`, `worker/pipelines/furniture_measure.py` | 가구만. 방 길이 재기 없음 |
| F2 | 미착수 | — | |
| F3 | 미착수 | — | |
| S1 | 완료 | `scripts/import_360.py` | |
| S2 | 중단 | `scripts/furniture_shot.py`, SDK `C:\dev\_ext\insta360-sdk`, Zadig WinUSB | 12/22 사용자: 번거로워서 안내 제거 |
| S3 | 연기 | 저장소에 없음 | 마감 뒤로 (12/23 사용자 결정) |
| S4 | 미착수 | — | 일반 브라우저로 볼 수 있어 사실상 대체 |
| D1 | 완료 | CLAUDE.md §4 Won't에 Gaussian 없음, Should(12/22)·§9에 기록 | |
| D2 | 완료(12/23) | `docs/status.md` | |
| D3 | 완료 | demo.md는 12/22에 새 흐름·집 PC 워커로 개정, 제목만 12/23 수정 | |
| D4 | 해당 없음 | 저장소 고도화 계획에 1.50 문구·15절 구조 명세 없음 | 상단에 12/23 갱신 메모만 추가 |
| D5 | 완료(12/23) | CLAUDE.md 머리말·§7, status.md, demo.md, 고도화 계획 메모 | §9·§10의 날짜는 당시 기록이라 그대로 둠 |
| D6 | 완료(12/23) | 가이드 3절, `worker/README.md` | |

---

## 9. 우선순위 제안 (판정 결과에 따라 조정)

마감이 12/29로 밀렸고, 12/23 결정에 따라 **구조 정확도를 먼저** 올립니다.

1. **D1~D6 문서 정리** — 이후 작업의 기준을 맞춤 (짧음)
2. **G1 → G2(=R1)** — 스크립트화 후 지점 자동 배치. 목표 3단계의 정확도를 직접 올림
3. **G2b(=R2) 구조 교정** — A(SfM 평면)부터, 부족하면 B(깊이 융합)
4. **U4-1 문·창문 인식 → U4-2 가구 미리보기** — 4단계 목표
5. **G3 3DGS 실사 보기** — 파일럿 스플랫을 웹에 붙이는 최소 버전부터. 효용은 이때 판단
6. **G4·G5** — 게시·자동화와 통과 기준 측정
7. **R3 지우기, U4-3, F1~F3** — 여유에 따라

각 단계는 기존 데모 경로를 깨지 않는지(`RECON_ENABLED=0` 상태에서 기존 흐름 정상) 확인한 뒤 다음으로 넘어갑니다.
