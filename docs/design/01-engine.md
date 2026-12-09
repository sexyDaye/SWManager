# 01. 엔진 · 틱 루프 · 일시정지

## 목적
계정 하나 = `Worker` 하나(`swmanager/engine.py`). 스레드가 화면을 캡처하고 인식해서 **한 번에 한 가지 행동**을 합니다. 모든 기능(아레나·탐색·차원·탑…)은 Worker가 부르는 `*_cycle.tick(o, now)` 형태입니다.

## 파일 지도

| 파일 | 역할 |
|---|---|
| `engine.py` `Worker` | 틱 루프(`run` → `tick` → `_tick`), 일시정지/복구(`pause`, `check_recovery`, `resume`), 원격 요청 접수(`start_remote`), 기본 연속전투 판단(`plan`), 상태 출력(`status`) |
| `app.py` `Manager` | 계정별 Worker 생성·시작, 보고 루프, 긴급정지 |
| `control.py` | 재개/긴급정지 공통 처리 |
| `screen_hold.py` | "알 수 없는 화면" 허용 시간(전투 화면 300초, 빈 화면 60초) |

## Worker가 가진 사이클(속성)

| 속성 | 클래스 | 문서 |
|---|---|---|
| `arena_cycle` | `ArenaCycle` | [05](05-arena.md) |
| `exploration_cycle` | `ExplorationCycle` | [06](06-exploration.md) |
| `dimension_cycle` | `DimensionCycle` | [07](07-dimension.md) |
| `tower_cycle` | `TowerCycle` | [08](08-tower.md) |
| `world_cycle` | `WorldCycle` | [09](09-world-arena.md) |
| `activity` | `ActivityTransition` | [10](10-activity-remote.md) |
| `daily_cycle` | `DailyMissionCycle` | [14](14-daily-overlays.md) |

## `_tick` 처리 순서 (위에서 처리하면 아래는 실행 안 됨)

```
1. 일시정지 중이면 → check_recovery() 만 하고 끝
2. 화면 캡처 (frame_hook으로 1000x562 정규화 미리 계산)
3. 점령전 결과 오버레이(siege_overlay)            → [14]
4. 월드아레나: 시작 요청 처리 / 일일미션 / 활동 전환으로 이탈 / 진행 중 tick / 사전 확인   → [09]
5. recognize(image) → Observation(state, facts)
   ├ 아메리아 표시값 기록(record_ameria_snapshot)
   └ 탐색 남은 시간 계산(exploration_cycle.account_time)  ※표시용
6. 탑 정합(reconcile), 탑 패배 처리                   → [08]
7. 게임 시작화면(startup.handle)                      → [14]
8. 광고·프로모션 팝업 닫기(dungeon_promotion)
9. 아레나 날개 기록(record_wings)
10. 연속전투 계속 확인 팝업(battle_continue)
11. 원격 요청 시간 초과 검사
12. 진행 중 던전 인수(adopt_running_dungeon)
13. ── 기능 사이클 (우선순위 순) ──
    exploration_cycle.tick → recover_sale_home → dimension_cycle.consider_auto
    → activity.tick → dimension_cycle.tick → (던전 변경 티켓) → tower_cycle.tick
    → arena_cycle.tick
14. 알 수 없는 화면 처리 (unknown_grace 15초 / screen_hold 예외 → unknown_screen_persisted)
15. 로딩·전환 시간 초과 (loading_timeout / transition_timeout)
16. plan(o) → 연속전투 기본 행동 (판매·재시작·충전 …)   → [04]
```

> **순서를 바꾸면 우선순위가 바뀝니다.** 예: 탐색 tick이 아레나보다 먼저라서 탐색 COMPLETE 처리가 아레나 확인보다 앞섭니다(단, 탐색은 아레나 진행 중이면 스스로 양보).

## 공용 상태 (Worker 필드)

| 필드 | 의미 |
|---|---|
| `state`, `streak` | 직전 인식 상태와 같은 상태가 연속된 프레임 수(`stable_frames`=2 확인용) |
| `remote_ticket` | 진행 중인 던전 변경/구매 등 요청. `{'id','action','phase','expires','callback',...}`. `initial=True`면 자동 복귀용 |
| `operation` | 진행 중인 재화 작업(판매·구매). 끝나기 전 다른 입력 금지 |
| `expected` | 직전 입력 후 기대하는 다음 화면 집합 |
| `paused`, `reason` | 일시정지 여부/사유 |
| `crystal_blocked` | 크리스탈 부족으로 충전 차단 |

## 일시정지 · 자동 복구

- `pause(reason)` → 카톡 알림 + 관리자 카드 "중단".
- `check_recovery()`가 60초(`recovery_check_seconds`)마다 입력 없이 화면만 보고, **일시적인 사유**는 정상 화면이 확인되면 자동 재개합니다.

| 자동 복구되는 사유 (예) | 자동 복구 안 되는 사유 (사용자 확인 필요) |
|---|---|
| `unknown_screen_persisted`, `transition_timeout`, `loading_timeout`, `arena_navigation_unverified`, `remote_command_timeout`, `Insufficient crystals`, `exploration_screen_unverified`, `exploration_transition_unverified`, 탑 화면 미확인류, windows 창 문제류 | `user_pause`(manual_pause), 긴급정지, 미정산 구매/판매 존재, `sale_result_uncertain`, `macro_test_suspected`, `*_purchase_unverified` |

자주 보는 사유 의미:

| 사유 | 의미 / 먼저 볼 곳 |
|---|---|
| `unknown_screen_persisted` | 15초 이상 화면을 못 알아봄 → [02-vision](02-vision.md) "알 수 없는 화면 진단" |
| `transition_timeout` | 입력 후 기대 화면이 30초 내 안 나옴 |
| `arena_cycle_timeout` | 아레나 요청 20분 초과 → [05](05-arena.md) |
| `remote_command_timeout` | 던전 변경 등 요청이 만료 |
| `exploration_*` | [06](06-exploration.md) |

## 로그로 확인하는 법

`data-runtime/runtime.log` (UTF-8)

```
account3 observed=<state> facts={...} evidence={...}   ← 인식 결과(상태가 바뀔 때)
account3 action=<name> next={...}                      ← 입력
account3 paused: <reason>                              ← 정지
account3 normal screen verified; recovering from ...   ← 자동 복구
```

PowerShell 예: `Select-String -Path data-runtime\runtime.log -Pattern 'account3' | Select -Last 60`

## 자주 생긴 문제

- **정상 화면인데 정지** → 대부분 인식 문제. 정지 시 저장된 화면 `data-runtime/screens/<id>/*.png`를 인식기에 다시 넣어 재현합니다([02](02-vision.md)).
- **요청이 끝나지 않고 시간 초과** → 요청 완료 조건이 특정 화면(running 등)에만 걸려 있는 경우. 완료 조건에 "메인 화면 복귀"도 포함되는지 확인.
- **두 작업이 같은 화면을 두고 다툼** → 각 cycle의 "양보 조건"(phase, active, remote_ticket) 확인.

## 테스트
`tests/test_safety.py`(공용 Worker 픽스처 `SafetyTests`), `test_transitions_20261112.py`, `test_home_recovery.py`, `test_screen_check_20261109.py`
