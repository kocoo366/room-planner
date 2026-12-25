# Room Planner — 360 영상 기반 지점 자동 배치 + 실사 보기(3DGS) 구현 가이드

> **Claude Code에게:** 이 문서는 사용자와 claude.ai에서 정한 구현 방향입니다. 저장소의 `CLAUDE.md`(12/22 기준)와 `docs/room-planner-upgrade-plan-2026-12-18.md`와 함께 읽으세요.
> - **목표 두 가지를 모두 구현합니다.** ① 360 영상 SfM으로 촬영 지점 위치를 자동으로 맞추기 ② 같은 재구성으로 3DGS 실사 보기.
> - 사용자와는 한국어로 대화합니다. CLAUDE.md §0 세션 규칙을 따릅니다.
> - **사용자 결정 (12/22): P0~P4 전부 지금 진행합니다.** P0(OOOSplat 가능성 확인)부터 순서대로 하되, 단계마다 9절의 통과 기준을 확인하고 결과를 §10에 남깁니다.
> - **사용자 결정 (12/23): 구조 우선.** 방 구조(벽 위치·천장 높이) 개선은 3DGS가 아니라 **SfM 결과에서 평면을 찾는 방식(A)**으로 하고, 부족하면 **깊이 추정 + TSDF 융합 메시(B)**를 붙입니다(§5-2 ⑥-1). 3DGS는 "실사 보기" 전용이며, 서비스에 실제로 쓸모가 있는지는 나중에 판단합니다. 그래서 진행 순서는 **P1(SfM·지점 배치) → P1b(구조 교정) → P2·P3(3DGS)** 입니다.
> - **사용자 결정 (12/23 저녁, 위 항목을 대체): 방 메시가 기본, 3DGS는 선택.** 구조 교정과 자유 시점 걷기는 **깊이 추정(MoGe-2, 교체 가능한 모듈) + TSDF 융합 방 메시**(§5-2 ⑥-1의 B)로 하고, SfM 점 평면(A)은 하지 않습니다. 3DGS 보기는 사용자가 고르는 옵션으로 마감 전에 만들고, 시간이 훨씬 오래 걸린다고 안내합니다(라운지 3분 48초 영상 = 8시간 5분, 대부분 SfM). 대표이사실에서는 방법 1(MoGe-2 깊이)과 방법 3(기존 3DGS에서 그린 깊이 + 같은 TSDF)을 비교합니다. 방 메시는 Supabase에 GLB 15 MB까지. 근거: CLAUDE.md §9 "12/23 ROOM MESH".
> - 마감은 12/29(화)로 연기됨(더 밀릴 수 있음). 데모 경로(`import_360.py` → 집 PC 워커 → 합치기 화면 → 가구 놓기)를 깨지 않도록, 모든 작업은 **별도 브랜치 + 기능 플래그(`RECON_ENABLED`) 뒤에서** 하고, main에 합치기 전에 기존 흐름 전체를 다시 확인합니다.
> - §3(고정 구조) 변경, 새 jobs 종류, 새 외부 도구는 **코딩 전에 §9에 기록하고 사용자 OK**를 받습니다. 3DGS는 CLAUDE.md §4 Won't에서 빼고 이 문서를 근거로 §9에 기록합니다.
> - 확인이 필요하다고 적은 항목(버전·옵션·한도)은 추측으로 진행하지 말고, 실제로 확인한 뒤 §9나 §10에 남깁니다.

## 진행 현황 (12/26, 자세한 기록은 CLAUDE.md §10)

| 단계 | 상태 | 결과 |
|---|---|---|
| P0 | ✅ 통과(화질 확인은 보류) | 집 PC OOOSplat 0.9.2, 대표이사실 영상 23.9초(6016×3008): COLMAP(CUDA, 드라이버 621.47) 144/144 등록, Brush 12k 단계 6분 17초(Vulkan, fast, 면 512 px), 스플랫 1,096,196개, 전체 11분 40초. OOOSplat 결과 폴더에는 `final.ply`만 있고 COLMAP 결과(`sparse/`)는 남지 않음 |
| P1 | ✅ SfM + 정렬 + 합치기 화면 연결(12/23 `recon_pose`, 걸은 경로) | `recon` 브랜치: `scripts/recon_360_video.py`, `worker/pipelines/recon/{cubemap,sfm,align}.py`. 사무실 PC CPU(COLMAP 4.2.1 nocuda, FFmpeg 9.1 LGPL, `C:\dev\_ext`)에서 프레임 72/72 + 삼각대 3/3 등록, 12분. 배율 0.476 m/단위(지점 간 4.5 %), 천장 2.77 m, 지점 방향 잔차 1.1° 이하, 020·021 윤곽 6~13 cm 일치. 022는 기둥 오인 확인 |
| P1b 구조 교정 + 방 메시 (12/23 변경) | ✅ 메시·빈 방·업로드·웹 걷기(12/24) | 대표이사실: MoGe-2 깊이 + TSDF 메시(275k 삼각형, 5.65 MB), 구조/가구 분리, 빈 방 질감은 가구를 지운 삼각대 사진(UperNet + LaMa). 벽 위치는 '자동' 모양 + 영상 위치 + 거리 가중 합치기로 메시와 9 cm 이내(12/24). 메시로 벽을 자동 이동하는 교정은 안 함(검사·표시만) |
| P2 3DGS 학습 | ✅ (12/24) | 우리 SfM(`splat_prepare.py`: COLMAP 바이너리, 평평한 이름) → OOOSplat `brush_app.exe` CLI, `--total-train-iters 15000 --max-resolution 768 --max-splats 1500000 --units-per-meter 2.09`: 집 PC 10분 15초, 1,243,847개. 같은 좌표라 메시와 겹침 |
| P3 웹 보기 | ✅ (12/24) | SPZ(splat-transform 3.13.1, 31.2 MB) → Spark 2.4.0. SOG는 Spark에서 흐리고 일그러짐(같은 장면 PLY·SPZ 밝기 145.9/143.2, 선명도 56.9/56.8로 같음). 자르기 안 함(방 밖을 지우면 반사·창밖이 사라져 어두워짐). 영상 높이(2.18 m)에서 보기 |
| P4 방법 3 | ✅ 비교만 (12/24) | Brush `export-depth`(카메라 z + 불투명도 .npy) + 같은 TSDF: 벽 채움 41 %(방법 1 66 %), 벽 어긋남 0.19 m(0.09), 방 밖 잡음 46 %(28 %) → 방법 1 유지 |
| 자동 흐름 (12/25) | ✅ `recon` | 카메라 파일(.insv)을 그대로 받아 Insta360 MediaSDK로 장면 뽑기(`--insv`), 사무실 PC → Syncthing → 집 PC `video_worker.py`가 SfM·메시·업로드까지 자동. 사람·그림자는 집 PC GPU에서 지움, 빈 방 질감은 가구 지운 삼각대 사진 + 깨끗한 바닥 무늬 |
| 장면 고르기 (12/25~26) | ✅ `recon` | `recon/keyframes.py`: 카메라 이동(회전을 뺀 시차 1.5°, ORB 공통점 120개, 최대 4장 건너뜀)으로 SfM 장면, 위치(0.12 m)로 메시 장면. 등록 90 % 미만이면 전체 장면으로 다시. 회의실 255 → 129 / 77장, 처음부터 약 24분 → 약 10분, 품질 같음 |

**이 문서와 달라진 점 (실제로 확인한 것)**
- COLMAP 4.2.1에 `global_mapper`(GLOMAP 통합)와 `rig_configurator`가 들어 있습니다. 리그(큐브맵 5면이 한 몸)는 `rig_configurator` + JSON 설정으로 동작합니다. 따로 GLOMAP을 받을 필요가 없습니다.
- `register_spots.py`는 따로 만들지 않았습니다. 삼각대 사진을 처음부터 리그 프레임(`s020` 등)으로 넣고, 영상 프레임 2장마다 하나씩과 짝을 지어 매칭하면 같은 모델에 함께 등록됩니다.
- 매칭은 COLMAP 기본 순차 매칭 대신 직접 만든 짝 목록(`matches_importer`)을 씁니다: 연속 6프레임(옆 면끼리만) + 4프레임마다 고리 닫기 + 지점 대 영상.
- **바닥 찾기 주의:** 책상 상판 층의 점이 바닥보다 훨씬 많습니다(대표이사실 1546 대 182). "가장 큰 아래층"을 바닥으로 잡으면 크기가 2배 넘게 틀립니다. 그래서 카메라 아래에서 "가장 낮은, 점이 0.3 % 이상인 층"을 바닥으로 씁니다.
- 영상 카메라 높이는 약 2.19 m로 계산됐습니다(머리 위로 들고 촬영). 3DGS는 이 높이 근처에서만 선명합니다(12/24).
- 웹에서 올린 지점 사진은 업로드 순서와 방 순서가 다를 수 있습니다. 저장된 파노라마를 원본과 대조해서 짝을 맞춥니다.
- **흰 벽에서는 앞뒤 장면의 공통점이 적습니다**(회의실: 이웃 장면 ORB 공통점 중간값 341, 2장 건너뛰면 234, 4장이면 123). 공통점 하한을 250으로 두면 거의 모든 장면이 남아서 120으로 낮췄습니다. COLMAP은 큐브 면의 SIFT를 쓰므로 ORB보다 훨씬 많이 연결됩니다(129장 모두 등록).
- 영상의 촬영자는 거의 모든 장면에 찍힙니다(회의실 255장 모두). 사람 찾기는 메시에 쓰는 장면에만 합니다.

---

## 0. 한 장 요약

```
[촬영]  ① 삼각대 정지 사진(지점마다 1장, 지금처럼)  +  ② 공간 전체를 걸으며 찍은 360 영상 1개
          ↓ (영상은 집 PC에만. Supabase에 올리지 않음)
[집 PC] 영상 → 프레임 추출 → 큐브맵 → SfM(COLMAP/GLOMAP) = 공간 전체의 카메라 경로와 희소 점
          → 삼각대 사진들을 같은 모델에 등록 → 지점마다 위치·방향
          → 바닥 평면 + 삼각대 높이(1.4 m)로 크기 확정 + 벽 방향 정렬 → 방 좌표계
          ├─ ① 지점 자동 배치: 지점별 평면도(HorizonNet+깊이 보정)를 SfM 위치에 놓고 합침
          ├─ ①-b 구조 교정: SfM 점에서 바닥·천장·벽 평면 찾기(A) → 부족하면 깊이 융합 메시(B)
          │        → 합친 평면도의 벽 위치·천장 높이 보정 (ㄷ자형·불균일 천장 포함)
          └─ ② 3DGS 학습(Brush) → 방 범위로 자르기·정리 → 압축(SOG) → 게시   ← 구조 작업 뒤, 선택
[웹]    합치기 화면: SfM 위치를 초기값으로 사용(기존 자동·수동은 예비)
        가구 놓기: "실사 보기" = Spark로 스플랫 + 가구 GLB 함께 표시, 자유 이동
```

- **핵심 설계:** SfM 재구성 하나를 두 목표가 같이 씁니다. 지점 위치와 스플랫이 같은 좌표계에서 나오므로, 방 좌표로 바꾸는 변환(크기·회전·이동)도 하나입니다.
- **역할 분담 (12/23 수정):** 벽·치수·충돌의 기준은 여전히 room.json(HorizonNet + 삼각대 높이 + MoGe-2 깊이 보정)입니다. SfM은 "지점 위치"에 더해 **평면 검출로 벽 위치·천장 높이를 교정**하는 근거가 됩니다. 3DGS는 "보기"만 맡고, **3DGS에서 벽이나 치수를 뽑지 않습니다**(스플랫은 보기 좋게 학습될 뿐 점이 표면에 정확히 붙지 않고 떠다니는 점이 생겨 구조 추출에 비효율적).

---

## 1. 배경과 이 방식을 택한 이유

- 현재 3단계 상태(CLAUDE.md 12/21): 회의실은 자동 합치기 성공(4.30 × 3.60, 실제 4.2 × 3.6). **ㄷ자 라운지는 사각형끼리 자동 배치가 실패해 수동으로 맞춤.** 사진 기반 맞춤(`spot_align.py`)은 흰 벽 복도에서 결정을 못 함.
- 원인: 정지 사진끼리만 비교하면 겹치는 부분이 적거나 대칭이라 위치가 애매함.
- 해결: **지점 사이를 이어 주는 연속 영상**을 함께 찍으면, SfM이 모든 프레임을 한 좌표계에 놓습니다. 삼각대 사진을 그 안에 등록하면 지점 위치가 바로 나옵니다.
- 같은 재구성으로 3DGS를 학습하면 "촬영 지점에서만 맞는 360 사진"의 한계를 넘어 **아무 위치에서나 실사로 보기**가 가능합니다(§11 "free walk" 보류 아이디어를 이 방식으로 구현).
- 3DGS의 약점(단위 없음, 흰 벽의 구멍·떠다니는 점, 유리 반사가 유리 뒤 가짜 공간으로 생김)은 **room.json으로 크기·범위를 정해서** 보완합니다.

---

## 2. 범위

| 포함 | 제외 (이번 가이드 밖) |
|---|---|
| 360 영상 촬영 규칙과 가져오기 | 3DGS에서 벽·평면도·치수 추출 |
| SfM 재구성, 삼각대 사진 등록, 방 좌표 정렬 | 계단·복층 표현 (데이터 구조가 평면 1개) |
| SfM 평면 검출·깊이 융합 메시로 구조 교정 | 정밀 메시 자체를 웹에 보여 주기(평면만 사용) |
| 지점 자동 배치(합치기 초기값) | 3DGS 기반 가구 생성 |
| 3DGS 학습·정리·압축·게시 | 3DGS 편집 기능(웹에서 자르기 등) |
| 웹 실사 보기 + 가구 함께 표시 + 자유 이동 | T20 전용 최적화 (자동 대체만) |

---

## 3. 집 PC 환경과 외부 도구

**집 PC:** Windows 11 Pro, RTX 2060 Laptop (VRAM 6 GB, Turing sm75, bf16 없음), RAM 16 GB. 방 워커가 이미 돌고 있음(`worker/setup_local.ps1`).

| 도구 | 용도 | 라이선스 | 설치 위치 |
|---|---|---|---|
| FFmpeg | 영상 → 프레임 | LGPL 빌드 사용(GPL·nonfree 제외) | `C:\dev\_ext\ffmpeg\` |
| COLMAP | 특징점, SfM, 이미지 등록 | BSD-3 | `C:\dev\_ext\colmap\` (CUDA 빌드) |
| GLOMAP | 대량 프레임용 전역 SfM (선택, COLMAP보다 빠름) | BSD-3 | **COLMAP 4.2.1에 `global_mapper`로 통합됨(12/22 확인)** → 따로 설치하지 않음 |
| Brush | 3DGS 학습 (CLI 사용) | Apache-2.0 | `C:\dev\_ext\brush\` |
| Open3D | 평면 검출(RANSAC), TSDF 융합·메시 (구조 교정 A·B) | MIT | `pip` (worker 가상환경) |
| MoGe-2 | 프레임별 깊이 추정 (구조 교정 B) | 가중치 CC BY-NC-SA — **이번 과제 한정 예외**(기존 문서화된 예외와 동일) | 이미 사용 중 |
| splat-transform (PlayCanvas) | PLY → SOG/압축 PLY 변환 | MIT | npm (`npx @playcanvas/splat-transform`) |
| Spark (`@sparkjsdev/spark`) | 웹에서 스플랫 표시 (Three.js) | MIT | `web/package.json` (버전 고정) |
| OOOSplat | **P0 수동 검증용** 데스크톱 앱 (FFmpeg + COLMAP + Brush 묶음) | Apache-2.0 | 앱 설치 (저장소와 무관) |
| SuperSplat Editor | 결과 눈으로 확인·수동 정리 (선택) | MIT | 브라우저 |

**쓰지 않는 것(라이선스):** Inria 원본 gaussian-splatting(비상업), FeedForward for LichtFeld 플러그인(PolyForm NC), LingBot-Map 2.0·VGGT 계열(비상업), OpenSplat(AGPL). 형상 정확도가 높은 변형(2DGS 등)도 Inria 파생이면 쓰지 않습니다.

**설정 (`worker/.env.local`, gitignore):** 기존 항목에 추가
```
RECON_ENABLED=0                 # 기능 플래그. 1일 때만 영상 재구성 사용
FFMPEG_EXE=C:\dev\_ext\ffmpeg\bin\ffmpeg.exe
COLMAP_EXE=C:\dev\_ext\colmap\COLMAP.bat
GLOMAP_EXE=                     # 없으면 비워 둠 → COLMAP mapper 사용
BRUSH_EXE=C:\dev\_ext\brush\brush.exe
RP_VIDEO_DIR=C:\dev\rp-data\videos
RP_RECON_DIR=C:\dev\rp-data\recon
TRIPOD_HEIGHT_M=1.40
```
- 외부 도구와 영상·중간 결과는 **모두 저장소 밖**에 둡니다(공개 저장소, 용량).
- 설치 순서: P0에서 OOOSplat으로 가능성 확인 → P1에서 COLMAP·FFmpeg → P2에서 Brush·splat-transform.

**집 PC GPU 주의사항 (12/22 해결, 방 워커에도 같이 적용)** — OOOSplat·Brush가 GPU를 못 잡던 원인과 해결:
- **원격 접속은 RDP 대신 Chrome 원격 데스크톱.** RDP 세션에서는 Vulkan에 NVIDIA가 보이지 않습니다.
- **AMD 전환 그래픽 레이어 끄기:** 집 PC는 AMD 내장 그래픽 + RTX 2060 구조이고, 오래된 `VK_LAYER_AMD_switchable_graphics`(1.2.133, AMD 드라이버 20.10)가 GPU 목록을 깨뜨립니다(`vkEnumeratePhysicalDevices INCOMPLETE`). 관리자 PowerShell에서 한 번: `setx DISABLE_LAYER_AMD_SWITCHABLE_GRAPHICS_1 1 /M`
- **NVIDIA 드라이버 580 이상**(COLMAP CUDA 조건). 현재 621.47.
- **확인:** `vulkaninfo --summary`에 `NVIDIA GeForce RTX 2060 with Max-Q Design`이 보여야 합니다.
- **집 PC 터미널은 PowerShell:** 임시 환경 변수는 `$env:이름="값"`, 쉼표가 들어간 인자는 따옴표로 감쌉니다(예: `-V "opacity,gt,0.1"`).
- **splat-transform 설치됨**(npm 전역). 가벼운 확인용 변환: `splat-transform final.ply -V "opacity,gt,0.05" web_clean.html`

---

## 4. 촬영 규칙

### 4-1. 정지 사진 (지금과 같음)
- 삼각대 1.4 m, 카메라 내 스티칭 켬, 사각형별 대각선 2장(12/21 규칙) 그대로.
- 사람이 찍히지 않게. 지점 사진은 구조(HorizonNet)와 질감의 기준입니다.

### 4-2. 이어 주는 360 영상 (신규)
- **한 공간(방 하나 또는 ㄷ자 라운지 전체)당 영상 1개.** 삼각대 사진을 다 찍은 뒤, 같은 조명·가구 배치 그대로 찍습니다.
- 카메라를 셀카봉이나 모노포드에 달고 **머리보다 조금 높게** 들고 걷습니다(촬영자는 아래쪽에 작게 찍힘 → 처리에서 아래 면을 버림).
- **모든 삼각대 지점 근처를 지나가고**, 날개(복도)는 끝까지 들어갔다 돌아옵니다. 마지막에 **출발 지점으로 돌아와** 경로를 닫습니다(누적 오차 보정).
- 걷는 속도는 천천히(초당 0.5 m 안팎), 빠르게 돌지 않기. 문은 열어 두고 조명은 켭니다.
- 흰 벽만 보이는 구간은 SfM이 끊기기 쉬우니 천천히, 가구·문·천장 설비가 함께 보이게 지나갑니다.
- 해상도: 카메라 기본 360 영상. 처리에서는 프레임을 줄여 쓰므로 최고 해상도는 필요 없습니다.

### 4-3. 영상 파일 형식
- X4 Air의 360 영상 원본은 `.insv`(스티칭 전)입니다. **SfM 입력은 등장방형(2:1) MP4가 필요**합니다.
- P0~P3: 사용자가 Insta360 Studio에서 **등장방형 MP4로 내보내기** → `C:\dev\rp-data\videos\<tag>.mp4`에 저장. (수평 보정 켜고 내보내기)
- P4(선택): Media SDK(이미 받아 둔 zip, 아직 압축 안 풂)로 `.insv` → 등장방형 MP4 자동 변환. SDK 약관 확인 후.

---

## 5. 처리 파이프라인 (집 PC)

### 5-1. 모듈 구성 (CLAUDE.md 폴더 규칙: worker = AI·처리 전용)

| 파일 | 역할 |
|---|---|
| `scripts/recon_360_video.py` | 진입점(CLI). `--video <mp4> --rooms <room_id...> [--train-splat]`. 아래 단계를 순서대로 실행, 단계별 결과를 `RP_RECON_DIR/<recon_id>/`에 남겨 중간부터 다시 시작 가능 |
| `worker/pipelines/recon/frames.py` | FFmpeg로 프레임 추출 + 흐림 프레임 제거 |
| `worker/pipelines/recon/cubemap.py` | 등장방형 → 큐브맵 면(위·아래 제외 4면 + 위 1면, 아래 면은 버림) |
| `worker/pipelines/recon/sfm.py` | COLMAP 특징·매칭·맵핑(또는 GLOMAP) 실행·결과 읽기 |
| `worker/pipelines/recon/register_spots.py` | 삼각대 지점 사진을 같은 SfM 모델에 등록 |
| `worker/pipelines/recon/align.py` | 위쪽·크기·벽 방향 정렬 → 방 좌표 변환 하나 + 지점별 위치·방향 |
| `worker/pipelines/recon/spot_poses.py` | 지점 위치를 합치기 형식(회전·이동)으로 변환, 검증 수치 계산 |
| `worker/pipelines/recon/structure.py` | (A) SfM 점에서 바닥·천장·벽 평면 검출 → 합친 평면도와 비교·교정값 계산 |
| `worker/pipelines/recon/depth_fusion.py` | (B, 필요 시) 프레임별 MoGe-2 깊이 + SfM 카메라 → TSDF 융합 메시 → 평면 검출 |
| `worker/pipelines/recon/splat_train.py` | Brush CLI 실행(학습) |
| `worker/pipelines/recon/splat_post.py` | 방 범위로 자르기, 불투명도·크기 이상치 제거, SOG 변환 |
| `worker/pipelines/recon/publish.py` | room.json 갱신 + `outputs/<room_id>/scene.sog` 업로드 |

### 5-2. 단계별 처리

**① 프레임 추출 (`frames.py`)**
- 초당 1~2장(공간 크기에 따라). 라운지 기준 수백 장이 목표.
- 흐림 판정(라플라시안 분산)으로 하위 프레임 제거.
- 사람이 크게 찍힌 프레임은 제외(기존 "사람 사진은 올리지 않는다" 원칙. 이 단계는 집 PC 안이지만, 스플랫에 사람이 남지 않게).

**② 큐브맵 (`cubemap.py`)**
- 프레임마다 90° 시야 면 6개 중 **아래 면은 버림**(촬영자·셀카봉). 면 크기 1024 px(6 GB VRAM 기준, 필요하면 768).
- 같은 프레임의 면들은 중심이 같습니다. COLMAP의 **리그(rig) 기능**으로 "한 몸으로 움직이는 카메라 묶음"을 지정합니다. 사용하는 COLMAP 버전에서 리그 설정 방법을 **확인 필요**. 지원이 안 되면 면을 각각 등록한 뒤, 같은 프레임 면들의 중심을 평균해 프레임 위치로 씁니다.

**③ SfM (`sfm.py`)**
- 특징 추출: SIFT(COLMAP 기본, GPU). 매칭: 연속 프레임 위주(순차 매칭) + 경로를 닫기 위한 루프 매칭(어휘 트리 또는 전수 매칭, 프레임 수에 따라).
- 맵핑: GLOMAP이 있으면 전역 방식, 없으면 COLMAP 증분 방식.
- **합격 기준:** 등록률 80% 이상, 모델이 하나로 이어짐(여러 조각이면 실패), 날개 구간 프레임까지 등록됨. 실패 시 → 6절 예비 경로.

**④ 지점 사진 등록 (`register_spots.py`)**
- 삼각대 등장방형 사진도 같은 방식으로 큐브맵(아래 면 포함 가능, 삼각대는 작게만 보임)으로 바꿔 **기존 모델에 추가 등록**(COLMAP 이미지 등록 기능). 지점마다 SfM 좌표계의 위치·방향을 얻습니다.
- 지점 사진이 등록되지 않으면 그 지점은 "SfM 위치 없음"으로 표시하고, 기존 방법(사진 맞춤·벽 투표·수동)으로 넘깁니다.

**⑤ 방 좌표 정렬 (`align.py`)** — 변환 하나(크기 s, 회전 R, 이동 t)를 구합니다.
1. **위쪽(중력):** 수평 보정된 영상이므로 프레임들의 "위" 방향 평균을 +Y로 맞춥니다. 바닥 평면(희소 점 중 아래쪽 수평 면 RANSAC)으로 검산.
2. **크기:** 등록된 삼각대 지점들의 "바닥 평면에서 카메라까지 높이"를 SfM 단위로 재고, `TRIPOD_HEIGHT_M`(1.4 m)과 나눈 값의 중앙값 = s. 지점 간 편차가 5%를 넘으면 경고.
3. **벽 방향(수평 회전):** 기준 지점(1번)의 room.json 방향에 맞춥니다. 각 지점의 HorizonNet 결과는 이미 벽 방향 정렬이 되어 있으므로(`pano_forward`), "SfM 방향 ↔ 지점 평면도 방향" 관계에서 수평 회전을 구하고 90° 단위로 정리합니다. 희소 점의 벽 법선 방향 분포로 검산.
4. **이동:** 기준 지점 카메라를 room.json의 그 지점 `camera_position`에 맞춥니다.
- 결과: 모든 지점의 방 좌표 위치·방향 + 스플랫에도 쓸 변환 하나.

**⑥ 지점 자동 배치 (`spot_poses.py`)**
- 지점별 위치를 지금 `merge.ts`가 쓰는 형식(90° 회전 + 2D 이동)으로 바꿉니다. 회전은 90° 단위로 반올림하고, 남는 각도(보통 몇 도)는 수치로 기록합니다.
- **검증 수치:** 배치 후 겹치는 벽들의 어긋남(평균·최대, m). 기준: 평균 10 cm 이하면 신뢰, 넘으면 "확인 필요".
- 웹 합치기 화면이 이 값을 **초기 배치로 사용**하고, 기존 자동 맞춤(`autoAlign`, `spot_align`)과 수동 맞춤은 예비로 남깁니다.

**⑥-1 구조 교정 (`structure.py`, `depth_fusion.py`)** — 12/23 추가, 3DGS보다 먼저 진행
- **(A) SfM 점 + 평면 맞추기 (기본, 가장 가벼움)**
  1. ⑤의 변환을 적용해 희소 점을 방 좌표로 옮깁니다.
  2. 수평 평면 RANSAC으로 바닥·천장을 찾고, 수직 평면 RANSAC으로 벽을 찾습니다. 벽 법선은 ⑤-3의 벽 방향(90° 단위)에 가까운 것만 남깁니다(Manhattan 가정, ㄷ자형은 벽 여러 개로 표현).
  3. 합친 평면도의 각 벽 선분과 가장 가까운 SfM 벽 평면을 짝짓고, 거리 차이(m)를 계산합니다. 천장 높이도 같은 방식으로 비교합니다.
  4. **교정 규칙:** 짝지은 평면의 점 수가 충분하고(기준값은 실험으로 정해 기록) 차이가 0.05~0.5 m이면 벽을 평면 쪽으로 옮깁니다. 0.5 m를 넘으면 자동으로 옮기지 않고 "확인 필요"로 표시합니다. 천장이 구간마다 다르면(불균일 천장) 구간별 높이를 기록합니다.
- **(B) 깊이 추정 + TSDF 융합 (A로 부족할 때)**
  - 흰 벽처럼 SfM 점이 적은 구간에서 A의 평면이 안 잡히면 사용합니다.
  - 등록된 프레임(큐브맵 면)마다 MoGe-2 깊이를 추정하고, SfM 희소 점과 비교해 프레임별 크기를 맞춘 뒤, SfM 카메라 위치로 TSDF에 융합합니다(Open3D). 복셀 크기 2~3 cm, 6 GB VRAM·16 GB RAM 기준으로 프레임 수를 조절합니다.
  - 융합 메시에서 A와 같은 방식으로 평면을 검출해 교정에 씁니다. 메시 자체는 웹에 보여 주지 않습니다.
- **(C) COLMAP 다중 뷰 스테레오(dense)** 는 무겁고 흰 벽·유리에 구멍이 생겨 기본 경로에서 제외합니다. A·B가 모두 실패하는 공간에서만 시험합니다.
- **공통 한계:** 유리창·거울은 어떤 방법이든 약합니다(반사가 "벽 뒤 공간"으로 잡힘). 유리 구간은 자동 교정하지 않고 수동 보정을 유지합니다.
- 결과는 room.json `structure` 필드(7절)에 기록하고, 교정 전 값도 남겨 되돌릴 수 있게 합니다.

**⑦ 3DGS 학습 (`splat_train.py`)** — 구조 작업(⑥-1) 이후 진행
- 입력: ③의 큐브맵 면 + 카메라(COLMAP 형식). Brush는 COLMAP 데이터를 바로 읽습니다.
- 6 GB VRAM 기준 시작값: 면 1024 px, 가우시안 수 상한(예: 150만 안팎), 반복 횟수는 품질과 시간을 보고 조정. 메모리 부족이면 해상도·상한부터 낮춤. **Brush CLI 옵션 이름은 사용하는 버전에서 확인.**
- 학습 시간·VRAM·가우시안 수를 기록(§10).

**⑧ 정리·압축 (`splat_post.py`)**
- ⑤의 변환을 적용한 좌표 기준으로, **room.json 바닥 다각형을 바깥으로 0.3 m 넓힌 범위 × 바닥~천장(+0.2 m)** 밖의 가우시안을 제거 → 창밖 풍경, 유리 반사로 생긴 유리 뒤 가짜 공간, 떠다니는 점 대부분이 빠집니다.
- 불투명도가 아주 낮은 것, 크기가 비정상적으로 큰 것 제거.
- splat-transform으로 **SOG 변환**(크기 대폭 감소). 목표: 방 하나당 20 MB 이하.
- 변환은 두 가지 중 하나: (가) 파일 자체에 변환을 굽기 (나) 원본 좌표로 두고 room.json에 변환을 저장해 웹에서 적용. **(나)를 기본**으로 하되, Spark가 물체 변환(회전) 시 시점 의존 색(SH)을 올바르게 처리하는지 **확인 필요**. 문제가 있으면 (가)로 바꾸거나 SH 차수를 낮춰 학습.

**⑨ 게시 (`publish.py`)**
- `outputs/<room_id>/scene.sog` 업로드, room.json에 `splat`·`recon` 필드 추가(7절).
- **Supabase 한도 주의:** 무료 저장 1 GB, 월 전송 5 GB, 파일 하나당 업로드 한도(무료 플랜 값 **확인 필요**). 스플랫은 데모용 방 몇 개로 제한합니다. 한도를 넘기면 오래된 스플랫부터 지웁니다.

### 5-3. 처리 위치와 시간
- 전부 **집 PC 로컬**에서 실행합니다(영상은 수 GB라 Supabase에 올리지 않음). Colab은 쓰지 않습니다.
- 첫 버전은 CLI로 사용자가 직접 실행합니다. P4에서 `import_360.py`가 영상을 감지하면 자동 실행하도록 붙입니다.
- 실행 중에는 방 워커와 GPU를 같이 씁니다. 재구성 중에는 방 워커를 잠시 멈추거나, 재구성을 방 작업이 없는 시간에 돌립니다.

---

## 6. 예비 경로 (실패해도 서비스가 멈추지 않게)

| 실패 | 대응 |
|---|---|
| SfM이 여러 조각으로 끊김 | 등록된 큰 조각만 사용 → 그 안의 지점만 SfM 위치, 나머지는 기존 방법. 다음 촬영 때 안내("흰 벽 구간은 천천히, 설비가 함께 보이게") |
| 지점 사진 등록 실패 | 해당 지점만 기존 방법(사진 맞춤 → 벽 투표 → 수동) |
| 크기 편차 5% 초과 | 경고 표시, 지점 위치는 쓰되 "확인 필요" |
| 3DGS 학습 실패·품질 불량 | 스플랫 없이 지점 위치만 게시. 웹은 기존 사진 질감(S1)과 "방 안에서 보기" 유지 |
| 웹에서 스플랫이 느림(T20 등) | 자동으로 기존 사진 질감 보기로 대체 |
| 영상 없음 | 지금과 완전히 같은 동작 (기능 플래그 꺼짐과 동일) |

---

## 7. 데이터 계약 (모두 "추가", CLAUDE.md §3 허용 범위)

**room.json 추가 필드**
```json
{
  "recon": {
    "method": "sfm_video",
    "recon_id": "20261224-lounge",
    "frames_used": 412, "frames_registered": 389,
    "scale_from": "tripod", "scale_spread": 0.021,
    "wall_residual_m": {"mean": 0.06, "max": 0.14},
    "tools": {"colmap": "<version>", "glomap": "<version or none>", "brush": "<version>"}
  },
  "spots": [
    {"id": "s1", "pose_source": "sfm|photo_align|walls|manual",
     "sfm_registered": true, "yaw_residual_deg": 1.8}
  ],
  "structure": {
    "method": "sfm_planes|depth_tsdf",
    "walls_adjusted": [{"wall_id": "w3", "shift_m": 0.12, "plane_points": 840}],
    "walls_flagged": [{"wall_id": "w7", "diff_m": 0.62, "reason": "too_far|glass|few_points"}],
    "ceiling_heights_m": [{"region": "main", "height": 2.71}],
    "before": {"polygon": "<교정 전 바닥 다각형>", "ceiling_height": 2.65}
  },
  "splat": {
    "path": "outputs/<room_id>/scene.sog", "format": "sog",
    "count": 1180000, "bytes": 17400000,
    "transform": {"scale": 0.412, "rotation_quat": [0, 0, 0, 1], "translation": [0, 0, 0]},
    "crop": {"polygon_margin_m": 0.3, "y_min": -0.05, "y_max": 2.95},
    "trained": {"iterations": 0, "seconds": 0, "max_vram_gb": 0}
  }
}
```
- 기존 `spots`(12/21 합치기 구현에서 쓰는 형식)에 필드만 더합니다. `merged_from`, `texture.panoramas[]`는 그대로.
- 원본 영상·프레임 경로는 room.json에 넣지 않습니다(집 PC 로컬 정보). `recon_id`로 `RP_RECON_DIR`의 폴더를 찾습니다.

**jobs (선택, P4에서 웹 요청을 받을 때만)**
- 현재 `jobs.type` 검사 조건은 3종만 허용(CLAUDE.md 12/21). 웹에서 재구성을 요청하려면 `supabase/004_recon.sql`로 `scene_recon`을 추가하거나, 기존 방식처럼 `room_layout` + `params.mode = "scene_recon"`을 씁니다. **어느 쪽으로 할지 §9에 기록.** 처음(P1~P3)은 CLI 실행이라 jobs를 쓰지 않습니다.

---

## 8. 웹 변경 (web = UI 전용)

| 위치 | 변경 |
|---|---|
| `web/src/room/merge.ts`, `merge-ui.ts` | 방에 `pose_source = sfm`인 지점이 있으면 그 위치를 **초기 배치**로 사용. 목록에 지점별 출처 표시(SfM / 사진 / 벽 / 수동). 검증 수치(벽 어긋남) 표시. 기존 자동·수동 기능은 그대로 |
| `web/src/room/splat-view.ts` (신규) | Spark `SparkRenderer` + `SplatMesh`로 `splat.path` 로드, `splat.transform` 적용. 기존 Three.js 장면에 함께 추가 → **가구 GLB와 스플랫이 같은 화면에서 깊이 순서대로 그려짐** |
| `web/src/room/walk.ts` (신규) | 자유 이동: 눈높이 1.5 m, 키보드(WASD) + 터치 조이스틱, 방 다각형 안에서만 이동(벽 충돌) |
| 가구 놓기 화면 | "실사 보기" 켜기/끄기. 켜면 스플랫 + 가구, 끄면 기존 셸(사진 질감). 가구 배치·충돌·통로 경고는 **항상 room.json 기준**(스플랫과 무관) |
| 성능 대체 | 첫 3초 평균 FPS가 20 미만이면 기존 보기로 자동 전환하고 안내 문구 표시. WebGL2 미지원이면 실사 보기 버튼 숨김 |
| 조명 | 고도화 계획 2단계 ① "조명 맞추기"(360 사진을 환경 맵으로)를 함께 넣으면 가구가 스플랫과 어울림. 이 경우 12/17의 "TRELLIS GLB metalness 0 강제" 우회를 재검토 |
| 의존성 | `@sparkjsdev/spark` 버전 고정. Three.js는 현재 0.187(Spark의 최소 지원 버전 이상인지 설치 시 확인) |

---

## 9. 단계별 진행과 통과 기준

| 단계 | 내용 | 통과 기준 | 중단 기준 |
|---|---|---|---|
| **P0 가능성 확인 (코딩 없음)** | 회의실·라운지 360 영상 촬영 → Studio에서 등장방형 MP4 → OOOSplat으로 처리 | 등록률 80% 이상, 라운지 날개까지 카메라 경로가 하나로 이어짐, 스플랫이 눈으로 볼 만함, 2060에서 처리 시간 기록 | 날개 구간이 계속 끊기면 → 촬영 규칙 조정 1회 → 그래도 안 되면 사용자와 재검토 |
| **P1 SfM + 지점 배치** | `frames`·`cubemap`·`sfm`·`register_spots`·`align`·`spot_poses` + 웹 초기 배치 | **대표이사실 (12/23 사용자 결정: 실측값이 없으므로 일관성 기준)**: ① 지점 방향 잔차 2° 이하 ② 지점끼리 겹치는 벽의 어긋남 10 cm 이하 ③ 지점별 배율 편차 5 % 이하. 참고(영상이 생기면): 회의실 3지점은 자동 합치기 결과와 10 cm / 2°, 라운지 6지점은 수동 합치기(room f2803d67)와 0.3 m | ②가 안 되면 원인 기록 후 P2로 넘어가되 3단계 자동화는 "부분 성공"으로 문서화 |
| **P1b 구조 교정 (12/23 추가, P2보다 먼저)** | `structure`(A) → 필요 시 `depth_fusion`(B) | **대표이사실 (일관성 기준)**: ① 교정 후 같은 벽을 여러 지점이 본 위치 차이가 교정 전보다 줄어듦 ② 천장 높이: SfM과 HorizonNet 차이 3 % 이하 ③ 기둥 오인 지점(022)이 자동으로 "확인 필요"로 표시됨 ④ 0.5 m 넘는 자동 이동 없음, 교정 전 값 보관 ⑤ 자동 교정된 벽마다 근거(평면 점 수·이동량)가 room.json에 남음. 한계: 일관성은 정확도를 보장하지 않음 → 절대 정확도는 회의실(실측 4.2 × 3.6 m, 3 % 이내) 영상이 생기면 확인. 라운지는 날개 폭(2.0 m) 오차 감소를 참고로 봄 | A·B 모두 개선이 없으면 교정 없이 지점 배치만 사용, 원인(흰 벽·유리 등) 기록 |
| **P2 3DGS 학습·정리** | `splat_train`·`splat_post`·`publish` | 회의실·라운지 SOG 각 20 MB 이하, 방 범위 밖 가우시안 제거 확인, 학습 시간·VRAM 기록 | 6 GB에서 학습 불가 → 해상도·상한을 낮춰 1회 재시도 → 그래도 안 되면 사용자와 재검토 |
| **P3 웹 실사 보기** | `splat-view`·`walk`·성능 대체 | 집 PC 브라우저에서 스플랫 + 가구 함께 표시, 자유 이동 30 FPS 안팎, 가구 위치가 스플랫 속 실제 바닥·벽과 맞음(눈으로 10 cm 수준) | — |
| **P4 자동화·평가** | `import_360.py`가 영상 감지 시 자동 실행, (선택) Media SDK로 `.insv` 변환, eval.md에 결과 추가 | "찍고 → 꽂고 → 기다리면 지점 배치 + 실사 보기까지 자동" | — |

**평가 추가 (eval.md)**
- 지점 배치 정확도: SfM 위치 vs 정답지(수동 합치기), 위치(m)·방향(°) 오차, 지점 등록률.
- 합친 방 크기: 기존 Q2 표에 "SfM 배치 후 합친 결과" 행 추가(라운지 9.6 × 18.4, 날개 2.0 m 기준).
- 실사 보기: 학습 시간, 가우시안 수, SOG 크기, 집 PC FPS. (선택) 학습에 안 쓴 프레임으로 화질 지표(PSNR).

---

## 10. 위험과 대응

| 위험 | 대응 |
|---|---|
| 흰 벽 복도에서 SfM 끊김 | 촬영 규칙(천천히, 설비 포함, 경로 닫기), 큐브맵 면 해상도, 루프 매칭. 끝까지 안 되면 그 구간만 기존 방법 |
| 흰 벽에서 평면이 안 잡힘(구조 교정) | A 대신 B(깊이 융합) 사용. 그래도 안 되면 그 벽은 교정하지 않음 |
| 자동 교정이 오히려 나빠짐 | 교정 전 값을 room.json에 보관, 0.5 m 초과 이동은 자동 적용 안 함, 웹에서 되돌리기 가능하게 |
| 유리창·유리벽 반사 | 방 범위로 자르기(⑧). 유리벽 너머가 실제 공간이면 그쪽은 남을 수 있음 → 시각 문제로만 기록 |
| 6 GB VRAM 부족 | 면 해상도·가우시안 상한 낮추기, 프레임 수 줄이기 |
| Windows용 도구 문제(GLOMAP 빌드, COLMAP 리그 기능) | 없으면 COLMAP 증분 맵핑 + 면 독립 등록으로 대체 |
| 파일 크기·Supabase 한도 | SOG 압축, 방 범위 자르기, 스플랫 있는 방 수 제한 |
| 웹 성능(T20 등) | FPS 기준 자동 대체. T20은 보기용이라 스플랫 없이도 기능은 그대로 |
| 사람·개인정보 | 혼자 촬영, 아래 면 버림, 사람이 크게 찍힌 프레임 제외, 결과 확인 후 게시 |
| 기존 데모 경로 손상 | 기능 플래그(`RECON_ENABLED`), 별도 브랜치에서 개발, 머지 전 기존 흐름 전체 재확인 |
| Studio 수동 내보내기 단계 | P4에서 Media SDK 자동 변환 검토(약관 확인 후) |

---

## 11. CLAUDE.md 반영 (Claude Code가 착수 시 기록)

- **§4:** Won't의 "Gaussian splatting/photoreal 3D" 제거 → 이 가이드를 근거로 "Should(고도화): 360 영상 SfM 지점 배치 + 3DGS 실사 보기" 추가. 계단·복층은 계속 범위 밖.
- **§9 (예시 문구):** "12/2x VIDEO SFM + 3DGS (user decision, docs/room-planner-3dgs-sfm-guide.md): one walk-through 360 video per space (ERP MP4 via Insta360 Studio, local only, never uploaded) -> COLMAP/GLOMAP SfM on cubemap faces (nadir dropped) -> tripod spots registered into the model -> one similarity transform (up from leveled video, scale from tripod height 1.4 m, yaw from spot pano_forward) -> spot poses seed the merge (existing auto/manual stay as fallback) -> structure correction: RANSAC planes on SfM points (fallback: MoGe-2 depth + TSDF fusion via Open3D) adjust walls/ceiling of the merged layout, before values kept -> later, optional: Brush 3DGS cropped to the room polygon, SOG via splat-transform, shown with Spark next to furniture GLBs. room.json stays the source of truth; nothing is measured from splats. Licenses: COLMAP/GLOMAP BSD-3, Brush Apache-2.0, Spark/splat-transform MIT, FFmpeg LGPL build. Feature flag RECON_ENABLED."
- **§3:** 외부 도구 목록(Open3D 추가), room.json `recon`·`structure`·`splat`·`spots[].pose_source` 필드 추가, (P4) jobs 종류.
- **§11:** 3DGS 관련 보류 항목 정리(이 가이드로 이동한 것 표시). 형상 정확도용 변형(2DGS 등)은 라이선스 확인 전까지 보류.

---

## 12. 착수 전 사용자에게 확인할 것

1. ~~착수 시점~~ → **확정(12/22): P0~P4 전부 지금 진행.**
2. **촬영 장비:** 셀카봉이나 모노포드가 있는지(머리 위 높이로 들고 걷기용).
3. **대상 공간:** 회의실(검증용) + ㄷ자 라운지(본 목표). 촬영 시간에 사람이 없는지. **P0 파일럿은 회의실 30초 영상으로 시작(12/22 합의):** 벽에서 1 m 떨어져 테이블 주위를 천천히 한 바퀴 → 가운데를 한 번 가로지르기 → 출발 지점으로 복귀. 라운지는 날개까지 들어갔다 나오도록 2~3분.
4. **Studio 내보내기:** 처음에는 사용자가 직접 등장방형 MP4로 내보내는 단계가 있어도 되는지.
5. **저장 공간:** 집 PC 디스크 여유(영상·프레임·학습 결과로 공간당 수 GB 예상), 스플랫을 게시할 방 개수.

---

## 12-1. 참고 링크
- OOOSplat: https://github.com/ooolabdev/ooosplat
- Brush: https://github.com/ArthurBrussee/brush
- gsplat (대안 학습 라이브러리, Apache-2.0): https://github.com/nerfstudio-project/gsplat
- COLMAP: https://github.com/colmap/colmap
- GLOMAP: https://github.com/colmap/glomap
- Spark: https://github.com/sparkjsdev/spark
- SuperSplat / splat-transform: https://github.com/playcanvas/supersplat , https://developer.playcanvas.com/user-manual/supersplat/
- 360-GS (방 레이아웃을 길잡이로 쓰는 실내 파노라마 3DGS, 방법 참고용): https://arxiv.org/abs/2402.00763
