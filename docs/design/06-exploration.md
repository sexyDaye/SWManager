# 06. 탐색전투

## 목적
모든 계정에서 **탐색전투(레이드 5단계, 8시간)** 를 항상 돌립니다. COMPLETE되면 보상(룬) 정리 → 다시 8시간 시작. 남은 시간을 관리자·카톡에 표시합니다.

## 사용자 규칙

- 2026-11-17: 아침 기동 관리 순서는 탐색 정리·재시작/현재 상태 확인이 죽던과 아레나보다 우선한다. 이 단계에서만 자동 아레나 양보를 막는다. 명시적 사용자 아레나 요청·거래·정지는 보존한다. [기록](../../qa-native/morning-order-20261117/REPORT.md).

- 2026-11-16 시탑 전투/전환 화면은 배경 탐색 미인식 시간에 포함하지 않는다. 기존 탐색 작업과 잔여 시간/거래 상태는 유지하고 unknown_since만 해제한다. 시탑 밖의 탐색 오류 감시와 상품 검증은 유지한다. [원인·공통 시험·적용](../../qa-native/tower-exploration-20261116/REPORT.md).

| 날짜 | 규칙 |
|---|---|
| 11-12 | **모든 계정 탐색 기본값 = 레이드 5단계(chaos5) 고정** (`manager-config.json` → `accounts[].exploration.target='chaos5'`) |
| 11-12 | 탐색 COMPLETE면 **연속전투가 아니라 탐색전투를 다시 시작** |
| 11-12 | 탐색이 진행 중이 아닌 계정은 탐색을 시작 |
| 11-12 | 남은 시간을 관리자/카톡에 표시. **연속전투 중에는 탐색 시간이 흐르지 않음**(게임 규칙) |
| 11-12 | 확인 설계 "2안": 시간을 모르거나 오래됐으면 우선 확인. 단 아레나·월드아레나·사용자 요청 중에는 끼어들지 않음 |
| 11-13 | 충전 불가로 탐색을 취소하면 시간 선택창 → 이계 레이드 상세창 → 탐색 로비를 차례로 닫고 일반 관리를 계속. 모든 계정에 적용하며 크리스탈·번개 부족만으로 계정 전체를 중단하지 않음(chaos5 자동 관리) |
| 11-13 최신 | **탐색은 크리스탈 잔액 유지 기준 없이 무조건 충전·재시작**. 과거 200개 기준 폐지. 실제 상품 500번개/150크리스탈을 지불할 수 있으면 구매(150개 보유도 허용). 150개 미만·숫자 미확인일 때는 구매하지 않고 재확인하며 관리 전체는 계속 |

## 파일 지도

| 파일 | 역할 |
|---|---|
| `exploration.py` `ExplorationVision` | 탐색 창 인식(`exploration_*` 상태), 마을 COMPLETE 배지(`home`) |
| `exploration.py` `ExplorationCycle` | 상태 머신 `tick`, 실행 `execute`, 타이머(`timer/set_timer/account_time/probe_urgency/idle_probe_due`), OCR `read_remaining` |
| `tower_text.py` | Windows OCR로 "남은 전투 시간 HH:MM:SS" 읽기(`exploration_running` 파서) |
| `arena.py` `ArenaVision.locate_complete/scout_complete` | 마을의 COMPLETE 배지 위치 |
| `reports.py` `exploration_chip` | "탐색 7:21 남음 / 정지 / 완료 / 확인 전" |

## 흐름

```
[마을] COMPLETE 배지 보임 ──▶ set_timer(complete=True) ──▶ begin()
  open_exploration (연속전투 메뉴 562,514) 또는 select_exploration_facility
  ▶ claim_exploration → inspect 보상 → 룬 판매(open/confirm_exploration_sale)
  ▶ restart_exploration / choose_exploration_dungeon(레이드) → select/start_exploration_eight_hours
  ▶ 시작 확인 → set_timer(running, remaining=8h, source='start') → phase='exit' → 마을

[마을] 시간 모름/오래됨(probe_urgency='urgent') + idle_probe_due ──▶ begin(probe=True)
  open_exploration → exploration_running 창 → read_remaining (최대 3번, 1초 간격)
  ▶ set_timer(source='ocr' | 'ocr_failed') → fold_exploration_running → 마을
```

- 탐색 충전에는 잔액 유지 기준이 없음. `MIN_RECHARGE_BALANCE=150`은 상품 가격의 실제 지불 가능 여부만 검사(200·2,000 기준 적용 안 함). 가격 부족이면 `funds_wait`로 복귀 후 재확인.
- 대기 중에는 자원 확인(`resource_probe`)만 켜고 탐색 전용 버튼 인식은 끔. 일반 연속전투 충전창을 탐색이 가로채지 않음. 마을 잔액 ROI를 읽을 수 없으면 실제 탐색 상점에서 재확인하며 실패 후 10분 대기(구매 시도는 최신 상점·확인창 숫자 검증 필수).
- 아레나 날개가 남아 있고 아직 시작 전 claim이면 아레나에 양보(`release_for_arena`).
- 연속전투 중 창이 필요하면 접고 복원(`release_for_repeat`).

## 남은 시간 타이머 (store: `exploration_timer`)

| 필드 | 의미 |
|---|---|
| `running`, `complete` | 진행 중 / 완료 배지 확인 |
| `remaining` | 남은 초 (종료 시각이 아님!) |
| `read_at`, `source` | 읽은 시각, `ocr / start / ocr_failed / complete_marker` |
| `repeat` | 마지막으로 확인한 연속전투 진행 여부 |
| `flow_at` | 마지막 차감 시각 |
| `ocr_failed_at` | 읽기 실패 시각 |

- `account_time(o)`: 매 프레임 호출. **`repeat`가 False일 때만** 경과 시간 차감.
- `repeat_running(o)`: running/dimension_running → True / 결과·판매·재시작·월드맵 → False / 마을은 `battle_button` 유무 / 그 외(아레나 등) → None(직전 값 유지).
- `probe_urgency()`:

| 결과 | 조건 |
|---|---|
| `urgent` | 시간 모름, 2시간 넘음(`STALE_SECONDS`), 0인데 COMPLETE 없음 |
| `wait` | 30분 안에 OCR 실패(`OCR_RETRY_SECONDS`) |
| `None` | 시간 앎 또는 complete |

- `idle_probe_due()`: chaos5 계정 + 마을 + 아레나 phase 없음 + 활동/월드아레나/사용자 던전 요청 없음 + 5분 간격(`URGENT_SECONDS`). 아레나 확인 후 자동 던전 복귀 티켓(`initial`)일 때는 허용.

## 저장값
`exploration_task`(진행 단계), `exploration_timer`, `exploration_probe_at`, `arena_return_dragon`(funds_wait 후)

## 로그로 확인
`exploration state/time unknown; opening it to check`, `exploration action=...`, `observed=exploration_running facts={'remaining_seconds': ...}`, `fold_exploration_running`

## 자주 생긴 문제
| 증상 | 원인 → 해결 |
|---|---|
| COMPLETE인데 연속전투만 돌림 | 새 배지 미인식 → 템플릿 추가 |
| 시간 OCR 실패 | "08:00:00 0" 숫자가 붙음 → raw 텍스트로 파싱 / 창이 뜨는 중 → 3회 재시도 |
| 확인이 실행 안 됨 | 조기 return 조건 → `probe` 먼저 계산 |
| 판매 직후 `exploration_sale_incomplete` | 선택창이 1초 다시 보인 뒤 "영웅 등급 이상 보석/연마석" 확인창이 늦게 뜸(11-13) → 마지막 판매 입력(`financial_at/sale_confirm_at/warning_at`) 후 15초 대기 |
| 충전 취소 후 `exploration_screen_unverified` (11-13 18:08, 1번) | 크리스탈 192로 충전 취소 → 시간 선택창을 닫은 뒤 남는 이계 레이드 상세창 미인식. `exploration_raid_detail` 추가: 탐색 배경·레이드 제목·전투 시작·X를 함께 확인하고 닫음. 기존 exit 정지도 새 화면 2회 일치·미결 거래/시작 없음일 때만 자동 복구. 1·2·3번 공통 적용 |
| 새 탐색 준비에서 `unknown` (11-13) | 기본 2시간 선택 시 8시간 옵션이 회색이라 기존 선택 상태의 금색 템플릿과 불일치. 회색 8시간·450번개 옵션도 별도 검증해 인식 → 8시간 선택 → 선택 표시 확인 후 시작. 2시간으로 시작하지 않음 |

## 관리자 아레나 요청 양보 (2026-11-14)

- 미시작·미거래 claim은 자동 아레나 날개 5개 이상 또는 진행할 명시적 관리자/카톡 요청의 날개 1개 이상이면 양보한다. 복귀 중 요청은 자동 기준을 유지한다.
- 대기 중인 아레나 요청에는 `idle_probe_due()`가 새 탐색 확인을 시작하지 않는다. 요청 종료 뒤 기존 탐색 확인은 다시 가능하다.
- 원인·모든 계정 공통 시험·운영 상태: `qa-native/arena-request-exploration-20261114/REPORT.md`. 탐색 충전·상품 검증·기존 거래/시작/새 화면/정지 보호는 변경하지 않았다.

## 테스트
`test_exploration_probe_20261112.py`(타이머·확인·OCR), `test_exploration.py`, `test_exploration_complete_home.py`, `test_exploration_notice_20261111.py`
`test_exploration_exit_20261113.py`: 실제 정지 화면의 3계정·다중 해상도 인식, 충전 취소 후 전체 닫기 흐름, 기존 정지 복구, 수동 정지·미결 거래·변경 화면 보호. 근거 `qa-native/exploration-exit-20261113/`.

## 2026-11-16 탐색 예약 확인창
- 원인: 연속전투가 실행 중일 때 탐색 8시간 시작 후 나오는 ‘연속 전투 종료 후 탐색 전투가 시작됩니다. 탐색 전투를 예약하시겠습니까?’ 창이 미등록이라 시작 미확인으로 중단됨. 다에 실제 화면 확인.
- 변경: 본문/오늘 하루 다시보지 않기/예/아니요 4개 앵커를 검증하는 exploration_reservation 추가. 미체크일 때 1회 체크 → 새 화면의 체크 확인 → 관리자가 시작한 검증된 탐색은 예로 예약 확정. 종료 중/시작 의도 없는 창은 아니요로 닫음. 반복 입력 금지 및 최신 화면/거래/정지 보호 유지. 세 계정 공통.
- 검증: 실제 화면 3계정×3해상도 및 앵커 제거 음성 시험, 체크 후 확정/재입력 차단/변경 화면/수동 정지 보호 통과. 관련 기존 탐색 시험 포함 25개 통과.
- 첫 반영: 예약 체크·확정은 실행됐으나 이어진 진행 화면에서 과거 시작 제한시간으로 정지가 재발. 아래 후속 수정으로 완료. 상세 qa-native/exploration-reservation-20261116/REPORT.md.

### 2026-11-16 진행 화면인데 시작 미확인 정지가 남는 문제
- 다에 실제 07:55:11 남음/3번째 전투 화면과 exploration_start_unverified 정지가 공존. 이전 예약 확정 뒤 시작 확인 제한시간이 이전 시작 시각을 사용했고, 후속 수정 재기동이 끝나지 않았음.
- 예약 확정 성공 시 시작 확인 시간을 새로 기록. 예약된 탐색의 일시 정지 화면도 정식 진행 화면으로 인식하고 접기. 실제 진행 화면을 새 캡처로 재검증하면 시작 미확인 정지를 자동 해제(구매/판매 미결·수동정지·긴급정지 보호). 예약 이후에는 현재 남은 시간을 읽어 기록하며 연속전투 중 타이머 정지를 유지.
- 시험: 기존 탐색 포함 26개 통과, 일반 연속전투 확인창 8개 통과. 현재 진행 이미지 세 계정 인식, 복구 3계정×5조건 시험 포함. before-running-recovery 추가 백업.
- 완료: 17:14 관리자 재기동으로 세 계정 공통 반영. 다에 17:14:26 탐색 진행 인식 → 17:14:28 창 접기 → 17:14:29 메인 복귀. 기존 완료된 던전 보상 처리 후 17:14:46 연속전투 확인창도 오늘 체크 → 체크 확인 → 확정, 17:14:49 용던 심연 하드 running까지 확인. 탐색 7:52 남음 표시 확인. 추가 탐색 시작/구매 없이 복구.


## 2026-11-18 크리스탈 사용 안 함 — 탐색 충전 중단

- 2026-11-13 "탐색은 잔액 기준 없이 충전해 계속" 규칙을 **2026-11-18 크리스탈 전면 금지로 대체**.
- 탐색 상점(IV/500/150)에서 구매 없이 퇴장(`wait_reason=crystal_spending_disabled`, `funds_wait`), 구매 확인창은 취소. 자연 번개로만 진행. 탐색 자금 대기 복귀 조건에서 크리스탈 잔액을 제외(번개 100 또는 날개 5 이상일 때만 재개).
- 계정 설정 `exploration.recharge_enabled=false`(1·2·3번)도 함께 적용(이중 안전).
- 상세·시험 결과: `docs/crystal-off-and-fixes-20261118.md`.

## 2026-11-25 진행 중 탐색 창이 닫히지 않던 문제 (다에, 수정 완료)
- 증상: 다에(account1)가 탐색 진행 중(8시간 중 5:56 남음)인데 봇이 '보상 수령(claim)'으로 탐색 창을 열고, 창을 그대로 둔 채
  `exploration_transition_unverified`로 일시정지(11-24 22:15, 11-25 00:01·00:02·00:13 재현).
- 원인: `ExplorationCycle` 진행 중 창(`exploration_running`) 처리에서 시작·정산·확인(probe)이 아닌 작업(완료 표시로 시작한 claim)은
  매 프레임 `return True`(아무것도 안 함) → 창이 열린 채 대기. 완료 표시는 마을 화면 판독 오인으로 추정.
- 수정(`swmanager/exploration.py`): 그 경우를 '시간 확인'과 같게 처리 — 남은 시간 OCR → 타이머 기록 → 창 접기. 경고 로그
  `exploration still running (opened for claim); reading timer and closing`.
- 시험: `tests/test_exploration_claim_running_20261125.py`(수정 전 코드 실패·수정 후 통과), 기존 탐색 시험 6모듈 통과.
- 반영: 옥절 월드아레나 경기 끝난 뒤 관리자 재기동(RESTART_HOLD 사용). 남은 확인: 재기동 뒤 다에 탐색 창이 접히는지, 완료 표시 오인 재발 여부.

## 2026-11-26 19:45 — 인페라스 창이 열린 동안 탐색 점검이 3분 세고 멈춤(다에, 3계정 공통 수정)
- 경과(다에):
  - 19:34:25 인페라스 10분 점검(`dimension_peek_home`)으로 마을을 봄.
  - 19:34:39 차원 작업이 연속전투 창을 다시 엶.
  - 19:34:42 탐색 점검(probe, phase claim)이 시작됐는데 화면은 계속 `dimension_running`(17/30 진행 중).
  - 탐색은 이 화면을 모르는 화면으로 세서 19:37:44에 `exploration_screen_unverified`로 정지함.
- 원인: `ExplorationCycle.release_for_repeat`는 일반 연속전투(`running`·`finished`·`sold`)에만 시작 전 점검을 넘겨줬고, 차원 배치 창은 빠져 있었음.
- 변경(`swmanager/exploration.py`, 백업 `.bak-20261126-1945`):
  - 차원 작업이 활성이고 같은 지역·5단계인 `dimension_running`도 넘겨줌.
  - 조건은 기존과 같음: 시작 전 claim만, 구매·판매·시작 명령 기록 없음, 새 프레임 두 장 일치.
  - 점검은 `deferred`(`suspended_by=normal_repeat`)로 미룸. 다음 마을 점검 때 다시 봄.
  - 이미 멈춘 계정도 `recover()`가 같은 판정으로 입력 없이 재개함.
- 시험: `tests/test_autooff_charge_prompt_20261126.py::ExplorationYieldsToInferas`
  - 차원 창이면 넘겨줌.
  - 정지 상태에서 입력 없이 복구.
  - 다른 지역·비활성 차원·시작 명령 보낸 점검은 유지.
  - `test_exploration`·`test_dimension`·`test_exploration_notice`·`test_arena_first_inferas`를 포함해 79개 통과.
- 반영: 다음 재기동(다른 세션 담당). 다에는 그 전까지 수동 재개가 필요함.

## 2026-11-28 13:30 — 전체 '8시간 탐색전투 시작' 요청 (카톡·관리자 버튼, 크리스탈 1회 허용)
- 사용자: "전체 8시간 탐색전투 시작 카톡 관리자 둘다 버튼 만들어줄래? 이요청은 크리스탈 제한없이 1회에 한해 돌릴수있게해줘. 다른 아레나나 월드보스 차원아레나 월드아레나 중 요청을 날릴수도있으니 잘생각해서 로직짜줘용".
- 사용자 규칙(크리스탈 금지의 유일한 예외, AGENTS.md 갱신):
  - 이 요청 1건 = 계정마다 탐색 상점 IV(번개 500 / 크리스탈 150) 구매 **최대 1회**.
  - 허가는 그 요청의 탐색 작업에만 붙음. 일반 던전·카톡 번개충전·아메리아·시탑·월드보스 충전은 계속 금지.
  - 번개가 이미 8시간 비용(450) 이상이면 사지 않음. 구매 입력을 보낸 순간 허가를 씀(재시도 구매 없음). 장부도 탐색 작업당 1회·150으로 막음.
  - 요청이 끝나면(성공·실패·6시간 만료) 남은 허가는 지움.
- 동작:
  - 이미 진행 중(타이머가 2시간 안에 읽은 진행 중 값): 바로 성공 '이미 진행 중 · 남은 시간', 크리스탈 안 씀.
  - 그 밖: 계정별 '탐색 요청'을 저장하고, 마을에서 다른 작업이 없을 때 탐색 창을 열어 처리함.
    - 진행 중이면 시간만 읽고 성공.
    - 완료면 보상 정리 후 재시작. 미시작이면 레이드 5단계 8시간 시작. 번개 부족이면 1회 구매 후 시작.
    - 연속전투 중이면 기존 '예약' 창으로 예약(성공 처리).
- 다른 작업 중 요청이 오면:

| 진행 중 | 처리 |
|---|---|
| 월드아레나 배치 | 현재 경기 정산 뒤 마을로 와서 탐색 시작, 끝나면 같은 배치 이어감(월드보스와 같은 방식, `exploration_return_world`) |
| 일반 아레나 날개 소모(요청·자동) | 끝날 때까지 기다린 뒤 진행(전투를 끊지 않음). 자동 아레나(날개 5개)에는 양보하지 않음 |
| 차원 아레나·월드보스 | 끝날 때까지 기다린 뒤 진행 |
| 챌린지·SWC | 기존 규칙대로 현재 경기 후 챌린지를 멈추고 요청 실행 |
| 인페라스·일반 연속전투 | 마을 점검 때 진행(연속전투 중이면 예약) |
| 시험의탑·메인 복귀 작업·미결 거래·정지 | 끝날 때까지 기다림(6시간 지나면 실패 알림) |

- 진행:
  - [x] crystal_policy: 요청 한정 허가(grant/granted/consume/revoke)
  - [x] exploration: 요청 저장·시작 조건·완료/실패 콜백·허가 연결·에너지 충분 시 구매 안 함
  - [x] engine.start_remote: 'exploration:start', 월드아레나 중이면 경기 뒤 이동·복귀
  - [x] remote/channel_tools/channel_menu: 카톡 '전체 탐색 8시간 시작'·'N번 탐색 8시간 시작', 메뉴 버튼, 재기동 복구
  - [x] dashboard: '전체 8시간 탐색 시작' 버튼(확인창)·계정별 전투 선택에 '탐색 8시간 시작'
  - [x] 시험(구매 실행 없음), 기록
  - [ ] 재기동 반영 뒤 실제 요청 1회로 확인(사용자 요청 시점, 아래 결과에 기록)
- 변경 파일(백업 `.bak-20261128-1330`):
  - `swmanager/crystal_policy.py`: `grant`·`granted`·`consume`·`revoke`·`current`. 범위는 'exploration'만. `allowed(cfg)`는 그대로.
  - `swmanager/exploration.py`:
    - `request`·`request_tick`·`request_can_start`·`finish_request`·`resume_world_after_request`, `crystals_ok`·`grant_only`·`recharge_ok`.
    - 상점·구매창·충전 판정의 `crystal_policy.allowed(w.cfg)`를 `crystals_ok()`로 바꿈(허가는 그 요청 작업에만 붙음).
    - 계정 설정 `recharge_enabled=false`도 요청 허가가 있을 때만 넘김.
    - 허가만 있을 때는 번개가 8시간 비용 이상이면 사지 않음. 구매 입력을 보내면 허가를 씀.
    - 자동 아레나(날개 5개)에 양보하지 않음, 명시 아레나 요청에는 양보.
    - 저장값: `exploration_request`, `crystal_grant`, `exploration_return_world`.
  - `swmanager/engine.py` `start_remote`: 'exploration:start'. 월드아레나 배치 중이면 `stop_validation`(현재 경기 정산 뒤) → 메인 복귀(`activity` goal 'home') → 탐색 → 같은 배치 재개.
  - `swmanager/remote.py`:
    - `parse_command` 'N번 탐색 8시간 시작', `command_label`.
    - 다른 활동 요청이 진행 중이어도 접수하고, 진행 중인 탐색 요청이 다른 요청을 막지 않게 함. 카톡·관리자 중복 합침.
    - 재기동 때 저장된 요청의 결과 콜백 복구.
  - `swmanager/channel_tools.py`: '전체 탐색 8시간 시작'(전체·모두·모든 계정, 탐색/탐색전투).
  - `swmanager/channel_menu.py`: 홈 메뉴의 월드보스 카드에 '전체 탐색 8시간 시작' 버튼을 넣음(카톡은 카드 3장까지).
    - 계정 전투 메뉴에는 넣지 않음(빠른 답장 6개 제한 시험). 'N번 탐색 8시간 시작'은 입력으로 사용.
  - `swmanager/dashboard.py`: '탐색전투 · 전체 8시간 탐색 시작'(확인창 → 카톡과 같은 접수), 계정별 전투 선택 목록에 '탐색 8시간 시작'.
  - `AGENTS.md`: 크리스탈 규칙에 이 예외를 적음.
- 시험:
  - `tests/test_exploration_request_20261128.py` 13개 통과. 다루는 것: 허가 범위·1회·만료, 진행 중이면 바로 성공, 중복 요청, 아레나·월드보스 대기 뒤 시작, 자동 아레나에 양보 안 함, 상점(허가 없음 → 닫기 / 번개 충분 → 안 삼 / 부족 → IV 선택·구매 확인 1회 → 허가 소진, 일반 충전은 계속 금지), 소진 뒤 구매창 취소, 시작 확인 → 성공·허가 삭제, 실패 사유, 6시간 만료, 월드아레나 경기 뒤 이동·같은 배치 재개, 카톡 접수·중복·메뉴 카드 3장.
  - 실제 구매 입력 없음(가짜 장치).
  - 기존 탐색·크리스탈 정책 시험 134개 통과.
  - 카톡·전환·월드보스 계열 211개 중 7개 실패: 바꾸기 전 코드에서도 같은 방식으로 실패함(메뉴 개수 기대값 오래됨, 상태 제목, 3번 프로필 live_verified 등).
- 18:45 후속(사용자: "카톡으로 세계정 한번에 돌리는 멘트가 없는데?"):
  - 원인: 버튼을 홈 메뉴의 두 번째 카드(월드보스 카드)에만 넣음. 사용자는 아래쪽 '전체' 빠른 답장 줄(전체 일반·차원·월드아레나)을 씀. 입력 문구도 '전체 탐색 8시간 시작' 순서만 받음.
  - 변경(백업 `.bak-20261128-1845`):
    - `channel_menu.home` 빠른 답장 줄에 '전체 탐색 8시간'을 넣음(7개, 카톡 한도 10). 첫 카드 안내에 입력 문구를 적음.
    - `channel_tools` 전체 문구: 전체·모두·모든 계정·세계정·3계정, '8시간'은 앞뒤 어디든, 탐색/탐색전투, 시작·진행·돌려줘 등.
    - `remote.parse_command` 계정별 문구도 같게 바꿈(예: '1번 8시간 탐색전투 시작').
  - 시험: `Phrases` 1개 추가(14개 통과). 실제 카톡 처리기로 다섯 문구 모두 세 계정 접수를 확인함.

## 2026-11-29 15:55 — 탐색 룬 판매 확인창을 일반 '판매 확인'으로 읽어 3분 뒤 멈춤(희옥, 3계정 공통 수정)
- 증상: 13:12 희옥 `sell_exploration_runes` 직후 '4,370,000 마나석에 모두 판매하시겠습니까?' 창이 탐색 기준(`exploration_sale_confirm`)에 맞지 않고 일반 던전 인식기의 `sell_confirm`(sale_question 1.0)으로 읽힘. 탐색 작업은 이 상태를 처리하지 않아 180초 뒤 `exploration_screen_unverified` 일시정지(2시간 40분 정지). 같은 시각 다에는 같은 창을 `exploration_sale_confirm`으로 읽음 — 이번 1회뿐(로그 기준).
- 수정(`swmanager/exploration.py` tick 첫머리, 백업 `.bak-20261129-1555`): 직전 동작이 우리 `sell_exploration_runes`이고 `sell_confirm`의 sale_confirmed 증거가 있으며 진행 중 금융 작업이 없으면 탐색 판매 확인창으로 보고 기존 `confirm_exploration_sale`(financial='sale', 원장 기록) 경로로 처리(예 [414,341]). 구매 경로는 손대지 않음(크리스탈 규칙 그대로).
- 검증: tests/test_exploration·test_exploration_claim_running_20261125 31개 통과(PowerShell `$env:PYTHONPATH="$PWD;$PWD\tests"`). 15:50 재기동 반영 — 희옥은 재기동 뒤 남은 판매 확인 → 판매 완료 → 탐색 재시작 시도(번개 부족, 상점 열었다 닫음·구매 없음) 확인.
- 남은 확인: [ ] 다음 실제 탐색 판매에서 같은 오인식이 다시 나오면 새 경로로 넘어가는지 로그(`observed=sell_confirm` 다음 `action=confirm_exploration_sale`).

## 2026-12-02 08:52 — 요청 IV 구매 직후 크리스탈 감소 감시가 정지시킴(다에, 3계정 공통 수정)
- 사용자 12-02 08:30 "세 계정 모두 탐색전투 크리 충전해서 다 돌고(옥절은 내가 돌림)" → 다에·희옥에 'N번 탐색 8시간 시작' 요청(`tools/claude/queue_command.py accountN exploration:start`, 카톡과 같은 경로).
- 희옥: 이미 진행 중(약 7시간 48분 남음) → 크리스탈 사용 없이 성공.
- 다에: 아레나 경기 뒤 보상 정리 → IV(번개 500/크리스탈 150) 구매 → `watch_crystals`가 '구매 화면 뒤 크리스탈 833→683'을 설명 안 된 감소로 보고 `crystal_drop_unexplained` 정지. 원인: 감시는 전체 설정(`crystal_policy.allowed`, 꺼짐)만 보고 요청 1회 허가를 모름.
- 변경(`swmanager/engine.py` `explained_by_grant`, 백업 `.bak-20261202-0855`): 탐색 허가가 사용된 지 3분 이내이고 감소가 정확히 150이면 그 요청 구매로 보고 한 번만 넘김(허가에 `drop_explained` 기록). 그 밖의 감소는 그대로 정지.
- 시험: `tests/test_crystal_guard_20261124.py`에 2개 추가(150 한 번만 통과, 다른 금액·오래된 허가·허가 없음은 정지) + `test_exploration_request_20261128` 포함 20개 통과. 08:55 재기동 → 다에 '탐색 8시간 시작 · 크리스탈 150 사용(요청 1회 허가)' 성공(08:53:21).

## 2026-12-04 09:00 — 탐색 요청이 열린 연속전투 창 때문에 무기한 대기(옥절, 세 계정 공통 수정)
- 사용자 08:39 "3개 계정 모두 탐색전투 돌리고 …", 08:4x "3개 계정 탐색전투 8시간 번충해서 돌린 건 맞아? 돌리라니까".
- 결과(요청 08:39~08:41, `queue_command.py accountN exploration:start` — 관리자 버튼과 같은 경로, source=owner):
  - 다에 08:45:47 성공: 탐색 8시간(연속전투 끝나면 시작 · 예약), IV 구매 크리스탈 536 → 386(허가 1회 소진).
  - 희옥 08:52:39 성공: 아레나 날개 소진 뒤 바로 시작, IV 구매(허가 1회 소진).
  - 옥절 08:50:59 성공: '탐색 이미 진행 중'(12-03 18:51 `restart_exploration` 분이 연속전투 뒤 예약 `repeat_paused`) → 구매 없음.
- 증상: 옥절 요청이 08:41:22 접수 뒤 9분 동안 진행 없음. 화면은 아메리아 축복 죽던 연속전투 창(`observed=running`)이 열린 채였다. `request_tick`은 마을(`dungeon_home`)에서만 탐색을 열고, 그 창을 접는 쪽(아레나 점검 `arena_peek`)은 점검 시각이 안 돼 아무도 접지 않았다. 08:50 화면을 확인하고 접기 버튼을 손으로 탭 → 마을 → 바로 처리.
- 수정(`swmanager/exploration.py`, 백업 `.bak-20261204-0855`): 대기 중인 요청이 있고 `request_can_start` 조건(다른 작업·원격 티켓·아레나 단계·월드아레나 없음, 2프레임 안정)이 맞고, 화면이 지원 던전의 `running`이며 `expected`가 없으면 → 아레나의 보호된 접기 `arena_tap('arena_peek',[934,81])`(아침 루틴·일일 미션과 같은 동작, 전투는 백그라운드에서 계속, 전투 중지 아님)으로 창을 접고 그 프레임을 끝낸다. 마을에서는 기존대로 탐색을 연다(연속전투 중이면 예약). `finished`·`sold`(판매 감사 소유)와 다른 작업 진행 중에는 접지 않는다.
  - 참고: activity 'home' 목표는 `running`에서 `home_only` 티켓을 만들고 `dungeons.transition`이 `stop_battle`로 끝내므로(08:38 옥절 수집기 일시정지 때 실제로 연속전투가 멈춤) 이 용도로 쓰지 않았다.
- 시험: 새 `tests/test_exploration_request_fold_20261204.py` 5건(요청 있으면 접음·탭 인자 / 요청 없으면 안 접음 / 아레나 단계·원격 티켓·미지원 전투·expected·finished면 안 접음 / 탭 거절이면 False, 마을에서는 그대로 열림 / tick이 그 프레임을 끝냄) + 탐색 관련 기존 11개 모듈 = 139/139 OK. HOLD 파일 변화 없음.
- 반영: 12-04 09:52 관리자 재기동(RESTART_HOLD)으로 반영됨. 남은 확인: 다음 탐색 요청이 연속전투 창에서 들어올 때 로그 `folding the repeat window toward the village` → 탐색 열기.

## 2026-12-04 10:1x — 요청 IV 구매 창에서 크리스탈 잔액을 못 읽어 두 번 취소(옥절, 세 계정 공통 수정)
- 경위: 08:50 옥절 요청은 화면이 `exploration_running`(`repeat_paused`, 연속전투 뒤 예약)이라 '탐색 이미 진행 중(남은 시간 판독 실패)'으로 끝났다. 실제로는 12-03 18:51 시작분의 남은 시간이었고, 연속전투가 멈춘 뒤 마저 진행돼 09:58 옥절 월드아레나 일괄이 끝나자마자 완료 보상 수령·룬 판매 → 재시작은 번개 17(< 450)이라 못 함. 사용자 08:4x 지시("3계정 탐색 8시간 번충")를 채우려고 09:59·10:06 옥절 `exploration:start`를 다시 넣음(요청 1회 허가 — AGENTS.md 예외 범위).
- 증상: 두 번 모두 상점 화면은 `balance 1185`를 읽었는데 구매 확인 창(`exploration_purchase`)에서는 `balance`가 빠져 `cancel_exploration_purchase` → 요청 실패 '탐색 시작 확인 실패 · 크리스탈 사용 없음'. 다른 구매 창(12-02·12-03·12-04 다에 536·희옥 683, 12-03 옥절 1115)은 읽혔다. 원인: 같은 상단 칸을 읽지만 구매 창은 배경이 어두워지고 판독기는 6개 문턱 × 두 해상도가 모두 같은 숫자여야 통과(`number()`), '1185'가 어두운 배경에서 흔들림.
- 수정(`swmanager/exploration.py`, 백업 `.bak-20261204-1014`): 상점에서 IV를 고를 때 그 화면에서 확인한 잔액을 작업에 저장(`shop_balance`, 시각). 구매 창이 잔액을 못 읽으면 **같은 작업에서 IV를 직접 고른 뒤(`product_verified`) 30초 안의 상점 잔액**으로 대신 확인. 구매 창이 잔액을 읽으면 그 값이 우선(부족하면 취소). 허가(요청 1회 `crystal_policy.granted`)·가격 150/500·상품 확인 등 다른 조건은 그대로. 구매 기록(`purchase_context`)의 잔액도 같은 값으로 채움(창 판독 없을 때 KeyError 방지). 세 계정 공통.
- 시험: 새 `tests/test_exploration_purchase_balance_20261204.py` 5건(상점 잔액으로 구매·허가 1회 소진 / 31초 지난 값은 취소 / 상점 잔액 149면 취소 / 허가 없으면 취소 / 창이 100으로 읽으면 창 값 우선 취소) + 탐색 관련 10모듈·`test_safety` = 156건 중 154 통과, 실패 2건(`test_safety` `test_ambiguous_screens_are_unknown`·`test_record_failure_blocks_purchase_before_tap`)은 기존(설계 07 기록). 시험 전후 HOLD 파일 없음.
- 반영: 10:16 RESTART_HOLD → 10:20 두 계정 경기 끝(대기 스크립트 조건 오류로 10:47에야 재기동 — 마지막 줄이 close_result인지만 보다가 같은 계정의 frame age 줄에 가려짐) → [x] 10:47 재기동 → [x] 10:48 옥절 요청 ee87dbf18e77: 상점 잔액 1185 → 구매 창 잔액 판독 없음 → 상점 값으로 확인 → `confirm_exploration_purchase` → purchase_done 잔액 1035·번개 550 → 탐색 8시간 시작(허가 1회 소진). 세 계정 공통 수정 실전 확인.

## 2026-12-04 13:5x — 10분마다 확인 + 게임 접속 때 IV 1회 (세 계정 공통)
- 사용자(13:3x): "게임키잖아? 그럼 우편함 정리하고 탐색전투 선택판매하고 탐색전투 번충 500개짜리 해서 돌려놓고 … 탐색전투는 10분에 한번은 체크해야지".
- 원인: 마지막 판독이 2시간 지나야(`STALE_SECONDS`) 창을 다시 열어 봄. 아침 순서의 탐색 재시작은 크리스탈 금지로 번개 450 부족이면 못 함(08:20 다에·08:23 희옥, 사용자가 08:39 손으로 요청).
- 변경(`exploration.py`): `CHECK_SECONDS=600` — 마지막 판독 10분 지나면 마을에서 확인(완료면 보상·판매·재시작). 판독 실패 뒤 재시도 30분→10분. 끼어들지 않는 조건(월드아레나·아레나·사용자 요청·던전 변경)은 그대로. 사용자 요청의 '이미 진행 중' 판정(2시간)은 그대로.
- 크리스탈 예외 두 번째 경로: 게임 접속 순서(설계 19)의 탐색 단계 = `request(source='game_start')` → 기존 '탐색 8시간 시작'과 같은 1회 허가(IV 500/150, 번개 450 이상이면 안 삼, 요청 끝·6시간이면 삭제). 낮에 탐색이 끝났을 때의 재시작 → 바로 아래 14:0x 절(사용자 결정: 무조건 번충).
- 검증: `ExplorationTenMinuteCheck`·`Order` 시험(세 계정). [작업 기록](../../qa-native/game-start-routine-20261204/REPORT.md)

## 2026-12-04 14:0x — 탐색은 무조건: 낮에도 재시작마다 IV 번충 (세 계정 공통)
- 사용자: "응 낮에 탐색 끝나도 번충해서 해야해 / 탐색은 무조건이라고 생각하면 돼" (12-04 13:5x 보고의 질문에 대한 답).
- 원인: 요청(사용자 '탐색 8시간 시작'·게임 접속) 없이 탐색이 끝나면 크리스탈 금지로 번개 450이 모일 때까지 재시작 못 함(10분마다 창을 열어 보고 `crystal_spending_disabled`로 닫음).
- 변경:
  - `crystal_policy`: `exploration_restart_ok(cfg, store, account)` = 상시 탐색 허가(설정 `exploration_crystal_restart: false`면 끔), 하루 한도 `EXPLORATION_DAILY_MAX=3`(한국시간, `exploration_crystal_daily` 저장값). `note_exploration_purchase`(구매 입력 때 횟수 기록·요청 허가 소진), `explain_exploration_drop`(구매 직후 150 감소 1번 인정).
  - `exploration.crystals_ok` = 전체 허용 OR 요청 1회 허가 OR (이번 재시작에서 아직 안 샀고 `exploration_restart_ok`). `grant_only` 규칙 그대로 → **번개가 450 이상이면 사지 않음**, IV(500/150) 외 상품은 취소(기존). 구매 입력 때 `task.iv_bought` → 재시작 1번에 1번.
  - `engine.explained_by_grant`: 탐색 IV 구매 직후 3분 안의 크리 150 감소는 정지하지 않음(1번). 그 밖의 감소는 기존대로 `crystal_drop_unexplained` 정지.
  - 다른 구매 경로(던전·카톡 번개충전·연속전투 충전·아메리아·시탑·월드보스)는 그대로 금지(`allowed(cfg)` 불변, `crystal_blocked` 유지).
- 시험: `tests/test_exploration_always_20261204.py`(세 계정 구매 1번·비용 충분하면 안 삼·8시간 시작 눌러 상점까지·하루 한도·설정 끔·날짜 바뀜·요청 허가와 함께 1번만 셈·다른 경로 금지·크리 감소 감시). 옛 '요청 없으면 안 삼' 시험 5개는 설정 끔/한도 소진 조건으로 바꿈. 관련 353개 + 101개 통과. 16:15 재기동 반영. 실제 첫 구매 확인은 남음. [작업 기록](../../qa-native/game-start-routine-20261204/REPORT.md)


## 2026-12-04 21:05 — 10분 점검의 전투 시설 탭이 매번 'windows_frame_expired' (옥절, 세 계정 공통 수정)
- 실제: 21:05:12 옥절 `exploration state/time unknown; opening it to check`(10분 점검) → 21:05:14·28·42 탭 3번 모두 `windows_frame_expired`(입력 없음). 같은 원인이 월드보스 입장(설계 20 20:07 절)에도 있었음.
- 원인: 점검 탭 `select_battle_facility`는 `exploration.execute`에서 마을 화면 **전체 인식**(2.4~4초) 뒤 그 프레임으로 탭 → 프레임 수명 3초 초과. 엔진 자신의 같은 탭(`Worker.act` idle/repeat navigation)은 이미 빠른 확인을 쓰고 있었으나 `ArenaCycle.tap`을 거치는 경로(탐색 점검·`activity` 메인 복귀)에는 없었음.
- 변경: `arena.py` `ArenaCycle.facility_fresh` + `tap`의 `facility_quick` — 마을 기본 메뉴의 `select_battle_facility`(좌표 = 인식한 `facility_button`)는 엔진과 같은 확인(승급 팝업 없음 + 홈 기본 메뉴 + 같은 시설 표지가 대기 시설 3px·진행/완료 표지 8px 안)만 하고 탭. 대기 시설 재확인 0.15초, 일반 시설 약 1초(옥절 실제 프레임). `exploration.execute` home_navigation에 이 탭 추가(자체 전체 인식 안 함). 시작·구매·판매는 그대로 전체 인식. `engine.py`는 안 건드림.
- 시험: `tests/test_world_boss_home_quick_20261204.py::FacilityCheck` 4개(세 계정, 수정 전 코드로 만료 재현 확인; 시설 이동·없음·승급 팝업·연속전투 메뉴면 탭 안 함; 진행 표지 8px; activity 경로 공유). 관련 520개 실행 — 실패 15건은 수정 전 코드에서도 같은 기존 문제(우편함 시험은 tests 폴더에서 돌리면 경로 문제, 프로젝트 폴더에서 통과)·이번 수정과 무관.
- 같은 시각 실제 사건(기록): 21:05:54~21:06:04 관리자 입력이 하나도 없는데(로그 `action=` 없음·구매 기록 없음·원격 명령 없음·옥절 자동화 프로세스 없음) 화면이 탐색 결과→선택→구매창→상점으로 넘어가며 **번개 198→498, 크리 1313→1223(III 300/90)** → 관리자가 `crystals dropped … (no purchase screen seen; manual?)`로 감지하고 `exploration_raid_target_unverified`로 정지. 21:20 화면: 채팅창 열림·번개 52(8시간 시작에 446 사용) → **사용자 직접 조작**으로 판단. 관리자는 구매하지 않음.
- 반영: 재기동 대기(옥절을 사용자가 손으로 하는 중이라 재기동이 자동 정지를 풀면 안 됨). 끝나면 재기동 → 다음 10분 점검에서 `action=select_battle_facility` 확인.

## 2026-12-06 11:38 — 연속전투 메뉴가 열린 채 '탐색전투' 탭을 조용히 거절(희옥, 세 계정 공통 수정)
- 사용자(11:3x): "다에랑 희옥이는 탐색전투 정리도안하고 아레나도안돌고 뭐해요? 옥절은 탐색전투 돌린거맞아요?"
- 상황: 다에·희옥은 12-06 01:20 일시정지(user_pause)가 11:18 재기동 때 '정지 유지'로 남아 마을에 서 있었음 → 11:37 `queue_command resume`으로 재개. 다에는 바로 탐색 수령·판매 완료, 8시간 재시작은 번개 295·크리스탈 10(150 미만)이라 못 하고 죽던 30회로 넘어감(규칙대로, 구매 없음).
- 원인(희옥): 11:38:01 전투 시설 탭 → 연속전투 메뉴가 열림(전체 인식 `dungeon_home menu=repeat`). 다음 입력 `open_exploration`은 `ArenaCycle.tap`의 빠른 재확인에서 **아레나 규칙 `arena_home_repeat*` 앵커(아래 아이콘 줄)**를 요구하는데, '탐색전투' 아이콘이 COMPLETE로 빛나는 프레임에서는 앵커가 맞지 않아(`arena.facts(navigation_only=True)={}`) 매 틱 조용히 `False` → 로그 없이 수 분 정지. 전체 인식은 navigation 규칙으로 메뉴를 읽으므로 둘이 어긋남. 다에는 같은 순간 앵커가 맞아 통과.
- 변경(`swmanager/arena.py` `ArenaCycle.tap` explore_quick, `open_exploration`): 좌표 [562,514]·관측 `menu=repeat`는 그대로 요구. 아레나 앵커가 안 맞으면 새 프레임의 `navigation.facts`가 `dungeon_home`+`menu=repeat`일 때만 탭(승급 팝업 검사는 앞에서 그대로). 판매·구매·시작은 변경 없음(전체 인식).
- 시험: `tests/test_exploration_repeat_glow_20261206.py` 4개(세 계정 탭 [562,514]·전체 인식 0번, 아레나 앵커 경로 유지, 메뉴 닫힘·지도·빈 인식·팝업이면 안 누름, **실제 희옥 프레임**을 세 프로필로 판독: 옛 확인은 {} · navigation은 repeat). 수정 전 코드에서 실패 재현. 관련 17개 파일 202개 통과. 런타임 보류 파일 변화 없음. 프레임 `qa-native/exploration-repeat-glow-20261206/`.
- 옥절: 01:17 탐색 결과에서 판매 경고창이 관리자 입력 없이 열림(사용자 직접 조작으로 보임) → `exploration_sale_unverified` 정지. 11:26 게임 접속 순서의 탐색 단계는 마을에 완료 표시가 없다는 이유만으로 '진행 중으로 판단(남은 시간 미확인)' — **실제 진행 확인 아님**. 다음 10분 점검에서 창을 열어 남은 시간을 읽는지 확인 필요.
- 실제 진행: 희옥은 11:48 메뉴가 닫힌 뒤 다른 경로(`select_exploration_facility`)로 풀려 11:49 수령·판매·IV 1/3(크리 237→87)·8시간 시작. 옥절은 11:50 월드보스 뒤 10분 점검에서 창을 열어 보니 **끝나 있었음**(11:26 '진행 중 판단'은 틀림) → 수령·판매·IV 1/3(756→606)·8시간 시작, 11:56 마을 표시 07:55 남음. 다에는 크리 10이라 재시작 못 함(번개 450 모일 때까지 대기).
- 반영·남은 확인: [x] 11:53 재기동 반영(세 계정 기존 관리 시작) → [ ] 다음에 연속전투 메뉴에서 `open_exploration`이 바로 나가는지 실전 확인 → [ ] '완료 표시 없음 = 진행 중' 판정이 끝난 탐색을 놓친 문제(옥절 11:26) 개선 검토.

## 2026-12-09 남이 연 탐색 판매 창으로 멈춘 뒤 마을로 돌아오면 자동 재개 (사용자 "옥절은 왜저렇게 자꾸 멈춰요 ? 조치좀해요 제대로")
- 사실(12-08): 옥절 17:49(판매 경고 '영웅 등급 이상…'), 23:06(판매 확인 '2,510,000 마나석에 모두 판매…') `exploration_sale_unverified`.
  두 번 다 관리자 입력 없이 전리품 → 선택판매 → 확인 창이 1초 안에 연달아 열림(사람 조작으로 보임, 21:49 정지 화면도 소환 마법진).
  같은 시각 다에·희옥도 `exploration_screen_unverified`(23:07·23:08)·`exploration_transition_unverified`(23:12). 남의 판매에 답하지 않은 건 맞지만,
  화면이 마을로 돌아온 뒤에도 수동 재개까지 정지(옥절 2시간 17분·41분, 다에 33분).
- 수정(`exploration.recover`, 세 계정): 사유가 위 세 가지이고 우리 판매·구매 흔적(task operation/operation_kind/purchase_sent/product_verified,
  worker operation, 미확인 장부)이 없을 때, 복구 확인(1분 간격)에서 마을을 두 번 연속(각각 새 캡처 재확인) 보면 재개. 판매 창 자체에는 절대 입력 안 함,
  중간에 다른 화면이면 횟수 초기화, 사용자 정지(manual_pause)는 유지. 백업 `swmanager/exploration.py.bak-20261209-0850`.
- 시험: 새 `tests/test_exploration_foreign_sale_home_20261209.py` 6개(수정 전 3개 실패) + 탐색 관련 85개 통과.
- 반영: 08:42 재기동. 남은 확인: 다음 발생 때 `… recovered: village verified twice` 로그.

## 2026-12-13 15:3x — 던전 진입 직후 시작된 탐색 확인이 월드맵에서 멈춤(다에 보고, 세 계정 · v1.4.23)

- 사용자: "다에조치해"
- 증상:
  - 15:33:57.3에 번개 대기(energy hold)가 죽던 자동 복귀(`initial` 티켓)로 포털을 눌렀다(`open_repeat`).
  - 0.6초 뒤, 아직 바뀌지 않은 마을 프레임에서 탐색 확인(probe)이 시작됐다('exploration state/time unknown; opening it to check').
  - 화면은 월드맵(`dungeon_world`)으로 바뀌었다. 탐색 확인은 이 화면을 처리하지 않아 모르는 화면으로 셌고, 그동안 다른 작업도 막았다.
  - 15:36:58에 180초가 지나 `exploration_screen_unverified`로 멈췄다(15:35 재기동은 시계를 멈추지 않음). 15:47 멈춤 자동 복구가 게임을 재시작해 재로그인했다.
- 원인: `idle_probe_due`는 'initial' 던전 티켓이 있을 때 확인을 허용한다(첫 탭 전의 안전한 틈이라는 설계). 그러나 그 티켓이 이미 탭해 화면 전환을 기다리는 중(`w.expected`)인지는 보지 않았다.
- 수정(`swmanager/exploration.py`):
  - `idle_probe_due`: 자기 탭의 화면 전환을 기다리는 중(`w.expected`가 있음)이면 확인을 시작하지 않는다.
  - `release_for_dungeon_entry`(새로 추가): 아직 아무것도 보내지 않은 확인(claim)이 던전 티켓이 있는 상태에서 월드맵·카이로스 목록·전투 지도를 보면, 그 경로를 던전 진입에 돌려준다. 확인은 10분 뒤 마을에서 다시 한다. 구매·판매·탐색 시작을 보낸 뒤에는 돌려주지 않는다.
- 검증:
  - `tests/test_dae_exploration_entry_20261213.py` 7개 통과(심연 안내창 2개 포함, 설계 14 같은 날 절). 수정 전 코드에서는 6개가 실패·오류.
  - 탐색·마을·접속 순서·안내창 관련 시험 274개 모두 통과.
  - 실제 반영: 15:55 재기동.

## 2026-12-14 09:04 칸다소바: 탐색 판매 중 '6성 전설 룬' 경고창에서 정지 (v1.4.26)

사용자: "칸다소바 왜또멈췄니"

- 경과: 09:04 탐색 보상을 받고 선택 판매 → 판매 확인 '예'까지 정상. 이어 "6성 전설 등급이거나 6성 +12이상 강화된 룬이 포함되어 있습니다. 정말 판매하시겠습니까?"(오늘 하루 다시보지 않기 칸 있음)가 떴다. 공용 판독은 `sale_warning`(warning_confirmed·dont_show_label·unchecked)으로 읽었지만, 탐색은 '영웅 등급 이상 보석/연마석' 경고창(`exploration_sale_warning`)만 알아 모르는 화면으로 180초를 세고 09:07:27 `exploration_screen_unverified`로 정지. 09:17 멈춤 복구는 판매 확인 대기 중이라 재로그인하지 않았다.
- 조치(`exploration.tick`, 세 계정): 탐색이 직접 보낸 판매(operation_kind='sale', operation 있음) 중에 확인된 `sale_warning`이면, 던전·인페라스 판매와 같은 규칙으로 처리한다(설계 07 11-09 '판매 경고도 자동 예', 11-19 '다시보지 않기' 1번 체크). '오늘 하루 다시보지 않기'가 비어 있으면 판매 1건당 1번 체크하고(프로필 `check_sale_warning_dont_show`), 2초 안에 표시가 안 바뀌어도 '예'(`confirm_sale_warning`)를 누른다. 탐색 판매가 아닌 경고창은 누르지 않는다.
- 검증:
  - 실제 화면 `tests/data/explore-rune-warning-20261214/warning-1000.png`: 세 프로필 모두 `sale_warning`으로 읽힌다.
  - `tests/test_exploration_rune_warning_20261214.py` 4개 통과. 수정 전 코드에서는 2개가 실패한다.
  - 탐색 관련 시험 156개 모두 통과.
- 실제 반영(09:22 재기동): 칸다소바가 '다시보지 않기' 체크(09:22:17) → '예'(09:22:19)를 실제로 눌렀고 판매가 끝났다(SOLD 표시 확인). 그런데 바로 `exploration_sale_unverified`로 다시 멈췄다. SOLD 표시 대기 15초를 18분 전 판매 확인 시각(`financial_at`)부터 셌기 때문이다.
- v1.4.27 조치: 전리품 화면의 SOLD 대기를 마지막 판매 입력(판매 확인·경고 '예'·다시보지 않기 체크) 시각부터 센다(선택 화면의 기존 대기와 같은 방식). 시험 1개를 추가해 5개 모두 통과했고, 탐색 관련 시험 157개도 모두 통과했다.

## 2026-12-14 14:1x 칸다소바: 카이로스 던전 '용의 던전' 8시간 탐색 (v1.4.28)

- 사용자: "카이로스던전 용의던전 8시간으로 해주면돼".
- 원인: 칸다소바(account3 identity `hunik`)는 탐색 목록에서 '이계 던전'·'이계 레이드'가 잠겨 있다(09:33 캡처). 그래서 12-11부터 chaos5 입구를 못 찾고 `raid_entry_unverified`로 창만 열고 닫았다. 탐색이 비어 있었음.
- 새 대상 `kairos_dragon8`(`exploration.TARGETS`, `managed(account)`):
  - 로비: 밝은 '카이로스 던전' 줄(`kairos_lobby_label_20261214.png` [765,167,900,198]) → `open_exploration_kairos` [832,182]. 없으면 `kairos_entry_unverified`로 닫고 나옴.
  - 카이로스 창: 11월 초 예전 대상이 바로 '용의 던전 심연 Hard 8시간'이라 그때 규칙 `preparation`(카이로스 제목·'용의 던전 심연 Hard'·'탐색 전투 시간 선택')이 그대로 남아 있음 → `kairos='dragon'`. 8시간 칸 선택 템플릿 `eight_selected.png`에 가격 500이 들어 있어 선택된 8시간 칸이 가격도 증명.
  - 다른 던전(또는 다른 층)이 보이는 카이로스 창 = `exploration_kairos`: 왼쪽 목록에서 '용의 던전' 줄(`kairos_dragon_row_20261214.png`, 목록 안 어디든)을 **1번만** 누름. 그래도 확인 안 되면 `kairos_target_unverified`로 닫음. 8시간 칸이 두 번 눌러도 선택으로 안 보이면 같은 이유로 닫음(같은 입력 3번 → `exploration_transition_unverified` 정지가 나지 않게).
  - 시작: 레이드 시간창과 같은 규칙. 크리스탈 허가가 없고 번개 < 비용이면 시작을 누르지 않고 `funds_wait`. 허가(탐색은 무조건, 하루 3번)가 있으면 시작 → 게임 충전창 → 상점 IV(500/150)만.
  - 결과창 '다시하기'는 `kairos=='dragon'`·8시간일 때만. 아니면 '던전 선택' → 로비 → 카이로스(확인 경로).
  - 레이드 상세창·레이드 시간창은 chaos5 대상에서만 진행(용의 던전 대상이 보면 닫음).
  - 요청('탐색 8시간 시작')·접속 순서 탐색 단계(`morning_routine`)·10분 점검·`replay_chores`·관리자 제목('탐색전투 · 카이로스 용의 던전')도 새 대상 포함.
- 설정: `manager-config.json` `accounts[account3].identities.hunik.exploration={"target":"kairos_dragon8","recharge_enabled":false}`(칸다소바만). 다에·옥절·희옥은 chaos5 그대로.
- 시험: `tests/test_exploration_kairos_dragon_20261214.py` 17개(실제 09:33 로비 프레임 세 프로필, 예전 용의 던전 창 세 프로필, 분기·반복 방지·크리스탈 조건·요청). 탐색·접속 순서·보고 관련 시험 246개 통과.
- 실제 확인: 14:18 재기동. 칸다소바는 재개 직후 거인 30회 시작 → 14:20 교대 시각(120분 지남)으로 희옥 전환. **다음 칸다소바 차례에 카이로스 용의 던전 8시간 실제 시작 확인 남음.** 직접 adb 탭은 자동 모드 분류기가 거절해 화면은 봇 진행 중 캡처로만 확인.

### 2026-12-14 16:29 칸다소바 첫 실전: 카이로스 창에서 용의 던전을 누르지 않고 닫음 (v1.5.2)

- 교대 직후 10분 점검이 로비 → 카이로스 창(`exploration_kairos`, 다른 던전 표시)까지는 갔다. 그런데 용의 던전 줄을 누르지 않고 곧바로 닫았다(`kairos_target_unverified`).
- 원인:
  - 화면이 바뀐 첫 프레임(streak 1)에서는 `execute`가 같은 화면을 한 번 더 확인하려고 입력을 보내지 않는다.
  - 그런데 `dragon_row_sent` 표시는 그보다 먼저 tick에서 붙었다. 그래서 다음 프레임은 '이미 한 번 눌렀다'로 보고 나왔다.
  - 8시간 칸의 `dragon_eight_sent` 횟수도 같은 문제가 있었다.
- 수정: 두 표시는 `execute`에서 탭이 실제로 나간 뒤에만 붙인다.
- 시험: 첫 프레임에 입력이 없으면 표시도 없고, 다음 프레임에서 용의 던전 줄을 누르는지 확인한다(1건 추가, 18건 통과). 탐색 시험 79건도 통과했다.
- 남은 확인: 다음 점검(재시도 10분 뒤 또는 시탑이 끝난 뒤)에서 용의 던전 → 8시간 → 시작까지 가는지. 번개가 450보다 적으면 IV 1번을 산다(탐색 재시작 규칙, 하루 3번).

## 12-15 22:38 탐색 중 던전 시작 창 '7일간 다시 보지 않기' (v1.9.5)
- 증상: 옥절이 죽던 연속전투를 시작하자 "전투 진행 시 탐색 전투가 일시 정지됩니다" 창이 떴다. 22:38과 22:51 두 번 `battle_continue_checkbox_unverified`로 멈췄고, 사용자가 직접 체크하고 진행했다.
- 원인: 게임이 체크 상자 글자를 '오늘 하루 다시 보지 않기'에서 **'7일간 다시 보지 않기'**로 바꿨다. 글자가 짧아져 상자가 9px(1000 기준) 오른쪽으로 옮겨졌고, 등록된 글자 견본과 맞지 않아 상태를 'unknown'으로 읽었다. 15초 뒤 안전 정지.
- 사용자 지시(22:5x): "담번에 발생하면 너가 7일닫기누르고 돌리도록 조치해놔".
- 변경(`battle_continue.remember_facts`):
  - 글자 견본 두 가지를 각자의 상자 위치와 함께 본다. 옛 글자는 상자 (388,281)–(411,304), 새 글자(`templates/live/continue_remember_label_7d.png`)는 (397,281)–(420,304).
  - 맞는 쪽 상자에서 체크를 판정하고, 그 중심(408.5,292.5)을 누른다. 그 뒤 새 화면에서 체크를 확인하고 '예'를 누르는 기존 흐름은 같다.
  - 탐색 예약 창(`exploration.py`)도 같은 함수를 쓰므로 함께 적용된다.
- 시험: `tests/test_battle_continue_7d_20261215.py` 3개(실제 옥절 화면 미체크·체크 판정, 세 계정 프로필 모두 인식). 관련 기존 시험 53개 통과.

## 12-17 09:41 탐색 예약 창 인식 실패 — '7일간' 글자가 창 견본에도 있었음 (v1.12.6)
- 증상: 다에 09:38 탐색 완료 → 룬 판매 → 재시작 → 번개 161이라 IV 구매(크리스탈 736→586, 오늘 1/3) → '8시간 시작'. 이어서 '연속 전투 종료 후 탐색 전투가 시작됩니다. 탐색 전투를 예약하시겠습니까?' 창이 떴으나 `observed=unknown`으로 2분 → 09:41 `exploration_start_unverified` 정지. (09:39 미션 설정 재기동이 겹쳤지만, 재기동 뒤에도 창을 'unknown'으로 읽은 것이 정지 원인.)
- 원인: 예약 창 규칙(`templates/exploration/rules.json` `reservation`)의 견본 4개 중 `reservation_today_20261116.png`가 옛 '오늘 하루 다시 보지 않기' 글자라 점수 0.868(기준 0.98). 12-15 v1.9.5는 체크 상자 판정(`remember_facts`)만 새 글자에 맞췄고, '탐색 예약 창도 함께 적용된다'는 기록은 창 인식 자체에는 해당되지 않았다.
- 변경: 규칙 견본에 `alternatives`(대체 견본 목록)를 허용하고 `reservation_7d_20261217.png`(같은 영역 (420,280,614,304))를 넣었다. 다른 견본 3개(문구·예·아니오)는 그대로 필수.
- 조치: 사용자 지시("다에 계정 멈췄잖아 조치하라니")로 09:42 창의 '예'를 직접 눌러 예약 → 탐색 진행 창(PAUSE, 연속전투 뒤 시작) 확인 → 재개, 09:43 죽던 심연 하드 진행.
- 시험: `tests/test_exploration_reservation_20261116.py` `test_seven_day_label_dialog_all_accounts`(실제 다에 화면, 세 계정 프로필, 1000·1920 크기, 견본 영역 가리면 인식 안 함) 포함 reservation·battle_selection 40개, test_exploration 30개 통과.
