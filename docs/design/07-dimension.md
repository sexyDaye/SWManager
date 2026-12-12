# 07. 차원홀 (인페라스)

## 2026-11-17 월드아레나 중 완료 결과 정산

- 완료된 인페라스는 창부터 접지 않고 기존 `begin_exit`와 선택 판매 검증 경로로 정산한다. 이미 열린 미정리 보상 확인창은 아니오로 취소해 보상을 보존한다.
- 월드아레나가 정산을 소유하는 동안 차원 종료 단계에도 `DimensionCycle.tick`을 호출하여 판매 대상 0 확인, 던전 선택 및 일반 던전 복귀를 진행한다. 진행 중인 붉은 번개 전투는 기존 접기 정책을 유지한다.
- 일반 던전 복귀 시 붉은 번개를 노란 번개로 해석하지 않는다. 최근 확인한 노란 번개 50 이상일 때만 재개한다. 세 계정에 공통 적용하며 편성·지역·저장 던전은 보존한다.
- 원인·백업·시험·실제 옥절 복구 결과: [작업 기록](../../qa-native/rta-oxjeol-resume-20261117/REPORT.md).

## 목적
붉은 번개(차원홀 에너지)가 쌓이면 자동으로 인페라스 30회를 돌리고, 다 쓰면 원래 던전으로 돌아옵니다. 사용자가 지역을 골라 돌릴 수도 있습니다.

## 사용자 규칙

| 날짜 | 규칙 |
|---|---|
| 11-09 | 붉은 번개 **100 이상**이면 자동 인페라스 30회, 에너지가 다 될 때까지 반복 (`AUTO_START=100`, `RUN_COST=5`) |
| 11-09 | 일반 던전 진행 중이었다면 차원홀 먼저 → 끝나면 원래 던전 복귀 |
| 11-09 | 우선순위: 아레나 > 차원홀 > 일반던전. 아레나에 양보했다면 끝난 뒤 붉은 번개 5 이상이면 재개(`AUTO_RESUME=5`) |
| 11-09 | 판매 경고(6성 전설 룬/영웅 이상 보석·연마석)도 자동 '예' |
| 11-11 | 사용자 요청은 자동 차원 작업을 항상 대체 |

## 파일 지도

| 파일 | 역할 |
|---|---|
| `dimension.py` `DimensionCycle` | `consider_auto`(자동 시작 판단), `auto_ready`, `arena_first`, `start`, `decide`, `tick`, 종료(`begin_exit`: 판매 → 월드맵 → 던전 복귀) |
| `dimension.py` `DimensionVision` | 차원 화면 인식, 마을 붉은 번개(`home_resources`) |
| `dimension_drops.py` | 지역별 드롭 기록(`data-runtime/dimension-drops.json`) |
| `rta_local/entry.py` `background_dimension` | 월드아레나 중 배경 차원 처리 |

## 흐름
```
마을, 붉은 번개 ≥100, 다른 작업 없음 → consider_auto → start('inferas')
 → 차원 탭 → 지역 선택(스크롤) → 5단계 30회 시작 (dimension_running)
 → 30/30: 아레나 우선 조건이면 exit(resume_after_arena) / 에너지≥5면 다시하기 / 아니면 exit
 → exit_sale(룬 판매) → exit_route(월드맵) → 아레나 점검 → `dungeon` 플래그 던전 재진입
```

## 저장값
`dimension_task`(enabled, phase, regions, index, automatic…), `red_energy_snapshot`, `user_dungeon_priority`, `dungeon_change_pending`

## 로그로 확인
`dimension action=...`, `observed=dimension_running`, `dimension_finished`

## 자주 생긴 문제
- 지역 목록 스크롤 없음 → `ManagerDevice.scroll` 추가(11-09).
- 준비 화면 `prep_cancel` 점수 .960~.965 → 임계값 .95.
- 홈에서 붉은 번개를 못 읽으면 자동 시작 안 됨 → `home_resources` 확인.
- 차원 결과창 "룬 가득 참"은 아직 별도 구분 없음.
- 11-13 게임이 30회 체크 해제 → 버튼 "5x10"을 OCR이 못 읽어 `dimension_observing` 3분 → 정지. 선두 5 + "5x30" 없음 = ×10으로 판정 → `dimension_set_thirty` 1회(3초 대기).

- 11-13 월드아레나 동안 뒤에 둔 인페라스가 붉은 번개 부족으로 끝남 → 마을 복귀 후 자동 던전 복귀 요청(`initial` 티켓)이 결과창을 열고 그대로 대기. 결과 정산(`begin_exit`)이 자동 티켓보다 우선하도록 수정(사용자 던전 변경 요청은 그대로 존중). 테스트 `test_lobby_badge_20261113.BackgroundInferasResult`

## 테스트
`test_dimension_policy.py`, `test_dimension_auto_20261109.py`, `test_dimension.py`
상세 작업 기록: `docs/dimension-auto-and-kakao.md`

## 차원 아레나 동안 인페라스 백그라운드 유지 (2026-11-14)

- 사용자 명시: 인페라스 30회 중 카톡 전체 차원아레나를 요청하면 전투를 중단하지 않고 진행창만 최소화한다. 차원 아레나 후 같은 인페라스 창으로 돌아와 이어서 관리한다. 모든 계정 공통 규칙이다.
- `dimension_arena` 명시 요청 동안 `dimension_task`의 활성·inflight·시작 시각·지역·진행 횟수를 유지한다. 차원 아레나가 화면을 사용하는 동안 `DimensionCycle.tick()`은 창을 다시 열거나 unknown 타이머를 소비하지 않는다.
- 차원 아레나 반환 단계에서 기존 `DimensionCycle.tick()`의 검증된 마을/시설/연속전투 열기 경로를 사용한다. 저장한 시작 시각·지역이 같은 작업만 복귀하며, 이미 새 작업으로 바뀌었다면 과거 작업을 강제로 열지 않는다.
- 배경에서 30회 완료 또는 에너지 부족으로 종료됐다면 결과창을 확인한 뒤 기존 정산 경로로 넘긴다. 횟수 초기화나 중지·새 30회 시작으로 가장하지 않는다.
- 검증·운영 적용 기록: `qa-native/darena-inferas-background-20261114/REPORT.md`.

- 운영 검증 완료(11-14): 전체 요청 재실행 후 세 계정 모두 차원 아레나 날개 0개·원격 요청 `succeeded`. 희옥은 기존 인페라스 22회에서 창 접기 → 같은 작업의 24회 진행창 복귀 → 25회 진행을 확인했다. 작업 시작 식별자·횟수 보존, 강제 중지/재시작 없음. 관련 80개 시험 통과, 적용 후 새 예외·관리 정지 0건.

## 2026-11-18 축복 완료 상태에서도 붉은번개 100+ 인페라스

| 날짜 | 사용자 규칙 |
|---|---|
| 2026-11-18 | 마을 대기 중 붉은번개 100 이상이면 고대던전(인페라스) 30회 자동 진행. 아메리아 축복 '완료' 상태가 막지 않는다. |

- 원인: engine 틱의 `not blessing_mode.managed(self)` 가 `phase='completed'` 까지 막음(1·2·3번 모두 완료 상태로 남아 있었음). 수정: `blessing_mode.consuming(self)` 로 교체(두 곳).
- 시험: `tests/test_crystal_policy_20261118.py::RedEnergyInferas` (3계정, 100 → 시작 / 99·소진 중 → 미시작), `tests/test_blessing_mode_20261116.py` 갱신.
- 상세·시험 결과: `docs/crystal-off-and-fixes-20261118.md`.

## 2026-11-19 인페라스 진행 중에도 아레나 우선
- 10분 점검으로 마을에 나왔을 때 날개 5개 이상이면 인페라스 창을 다시 열지 않고 자동 아레나 요청 → 날개 소모 → 인페라스 창 재오픈(배치는 배경 진행). 이전에는 배치 시작·종료 때만 아레나 우선을 봤음(1번 19:07·19:10 날개 7개 무시). 시험 `tests/test_arena_first_inferas_20261119.py`.

## 2026-11-19 시작 전 인페라스와 차원아레나 요청
- 자동 인페라스가 준비 화면(시작 전)일 때 차원아레나가 요청되면 인페라스가 준비 취소→목록·차원홀 닫기 후 종료하고(`resume_after_arena`), 차원아레나가 마을에서 진행. 이미 진행 중인 배치는 기존처럼 배경 유지. 이전에는 서로 대기(교착). 시험 `tests/test_arena_first_inferas_20261119.py`.

## 2026-11-26 19:30 — 붉은번개 부족 시 '충전하시겠습니까?' 창(옥절, 3계정 공통 수정)
- 사용자: "차원홀에너지는 부족하다고하면 아니요하고 닫아야지".
- 경과(옥절):
  - 18:43 `dimension_screen_unverified` 정지 → 19:08 복구.
  - 마을의 붉은번개는 **3**(1회 비용 5)인데, 남아 있던 차원 작업이 인페라스를 다시 열었음.
  - 5단계 '전투'를 누르자 '차원홀 에너지가 부족합니다. 지금 바로 충전하시겠습니까? 예/아니오' 창이 뜸(state `unknown`, sale_yes .9999·sale_no .9998·sale_question .87).
  - 19:11 재기동 뒤 19:14 월드아레나 입장 정지 → 다른 세션이 '아니오'로 닫음.
  - 구매는 없었음.
- 변경(`swmanager/dimension.py`, 백업 `.bak-20261126-1930`):
  - `red_short(f)`: 현재 화면, 또는 15분 이내 마을에서 읽은 붉은번개가 5 미만인지 확인함.
  - `dimension_list`의 5단계 '전투'·`dimension_preparation`의 '시작' 전에 부족하면 시작하지 않고 `begin_exit`(정산 → 던전 복귀)로 넘어감. 목록 닫기 또는 준비 취소. exit_reason `red_energy_short_before_start`. 드롭 조사(inspect_only)는 제외.
  - `charge_prompt(o)`: 판매 질문이 아닌 예/아니오 창(unknown, 예·아니오 ≥ .99, 판매 질문 < .98)을 판정함.
    - 우리가 '전투'·'시작'을 누른 지 120초 이내이거나 작업 단계가 navigate·starting·retry이면 **'아니오' [586,340]**(`dimension_decline_charge`)를 누름.
    - 이어서 정산·종료함. exit_reason `red_energy_charge_prompt_declined`.
    - 진행 중(running) 배치에서는 누르지 않음.
- 변경(`swmanager/engine.py` 복구): `dimension_screen_unverified` 정지 중에도 이 창이면 복구 가능한 화면으로 봄. 재개 후 '아니오'로 처리함.
- 사용자 규칙(크리스탈 자동 사용 금지)과 맞음: 충전 창에서는 '예'를 절대 누르지 않음.
- 시험: `tests/test_autooff_charge_prompt_20261126.py`
  - 붉은번개 3 → 목록 닫기.
  - 5·120·모름 → 시작.
  - 1시간 지난 값은 무시.
  - 준비 화면 취소.
  - 3계정 '아니오'.
  - 판매 질문·진행 중 배치는 누르지 않음.
  - `test_dimension*`·`test_lobby_badge`·`test_crystal_policy` 통과.
- 남은 것: 월드아레나 입장 경로(`rta_local/entry.py`)에서도 같은 창을 '아니오'로 닫기 → 다른 세션에 요청(`DimensionCycle.charge_prompt(o)` 재사용 가능).
- 반영: 다음 재기동(다른 세션 담당).

## 2026-12-02 22:25 — 준비 화면에서 '시작 결과 모름'으로 영구 대기(다에, 3계정 공통 수정)
- 경과(다에):
  - 붉은번개 배치가 창을 숨긴 사이 끝났다(붉은번개 7 남음, `count 2`).
  - 21:27 다시 열기 경로가 지역 → 5단계 → 준비 화면까지 갔다.
  - 그런데 작업에 `inflight=True`가 남아 있어 '시작 결과 모름: 관찰만'으로 None만 반환했다. 21:27~22:25 준비 화면에서 계속 대기했다.
  - 붉은번개 7은 1회 비용 5 이상이라 `red_short`에도 걸리지 않았다.
- 변경(`swmanager/dimension.py`, 백업 `.bak-20261202-2215`):
  - 준비 화면에서 inflight일 때 그 화면을 본 시각(`prep_inflight_since`)과 우리의 마지막 '시작' 탭 시각(`start_tap_at`, 새로 기록) 중 늦은 쪽에서 180초가 지나면 이렇게 처리한다:
    - inflight를 해제하고 준비 화면을 취소한다.
    - 정산 → 종료(`exit_reason stale_inflight_on_preparation`).
    - 새 시작은 하지 않는다. 붉은번개 100 이상이면 자동 규칙이 다시 시작한다.
  - 타이머는 준비·관찰 이외의 차원 화면을 보면 지운다.
  - 기존 원칙 "시작 결과 모름 → 다시 누르지 않음"은 유지한다. 처음 본 순간과 180초 안에는 그대로 대기한다.
- 시험: `tests/test_autooff_charge_prompt_20261126.py`
  - 오래된 inflight: 처음엔 대기 → 3분 뒤 취소.
  - 방금 누른 시작은 대기.
  - `test_dimension*`·`test_arena_first_inferas` 67개 통과.
- 반영: 22:25 관리자 재기동. 확인은 아래 줄.

## 2026-12-02 23:15 — 재기동 뒤 일반 던전 판매창을 끝난 인페라스 작업이 막음(다에, 3계정 공통 수정)
- 사용자 맥락: 23:0x "여기서 고쳐줘"(리플레이 수집 막힘). 수집기 상점 광고는 23:06 다른 작업자(Codex)가 고침 → 옥절·희옥 23:08부터 녹화 확인. 다에는 아래 관리자 문제로 계속 멈춤.
- 경과(다에):
  - 19:56 자동 인페라스 시작, 22:21:49 `dimension_running count 1, red_energy 5`(1회 비용 5) → 배치는 곧 끝났지만 작업은 `phase running, inflight True`로 남음.
  - 22:50 아레나 날개 소모(drain)가 완료된 연속전투(용던 심연 Hard 30/30) 아이콘을 눌러 판매 선택(`sell_select`, 대상 1)까지 진행.
  - 22:53 관리자 재기동(이 세션) → 아레나 drain 단계가 사라짐 → 판매 선택 화면의 주인이 없음. 차원 작업이 활성·비종료라 이 화면을 '모르는 화면'으로 잡음.
  - 22:54 수집기 정지 → 23:05:15 재개 → **1초 만에** `dimension_screen_unverified` 정지: 모르는 화면 타이머(`unknown_since`)가 재기동 직후 22:53에 시작돼 정지 시간까지 셌음.
  - 판매 기록(operations)은 미확정 0건 — 확인 탭 전이라 금전·판매 불확실성 없음.
- 원인 2개(세 계정 공통 코드):
  1. 모르는 화면 타이머가 정지·재기동 공백을 포함한다 → 재개하자마자 정지.
  2. 차원 작업이 활성·비종료일 때 일반 던전 판매 화면(`finished/sold/sell_select/sell_confirm/sale_warning`)을 아무도 맡지 않는다(종료 중일 때만 공통 판매 엔진에 넘김).
- 계획:
  - [x] `dimension.py`: 모르는 화면 타이머는 마지막으로 본 지 60초가 넘으면 새로 시작(정지·재기동·접힘 공백 제외).
  - [x] `dimension.py`: 비종료 상태에서 판매 화면 + 거래 진행·미확정 없음 + **배치가 끝났음이 확실**(마지막 붉은번개 판독 시각부터 (남은 회차+1)×3분 경과)일 때만 `begin_exit`(`exit_reason normal_reward_after_batch`) → 기존 종료 경로의 공통 판매 엔진·일반 던전 복귀. 판독이 없거나 배치가 아직 돌 수 있으면 지금처럼 대기·정지.
  - [x] `engine.py` 자동 복구: 같은 조건의 판매 화면이면 `dimension_screen_unverified` 정지에서 복구 가능.
  - [x] 시험(세 계정), 관련 차원 시험, 관리자 반영(판매·월드아레나 진행 없음 확인), 다에 실제 판매 → 던전 복귀 확인.
- 백업: `swmanager/dimension.py.bak-20261202-2315`, `swmanager/engine.py.bak-20261202-2315`, 이 문서 `.bak-20261202-2315`.
- 변경:
  - `DimensionCycle.batch_over()`(신규): 활성·비종료·`phase running`이고 마지막 붉은번개 판독(`red_energy`, `energy_updated`)이 있을 때, 판독 뒤 `(red//5 + 1) × 180초`가 지났으면 참. 판독이 없으면 거짓.
  - `tick` 모르는 화면 경로: 판매 화면이고 `batch_over()`면 `begin_exit` + `exit_reason normal_reward_after_batch` → `False` 반환(공통 판매 엔진). 거래 진행·미확정이 있으면 그 앞 분기에서 지금처럼 대기.
  - 타이머: `unknown_seen`(마지막으로 모르는 화면을 본 시각)을 두고, 60초 넘게 비었으면 `unknown_since`를 새로 시작.
  - `engine.py` `dimension_recoverable`: 판매 화면 + `batch_over()`면 `dimension_screen_unverified` 정지에서 복구.
- 시험: `tests/test_dimension_normal_reward_20261202.py` 5개(세 계정: 끝난 배치 → 판매 엔진·종료, 진행 가능/판독 없음/탐색 단계/3분 안 → 대기, 거래 진행 중 → 우선, 정지 공백 제외 타이머·3분 관찰 시 정지, 자동 복구는 끝난 배치만) 통과. 관련 차원·복구·판매 시험 13개 모듈 155건 중 153 통과, 실패 2건(`test_safety` `test_ambiguous_screens_are_unknown`·`test_record_failure_blocks_purchase_before_tap`)은 변경 전 코드에서도 같음(기존). 시험 전후 HOLD 파일 없음.
- 반영: 23:16:16 관리자 재기동(미확정 거래 0, 월드아레나 요청 없음, 세 계정 수집기 정지 상태 — 정지 유지 확인).
- 실제 확인(다에, 완료): 23:17:18 수집기가 관리를 재개 → 23:17:19 `Inferas batch over (red 5 read 55 min ago); sell_select goes to the shared sale engine` → 판매·확인(operations `2b5b6e7c…` confirmed, 미확정 0) → 남은 대상 0 확인 → 아레나 확인 → 마을 → 탐색 확인 → 23:18:19 죽던 심연 하드 30회 running(번개 202→194, 충전·구매 없음). 차원 작업 `phase exited, exit_reason normal_reward_after_batch, normal_dungeon_restored dragon`. 옥절·희옥은 수집 녹화 중이라 이 경로를 타지 않음(코드·시험은 세 계정 공통).

## 2026-12-06 12:31 — 인페라스 진행 중 '던전 자동 복귀' 표가 시한 초과로 계정 정지(희옥, 세 계정 공통 수정)

- 사용자 14:1x "희옥 조치해".
- 증상: 희옥 12:36:09 `paused: remote_command_timeout`, 14:21까지 약 1시간 45분 정지. 같은 모양이 12-02 22:02 희옥(인페라스 진행 중 시한 초과)에도 있었음.
- 원인(로그 순서):
  - 12:30:55 인페라스 10분 점검으로 창을 접음(`dimension_peek_home`) → 마을 → 탐색 확인 → 12:31:06 마을.
  - 이때 게임 접속 순서(아레나 단계, '나중에 다시')의 아레나 요청이 마을을 맡고 있어 인페라스는 마을을 양보(`a.request` → `False`)했고, 아레나도 처리하지 않음.
  - 그래서 엔진의 '던전 자동 복귀'(local idle, `initial` 표, 5분 시한)가 12:31:08 `initial dungeon entry requested: death` → `open_repeat`.
  - 열린 창은 진행 중인 인페라스(`dimension_running`). 인페라스가 화면을 맡아 표는 진척 없이 남았고, 12:36:09 시한 초과로 정지.
  - `remote_command_timeout` 자동 복구는 마을 화면에서만 동작해서 인페라스 화면에 선 희옥은 풀리지 않음.
- 변경(`swmanager/engine.py`, 시한 확인 바로 앞):
  - `initial` 표(사용자 명령이 아닌 자동 복귀)가 있고, 화면이 `dimension_*`이며, 인페라스 작업이 활성·비종료이고, 거래 진행·미확정이 없으면 표를 취소(`finish_remote('cancelled','인페라스 진행 중 · 던전 자동 복귀 취소')`, 로그 `Inferas batch owns the screen (...); idle dungeon return cancelled`).
  - 사용자 던전 명령(비 initial)은 지금처럼 시한·정지 유지. 인페라스 작업이 없으면 영향 없음.
  - 인페라스가 끝나면 기존 종료 경로가 일반 던전으로 복귀함(아래 실제 확인).
- 백업: `swmanager/engine.py.bak-20261206-1420`, `qa-native/inferas-initial-ticket-20261206/before/engine.py`, 이 문서 `.bak-20261206-1425`.
- 시험: `tests/test_inferas_initial_ticket_20261206.py` 3개.
  - 세 계정: 인페라스 진행 화면 + 시한 지난 initial 표 → 정지 없음·표 취소·배치 유지.
  - 사용자 던전 명령은 시한 초과 정지 유지.
  - 인페라스 작업 없으면 취소하지 않음.
  - 수정 전 코드에서 세 계정 모두 실패, 수정 뒤 통과.
  - 관련 18개 모듈: `test_initial_entry`의 실제 화면 진입 1건과 `test_safety`의 2건이 실패하나, 수정 전 코드에서도 같음(기존 실패: 아레나 마을 경로, 템플릿 파일 없음). 시험 전후 HOLD 파일 없음.
- 반영: 14:21:32 관리자 재기동(explorer, 거래·월드아레나 진행 없음 확인). 14:21:37~39 세 계정 `banner watch started`.
- 실제 진행(희옥):
  - 14:21:43 재기동이 정지를 풀자 인페라스가 이미 끝나 있었음(결과 화면, 붉은번개 부족).
  - 판매 1건 confirmed, 남은 대상 0 → 인페라스 결과 닫기 → 월드맵.
  - 14:22:00 죽던 심연 하드 30회 시작(번개 83, 충전·구매 없음) → 14:22:12 연속전투 메뉴에서 탐색 확인(8시간 진행 중) → 접기.
  - 14:22:22 `queue_command account3 resume` 성공.
- 남은 확인:
  - [ ] 다음에 인페라스가 진행 중일 때 같은 순서가 오면 로그 `idle dungeon return cancelled`가 뜨고 정지가 없는지(세 계정).
  - [ ] 근본 순서 검토: 아레나 요청(날개 0)이 마을을 붙잡고 아무것도 하지 않아 자동 복귀가 끼어드는 경로. 지금은 표 취소로 막음.

## 2026-12-09 13:44 게임 계정별 자동 지역 (설계 36)
- 사용자: "훈익은 붉은번개 제일윗던전 룬파밍 30회에 거인의던전위주로". `consider_auto`의 자동 지역을 계정 설정 `dimension_auto_region`(없으면 인페라스 `inferath`)으로 함. 3번 창 훈익 = `karzhan`(목록 맨 위, 포효하는 야수의 숲 5단계 30회), 끝나면 `dungeon` 플래그(훈익 = `giant` 거인의 던전)로 복귀.
- 시험 `tests/test_game_identity_20261209.py` IdentityDimension 2개. 백업 `swmanager/dimension.py.bak-20261209-1340`.

## 2026-12-09 20:58 시탑 중 차원 30회 완료 → 다시 돌리지 않음 (훈익, 사용자 "왜 다시 돌리지않고 시탑만들어가니")
- 사실: 시탑(노말 71~80층)이 앞에서 돌고, 포효하는 야수의 숲 5단계가 뒤에서 돌았다. 30회가 끝나자 시탑이 결과를 열어 선택 판매했다. 엔진이 '다시하기'를 눌렀지만 차원 관리가 준비 화면을 취소하고 결과를 닫았다(`exit_reason: arena_priority`, 붉은번개 452 남음).
- 원인: 30회가 끝날 때 일반 아레나 확인 시각이 지나 있으면 '아레나 먼저'로 정리하고 나온다(`arena_first`). 그런데 시탑이 화면을 잡고 있으면 아레나는 돌지 않는다(engine: 시탑이 `suspended_by='arena'`일 때만 아레나 tick). 자동 차원 재개는 마을에서만 되므로 시탑이 끝날 때까지 붉은번개가 놀았다.
- 수정(`dimension.py` `arena_first`): 시탑이 진행 중이고 아레나에 양보한 상태가 아니면 아레나 우선이 아니다. 이 경우 붉은번개가 남아 있으면 바로 '다시하기'로 다음 30회를 돈다. 아레나가 실제로 화면을 잡은 경우(`suspended_by='arena'`)는 기존대로 아레나 먼저.
- 시험: `tests/test_dimension_policy.py` 새 1개(수정 전 실패 확인). 차원·시탑 시험 87개 중 실패 1개(`test_skill_tower_20261115`)는 변경 전에도 실패했다.
- 이번 건: 이미 정리되어 나온 배치는 시탑이 끝나고 마을로 돌아오면 재개한다(`resume_after_arena`). 다음 배치부터 시탑 중에도 이어서 돈다. v1.3.9.

## 2026-12-11 09:0x — 붉은번개 '화면 확인 필요' 멈춤 두 가지 (v1.4.10, 세 계정)
- 사용자: "근데 칸다소바 게임화면 확인이 필요하다는데"
- 어제·오늘 `dimension_screen_unverified` 멈춤을 모아 보았다: 12-10 다에 15:49, 옥절 12:46·16:06, 희옥/훈익 21:28·22:06, 12-11 칸다소바 09:03.
  - 21:28·22:06은 사용자가 3번 창을 직접 조작하던 때다. 12:46은 일반 던전 진행 중에 일어났고 따로 보지 않았다.
- **① 팔 것 없는 빠져나가기가 던전 지도에서 대기 (12-11 09:03 칸다소바)**
  - 어제 끝나지 않은 카르잔 기록(`inflight`)이 남아, 08:59:34 준비 화면에서 '오래된 시작'으로 보고 닫고 빠져나갔다(`stale_inflight_on_preparation`).
  - 빠져나가는 길이 판매 확인(`sale_verified`)을 전제로 되어 있었다: 지역 목록 → 결과 닫기 → 마을 → 연속전투 메뉴 → 던전 지도.
  - 팔 보상이 없으니 지도에서 180초 기다린 뒤 멈췄다.
  - 수정: `NO_SALE_EXITS`(오래된 시작 정리, 시작 전 붉은번개 부족)은 판매 확인 없이 '월드맵' 탭으로 나가 끝낸다. 배치 뒤 빠져나가기(`red_energy_exhausted` 등)는 예전처럼 판매를 기다린다.
- **② 준비 화면 제목이 채팅 알림에 가려짐 (12-10 16:03 옥절, 15:46 다에도 같은 모양)**
  - 5단계를 누른 뒤 준비 화면의 VS·전투취소·5x30은 맞았다. 그런데 제목 '타오르는 지옥의 대지 - 5단계'가 맨 위 채팅 알림 줄에 가려졌다(제목 그림 .80~.87, OCR 빈칸).
  - 그래서 '확인 중'으로 3분을 보낸 뒤 멈췄다. 저장된 다에 화면은 지금 코드로 정상 판독되므로, 당시에도 채팅이 가렸던 것으로 본다.
  - 수정: 화면 판독은 제목 없는 준비 화면을 `preparation_untitled`로 알린다. 봇이 **확인된 지역 목록에서 직접 5단계를 누른 지 5분 안**(`chose_five`, 같은 지역)일 때만 그 지역으로 보고 시작한다.
  - 빠져나가는 중이면 지역과 관계없이 '전투취소'를 누른다. 다른 경우(직접 누르지 않음·오래됨·다른 지역)는 예전처럼 기다린다.
- **검증**: `tests/test_dimension_no_sale_exit_20261211.py` 7건(실제 채팅 가림 화면 1장 포함). 차원 시험 59건 통과.
- **남은 확인**
  - [ ] 재기동 뒤 칸다소바 카르잔 30회 정상 시작(붉은번개 146).
  - [ ] 다음 채팅 가림 때 `dimension_start` 진행.

## 2026-12-12 13:44 — 룬 가득 찬 인페라스 결과 판매 뒤 3시간 멈춤(옥절, 세 계정 공통 수정 · v1.4.17)

- 사용자: "옥절 룬정리해도 계속 저러네 .."
- 경과:
  - 13:44 인페라스 5단계 연속전투가 룬 가득(rune_full)으로 멈춤. 결과창에서 선택판매(대상 1) → 판매 확인 → 판매 경고 '예'까지 정상.
  - 판매 뒤 화면이 같은 창의 붉은번개 결과(`dimension_finished`)로 읽혔다. 판매 엔진은 `sold`만 기다려 30초 뒤 `transition_timeout`으로 멈췄다.
  - 판매 기록은 'uncertain'으로 남았다. 멈춤 자동 복구는 '구매·판매 확인 필요'라 재시작하지 않았다(13:55~16:00).
  - 16:24 재기동 뒤에는 룬 각인 확인 창에서 `promotion_during_unresolved_operation`으로 멈췄다. 16:57 상태 리셋도 기록을 지우지 않아 `reset_kept_unresolved_operation`으로 멈췄다.
  - 룬을 정리해도 이 판매 기록이 남아 계속 멈췄다.
- 수정:
  1. `engine.py` 판매 확인: 판매 뒤 `dimension_finished`도 `finished/sold`처럼 받아 선택창을 열고, 판매 대상 0을 확인한다(같은 보상 칸·같은 선택 버튼).
     - 대상이 남아 있으면 기존대로 `sale_result_uncertain`으로 멈춘다.
  2. `engine.py`: 확인 뒤 '취소'가 돌아가는 화면이 `dimension_finished`이면 `finished_no_sale` 확인으로 인정한다. 다음 화면부터는 인페라스·룬 보관 담당이 처리한다.
     - 수정 1만 넣었을 때 재현 시험에서 이 단계가 같은 방식으로 시간 초과했다.
  3. `state_reset.py`: 상태 리셋 때 보상·판매 화면이 아니면 판매 전용 미확인 기록을 '미검증'으로 보관하고 리셋한다(명시 요청 때의 기존 규칙 `retire_stale_sale_on_request`와 같음). 구매 기록은 건드리지 않는다.
- 검증:
  - 시험 `tests/test_dimension_sale_verify_20261212.py` 4개(세 계정). 수정 전 2개 실패를 확인했다.
  - 판매·차원·레이드·경고 관련 107개 중 2개 오류는 수정 전에도 같음(`test_safety` 템플릿 파일 없음·DB 닫힘).
- 운영: 옥절의 13:44 판매 기록(a3653cd4…)은 보상 화면이 이미 없어, 같은 규칙으로 '미검증' 보관하고 재개했다.
