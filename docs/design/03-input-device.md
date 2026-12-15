# 03. 입력 · 디바이스 · 캡처

## 목적
MuMu 에뮬레이터 화면을 캡처하고, 인식된 위치에 터치를 보냅니다. 계정마다 독립된 디바이스·잠금을 씁니다.

## 계정 ↔ 디바이스

| 계정 | ADB serial | MuMu 창 |
|---|---|---|
| account1 | 127.0.0.1:16384 | Android Device |
| account2 | 127.0.0.1:16416 | Android Device-1 |
| account3 | 127.0.0.1:16448 | Android Device-2 |

(정확한 값은 `manager-config.json` → `accounts[].serial`, `window.title_regex`)

## 파일 지도

| 파일 | 역할 |
|---|---|
| `rta_local/device.py` `MuMuDevice` | MuMu 직접 캡처(raw socket)/터치. 프리페치 캡처 |
| `rta_local/backend.py` `ManagerDevice` | 관리자용 래퍼: `capture/observe/tap/drag/scroll`, 긴급정지 확인 |
| `rta_local/renderer.py` `MuMuRenderer` | MuMu 렌더러 DLL 캡처, 비동기 재검증(`async_reverify`) |
| `swmanager/adb.py` | ADB 명령/재연결/진단 |
| `swmanager/windows_input.py` | (구) Windows 마우스 방식. `input_backend`가 `mumu_direct`면 사용 안 함 |
| `swmanager/lock.py` | 프로세스 잠금(`data-runtime/manager.lock`) — 관리자 중복 실행 방지 |

설정: `manager-config.json` → `input_backend: "mumu_direct"`, `adb_executable`, `mumu`.

## 입력 규칙
- 입력 전 **화면을 다시 확인**한 뒤 누릅니다(guarded input). 오래된 프레임으로 누르지 않습니다.
- 입력 간격(아레나·탐색 등 공통 패턴):
  - 화면이 바뀐 뒤 다음 입력: **1.0초**
  - 같은 화면 재입력: **1.5초** (눌린 화면이 0.8초쯤 남아 있음)
- 같은 버튼 반복 입력 제한(`SAME_TAP_REPEAT_SECONDS=3`)이 있는 동작이 있습니다.
- 긴급정지: GUI 버튼/F8 → 모든 입력 중단, 사용자가 재개해야 풀림.

## 속도 관련 설정
| 키 | 값 | 의미 |
|---|---|---|
| `poll_seconds` | 1 | 평상시 화면 확인 주기 |
| `active_poll_seconds` | 0.1 | 작업 중(요청·아레나·탐색 등) 빠른 주기 |
| `stable_frames` | 2 | 같은 상태가 2프레임 연속이면 확정 |

## 자주 생긴 문제
- 재기동을 백그라운드 작업에서 하면 관리자가 안 뜸 → 전면 실행 + 프로세스 확인.
- 월드아레나 렌더러 재검증이 동기식이라 멈춤 → `async_reverify`로 해결(11-11).

## 테스트
`test_renderer_binding_20261111.py`, `test_fast_transitions.py`

## 2026-11-26 프레임 지연(stale_frame) 조치 — 프리페치 프레임 수용 기준
사용자: "화면프레임지연 경고는 조치를해야지 왜자꾸 그대로 두는거야" (오늘 stale_frame 929회, 옥절 206회).
- **원인(측정)**: 옥절 describe 시작 시점의 프레임 나이 p50 525ms / p90 705ms. 정작 판독 시간은 p50 83ms였음.
  렌더러(공유 메모리) 캡처는 정상 사용 중이었음(09:03 'renderer capture verified').
  문제는 `MuMuDevice.capture()` 프리페치 구조:
  1. 루프는 캡처 직후 `prime_capture()`로 다음 프레임을 바로 미리 읽음.
  2. 다음 루프(약 0.5초 뒤)에 그 프레임을 씀.
  3. 수용 한도가 `min(.50, max_frame_age*.75)`=0.5초라 묵은 프레임이 그대로 쓰임.
  → 월드아레나 런타임 한도 `MAX_FRAME_AGE=.25`를 넘겨 프레임이 버려지고, 2초 지나면 stale_frame 경고.
  ADB 캡처(~0.5초) 시절에는 프리페치가 이득이었지만, 렌더러 캡처(수십 ms)에서는 새로 읽는 편이 훨씬 신선함.
- **변경 계획**: `capture()`가 최근 실제 읽기 시간의 지수평균(`read_ema`)을 기록함.
  프리페치 프레임 나이가 `read_ema + 0.10초`를 넘으면 버리고 새로 읽음(기존 0.5초 상한은 유지).
  - ADB 경로(읽기 ~0.5초)에서는 동작이 이전과 같음.
  - 렌더러 경로에서는 약 0.13초 넘게 묵은 프레임을 쓰지 않음.
  - 전 계정 공통(`ManagerDevice`·챌린지 `RendererDevice` 모두 `MuMuDevice.capture` 사용).
  - 통계: `metrics.read_ema_ms`, `stale_prefetch_dropped`.
- 진행: [x] 구현 09:08 (`rta_local/device.py`, 백업 `.bak-20261126-0915`)
  [x] 시험: test_prefetched_capture 7개(새 시험 2개: 묵은 프리페치 교체, ADB에서는 유지), renderer_binding, world_arena_live·world_arena 48개, fast_transitions 통과
  [x] 실전 반영: 09:09 재기동.
  [x] 재기동 후 측정: age_at_start p50이 525ms에서 253~309ms로 내려감(09:10~09:15).
      아직 한도(250ms) 근처이고, 남은 원인은 엔진 순서.
      엔진이 캡처 → 공성 오버레이·우편·일일 미션 검사 → 월드아레나 tick 순으로 돌아 ~0.2초가 더 붙음.
- **2단계(09:25)** `swmanager/world_arena_live.py` `tick()`(백업 `.bak-20261126-0920`):
  - 월드아레나 판독 직전에 프레임 나이가 0.12초를 넘으면 `device.capture()`로 새로 캡처해서 그 프레임으로 판독.
  - 탭 가드용 프레임도 갱신됨(`ManagerDevice.frame`).
  - 150프레임마다 로그: `world_arena frame age at tick ms p50/p90 recaptured=n/150 read_ema_ms dropped_prefetch`.
  - 시험: world_arena 전체 206개 중 실패 6건. 수정 전 코드에서도 같은 6건(screen 4, batch 1, day_rollover 1)이라 이번 변경과 무관.
  - [x] 09:21 재기동 후 확인(09:22): age_at_start p50/p90 **9/18ms**(전 525/705ms).
    - 렌더러 읽기 평균 3.8ms. 틱 시점 나이 p50 250ms → 150/150 재캡처.
    - 8판째 드래프트 confirm_pick·confirm_ban·confirm_leader가 거절 없이 통과(7판째엔 confirm_disabled 거절).
  - [ ] 전투 구간 stale_frame 0회 유지 확인(오늘 이후 횟수 비교)
- **3단계(09:26) 판독 시간 꼬리**:
  - 화면 나이는 해결됐지만 describe 처리 시간이 p50 33ms / p90 370ms / 최대 600~835ms.
  - 런타임 한도 0.25초가 '캡처 시각 기준'이라, 느린 10% 프레임은 판독이 끝나는 순간 이미 한도를 넘음.
  - `swmanager/world_arena_adapter.py`에 단계별 시간 기록 `_stage()`(백업 `.bak-20261126-0926`):
    targets·enemy_status·identify·health·ally_status. 기존 'describe timing' 로그 끝에 단계별 p50/p90이 붙음.
  - 시험: ally_status·wa_matchlog·world_arena_live·screen 51개 중 오류 4건. 수정 전에도 같은 screen 4건.
  - [x] 09:30 확인(이미 반영된 재기동): 단계별 p50/p90은 아래와 같음.

    | 단계 | p50 | p90 |
    |---|---|---|
    | enemy_status | 210ms | 250ms |
    | targets | 90ms | 110ms |
    | ally_status | 82ms | 144ms |
    | health | 6ms | — |
    | identify | 0ms | — |

    → 적 상태 아이콘 이름 매칭이 우리 턴의 모든 프레임에서 반복됨.
  - [x] 09:32 `rta_local/status_effects.py` `DebuffReader._cells`(백업 `.bak-20261126-0932`):
    - 아이콘 이름·남은 턴을 '우리 턴 1회 × 체력바 위치'로 1초 동안 재사용함.
      우리가 고르는 동안 적 상태는 바뀌지 않음. 체력바·빨간 디버프 칸·대상 매칭은 매 프레임 그대로 수행.
    - 키는 `rta_local/runner.py` `target_status`의 (경기, 턴 번호)이고, 우리 턴일 때만 적용됨.
    - 시험 `tests/test_status_cell_cache_20261126` 통과.
  - [ ] 다음 재기동 후 enemy_status p50 210ms → 수 ms, describe p90 < 150ms 확인
  - [ ] 남은 꼬리: targets 90ms(화살표 판독), ally_status 첫 프레임 140ms(턴당 1회) — 필요하면 다음 단계
    read_ema_ms가 크면(렌더러가 느리면) `_DLL_LOCK` 안의 RGB 변환을 잠금 밖으로 빼는 것을 검토.

## 2026-12-15 렌더러 첫 연결 검증: 움직이는 화면 (v1.9.2)
- 사용자 21:3x "여전히 반응속도 느리고 특정계정은 멈춰있는데 ?"
- 증상(1.9.1 재기동 직후 시험의탑 중):
  - 다에·희옥이 탭 직전마다 `waiting for user control: windows_frame_expired`를 냈다. 희옥 상자 화면 21:33:36 → 탭 21:34:00.
  - 로그: `MuMu VM 3/4 using ADB capture (OSError: MuMu renderer/ADB frame mismatch)`. 오늘 20~21시에만 9번.
- 원인:
  - 렌더러(공유 메모리, 수 ms)를 처음 연결할 때 ADB 화면 1장(읽는 데 약 0.4초)과 그 뒤 렌더러 화면 1장만 비교했다.
  - 시탑 전투처럼 화면이 움직이면 늘 달라 '불일치'가 되고, 60초 동안 ADB 캡처를 썼다.
  - ADB 캡처 + 판독으로 캡처→탭이 입력 프레임 한도 2초를 넘었다. 탭이 거부되고(안정 프레임 2장부터 다시) 같은 일이 반복됐다.
  - 주기 재확인(`_reverify`)에는 '움직이는 화면은 불일치 증거가 아님' 규칙이 이미 있었는데, 첫 연결에만 없었다.
- 변경(`rta_local/renderer.py` `read`):
  - 첫 비교가 틀리면 ADB 1장을 더 읽고 렌더러도 1장 더 찍는다.
  - 렌더러 화면이 앞 ADB 화면이나 바로 뒤 ADB 화면과 같으면 통과한다(같은 VM 화면과 일치해야 한다는 원칙 유지).
  - 둘 다 아니면 두 경우로 나눈다:
    - ADB 화면 자체가 움직이는 중이면 증명 불가(`RendererUnproven`)로 보고 5초 뒤 다시 시도한다(`UNPROVEN_RETRY_SECONDS`).
    - ADB 화면이 멈춰 있는데 렌더러가 다르면 지금처럼 불일치로 보고 60초 ADB를 쓴다.
- 시험: `tests/test_renderer_first_connect_20261215.py` 5개(움직임 5초 재시도, 뒤 화면 일치 통과, 사이 화면 일치 통과, 정지 화면 불일치 60초, 첫 일치는 ADB 1장). `test_renderer_binding_20261111` 오류 1건(월드아레나 바깥 화면)은 변경 전에도 같다.
