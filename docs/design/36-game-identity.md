# 36. 한 창에서 다른 게임 계정 쓰기 (게임 계정 이름별 기록 분리)

## 배경 (사용자 2026-12-09 13:3x)

> "3번 희옥을 지금 훈익이란 계정을 바꿔서 월드아레나 돌리려고하는데 기존 희옥 기록때문에 안돌아가네 / 방법없을까? 희옥은 다시 쓸거라 영향받으면 안돼 / 그리고 훈익은 붉은번개 제일윗던전 룬파밍 30회에 거인의던전위주로 돌려야해 / 얘는 특정성이있어"

- 12:35쯤 3번 창(MuMu Device-2, 127.0.0.1:16448)에서 희옥 → 훈익으로 다시 로그인함.
- 13:27:08 카톡 '3번 월드아레나 30판 시작'이 거절됨. 원인: `world_arena_live.request_batch_start`는 `world-arena.sqlite3`의 `rta_matches`에서 **account3**의 오늘 판수를 셈. 희옥이 오늘 이미 30판(14승 16패)을 했으므로 '오늘 날개를 모두 사용' 판정이 나옴. `world_arena_task.wing_observation`(남은 0)도 희옥의 것.
- 모든 계정별 기록이 **창 번호(account3)**에 묶여 있음.
  - `ledger.sqlite3` `account_flags`: 던전 선택, 탐색·월드보스·월드아레나 작업 상태 등.
  - 월드아레나 경기 기록 `world-arena.sqlite3`.
  - 월드아레나 프로필(즐겨찾기·초상) `profiles/world-arena-account3.json`.
  - 그래서 다른 게임 계정을 같은 창에 쓰면 기록이 섞이고 막힘.

## 설계

창 번호(account3)는 그대로 둔다. MuMu 연결, 창 위치, 화면 인식, 판매·구매 안전 장치가 모두 이 번호에 묶여 있기 때문이다. 대신 **"지금 이 창에 로그인한 게임 계정"(identity)**을 따로 둔다.

1. 설정: `manager-config.json` 해당 계정의 `identities`.
   ```json
   "identities": {"hunik": {"summoner_name": "훈익",
                            "world_arena_profile": "profiles/world-arena-account3-hunik.json",
                            "dimension_auto_region": "karzhan",
                            "initial_flags": {"dungeon": "giant"}}}
   ```
   - 키(`hunik`)는 ASCII로 쓴다.
   - 지정한 값만 기본 설정을 덮어쓴다.
2. 현재 로그인 계정은 `data-runtime/game-identity.json`(`{"account3": "hunik"}`)에 기록한다.
   - 없거나 빈 값이면 원래 계정(희옥)이다.
   - **관리자 시작 시 적용**한다. 바꾼 뒤에는 재기동한다.
3. 적용 모듈 `swmanager/game_identity.py`.
   - `apply(cfg)`가 `load_config` 안에서 실행되어 계정 설정에 위 값을 덮어쓴다.
   - `account['identity']='hunik'`을 표시한다.
4. 상태 플래그 분리: `Store.scopes={'account3': 'hunik'}`.
   - `flag()`가 `account3#hunik` 키로 읽고 쓴다.
   - 희옥의 `account3` 플래그는 그대로 보존되므로, 돌아오면 희옥 상태가 그대로 살아난다.
   - 예외(창 단위로 공유): `manual_pause`(사용자 정지), `crystal_blocked`(크리스탈 안전 정지).
   - 구매·판매 미해결 작업(`operations`)도 창 단위로 그대로 둔다. 안전 장치가 더 넓게 걸리는 쪽이다.
5. 월드아레나 경기 기록 분리: identity가 있으면 `data-runtime/identity-<키>/world-arena.sqlite3`를 쓴다.
   - 희옥의 오늘 판수, 통계(명예훈장), 승패에 섞이지 않는다.
6. `initial_flags`: 그 identity의 플래그가 비어 있을 때만 한 번 넣는다(훈익 던전 = 거인의 던전).
7. 차원 자동 시작 지역: `dimension_auto_region`(기본 인페라스 `inferath`). 훈익은 카르잔(목록 맨 위, 포효하는 야수의 숲 5단계 30회).

## 영향 없는 것
- 학습 데이터: 승패 학습은 옥절(account2)만 쓴다. 3번 창의 어떤 계정 결과도 학습에 안 들어감(AGENTS 규칙).
- 크리스탈 규칙: 창·계정 관계없이 동일하다(탐색 IV 예외 포함, 하루 3번 한도는 플래그 분리로 계정마다).

## 진행 상황 (2026-12-09)
- [x] `swmanager/game_identity.py` + `app.load_config` 적용, 시작 로그 `game identity hunik (훈익)`
- [x] Store 스코프(`store.py` `flag`), `manual_pause`·`crystal_blocked`는 창 단위
- [x] 월드아레나 기록 DB 분리(`world_arena_live` journal)
- [x] 차원 자동 지역(`dimension.consider_auto`)
- [x] 프로필 없는 identity는 엔진 미연결(`engine.py` `install_local_policy` 건너뜀; 13:39 첫 재기동이 여기서 시작 실패 → 수정)
- [x] 시험 `tests/test_game_identity_20261209.py` 8개 통과(수정 전 코드로 2개 실패 확인), 차원 관련 58개 통과
- [x] 기존 플래그 이관 `tools/split_identity_flags.py --apply`(13:39, 관리자 정지 중)
  - 3번 플래그 34개를 `account3#hunik`에 복사(카르잔 배치·탐색 타이머 등 12:35 이후 훈익 상태).
  - 희옥 기록 15개(월드아레나 30판, 월드보스, 아레나 승점, 던전 우선 등)는 훈익에 넣지 않음.
  - 희옥 쪽에서는 12:35 이후 훈익 상태 14개(차원·탐색 타이머·자원 스냅숏)를 지움 → 희옥 복귀 시 화면에서 다시 확인.
  - 백업 `data-runtime/identity-split-account3-20261209-133919.json`.
- [x] 13:44 재기동: 3번 = 훈익, 던전 giant, 차원 karzhan 28/30 이어서 관리, 오늘 월드아레나 0판
- [x] 훈익 월드아레나 프로필 (14:1x 아래 "훈익 로스터" 절) → `identities.hunik.world_arena_profile`, 14:22 첫 매칭·픽 확인
- [x] 카르잔 30/30 뒤 거인의 던전 진입 실제 확인: 13:50:27 카르잔 끝 → 룬 선택판매 → 13:50:53 `거던 · 심연 하드` 진행(번개 1,088)
- [x] 희옥 복귀 절차 실제 확인(12-09 17:59 닉네임 자동 전환 → 재기동, 설계 40). 이후 3번은 봇이 희옥·훈익을 교대 관리(설계 40).

## 바꾸는 법
- 훈익 → 희옥: 관리자 끄기 → `data-runtime/game-identity.json` 삭제 → 재기동. 희옥 플래그(`account3`)·기록이 그대로 쓰임.
- 희옥 → 훈익: `{"account3": "hunik"}` 쓰고 재기동. 훈익 플래그(`account3#hunik`)가 이어짐(이관은 처음 한 번만).
- 게임에서 계정을 바꾸기 전에 대시보드에서 3번을 '정지'해 두면 안전함(정지는 창 단위라 바꾼 뒤에도 유지 → 재기동 후 '재개').

## 파일
- 백업: `swmanager/{app,store,world_arena_live,dimension,engine}.py.bak-20261209-1340`, `manager-config.json.bak-20261209-1340`.

## 훈익 로스터 (2026-12-09 14:1x, 사용자 "너가직접조작해요 나지금 집이아님")
- 관리자를 잠깐 끈 상태에서 3번 창을 직접 조작했다. 연속전투 창 접기 → 빈 땅 탭(시설 선택 해제) → 몬스터 → 격자 보기 → 8마리를 하나씩 눌러 이름 확인 → 닫기. 판매·구매·소환 입력은 없었고, 거던 연속전투는 그동안 계속 진행됐다.
- 훈익 몬스터 **8/120**, 즐겨찾기 설정 없음.
  - 40레벨: 리암 25711(물), 베라드 14411(물), 카일 24811(물), 코나미야 10911(물), 온교우키 25115(암), 랙돌 16615(암).
  - 1레벨: 엘라드리엘 17013, 바란티스 22214. 픽 목록에서 뺐다.
- 증거 `evidence/account3-hunik-roster-20261209/`(h6 격자, info0-7 이름, names.png).
  - 초상 판독(`rta_local.portraits.scores`) 8/8이 게임 표시 이름과 일치했다.
  - 템플릿 `profiles/templates/world_arena/rosters/account3-hunik/`의 자기 판독은 0.986 이상.
- 프로필 `profiles/world-arena-account3-hunik.json`(account=account3, favorites 6).
- `Controller` 최소 몬스터 수를 10 → 6으로 낮췄다(5픽 + 1 여유; 다른 계정은 14마리 이상이라 영향 없음). 시험 HunikProfile.
- 희옥용 `FIXED_CORE`·`LEADER_ORDER['account3']` 몬스터는 훈익에게 없으므로 적용되지 않는다.
- 14:22:16 로컬 명령 큐(대시보드 버튼과 같은 경로) '3번 월드아레나' → `start applied batch=30`, 각인 경고 확인 → 픽 온교우키·리암·코나미야.

## 훈익 로스터 12-10 (2026-12-10 19:3x, 사용자 "훈익계정 즐겨찾기몬스터 사진처럼 바꿨는데 세팅좀해줄래 / 룬말고 몬스터 구성이 저거니까 실레나 돌릴수있게")
- 사용자가 게임에서 즐겨찾기를 12마리로 바꾸고 몬스터 상자 사진을 보냈다. 그때 3번 창은 사용자가 직접 룬 관리 중(user_pause)이라 화면 입력·캡처 조작 없이 사진만 썼다.
- 판별(`rta_local.portraits.scores`, 1위 점수): 랙돌 16615(.91, 정보창 이름 '랙돌'로도 확인), 온교우키 25115(.98), 아나벨 16111(.98), 갑수 28915(.99), 레오 16613(.93), 마샤 23512(.99), 시즈카 25011(.98, 룬 화면 'Lv.40 시즈카'로도 확인), 싱저 16813(.99), 베로모스 19215(.99), 리리 25613(.98), 라이카 16612(.87, 색 일치 .97), 바란티스 22214(.99, 12-09에는 1레벨이라 뺐던 몬스터, 지금 40레벨).
- 프로필 `profiles/world-arena-account3-hunik.json` favorites 6 → 12. 리암·베라드·카일·코나미야(물)는 사용자 구성에 없어 뺐다(템플릿 파일은 남김).
- 템플릿: 사진(2000×1088 창 → 게임 0.978배)의 칸을 (3,2)-(128,127)로 잘라 73×73. 랙돌·온교우키는 12-09 원본 해상도 템플릿 유지(사진 쪽은 왕관 표시가 겹침).
- 확인: 어댑터 판독(`WorldScreenAdapter.identity`, 풀·팀줄 두 경우) 12/12 일치, `Controller`·`SkillPanel` 생성 정상, 12마리 스킬 아이콘 모두 있음. 시험 `test_game_identity_20261209` 17개 통과.
- 즐겨찾기 바뀜은 경기 중 갱신(hot reload)이 거부하므로 관리자 재기동으로 반영.
- 남은 확인: 실제 첫 밴픽에서 픽 목록 12마리 인식·픽(다음 훈익 월드아레나 때).

## 닉네임 자동 전환 (2026-12-09 14:2x, 사용자 "훈익이하다가 언제든 희옥으로 넘어갈수도있음 / 3번은 그럼 닉네임 인식해서 돌리게허던지해줘")
- 마을 왼쪽 위 'LV100 MAX' 아래 닉네임을 이미지로 비교한다.
  - 템플릿 `profiles/templates/identity/<계정>-<키>.png`: `account3-default.png`=희옥(12-08 15:00 화면), `account3-hunik.png`=훈익(14:1x 화면).
  - 시험 화면에서 희옥 3장·훈익 3장 모두 점수 1.0, 차이 0.6. 몬스터 창처럼 이름칸이 없는 화면은 판정 없음.
- `game_identity.watch`(engine `_tick`, 관찰 직후): `identities`가 있는 계정만 본다(지금은 3번). 마을(`dungeon_home`, 연속 2프레임)에서 20초마다 읽는다.
  - 현재와 다른 등록 계정이 **2번 연속** 읽히고 판매·구매 작업이 없으면:
    1. 작업자를 정지한다(`game_identity_switch`).
    2. `game-identity.json`을 고친다.
    3. 자동 재기동한다.
  - 재기동은 `RESTART_HOLD`(새 월드아레나 매칭 보류)를 만든다. 모든 계정이 월드아레나 경기 밖이고 판매·구매 작업이 없을 때(최대 20분 대기) `tools/relaunch_manager.py`를 띄우고 자기 대시보드 창을 닫는다(WM_CLOSE).
  - 도우미는 옛 프로세스가 끝나길 기다렸다가 오버레이·감사 보조 프로세스를 정리하고 `explorer.exe run-manager.vbs`를 실행한다.
  - 10분 안에 다시 전환이 일어나면 오판으로 보고 전환 대신 정지한다(`game_identity_loop`). 등록 안 된 닉네임은 로그만 남긴다.
  - 전환 기록은 `data-runtime/game-identity-switches.json`, 도우미 기록은 `data-runtime/relaunch.log`.
- 확인한 것:
  - 시험 `tests/test_game_identity_20261209.py` 16개 통과.
  - 시험 창에서 WM_CLOSE 닫기 성공.
  - 14:19 실제 재기동을 `relaunch_manager.py`로 수행: 옛 관리자 종료까지 9초 기다린 뒤 다시 실행, 14:19:41 훈익 적용, 3번 월드아레나 엔진 연결(banner watch started).
- 아직 실제로 못 본 것: 게임에서 희옥으로 다시 로그인했을 때의 자동 전환(사용자가 바꿀 때 확인).
- 백업: `swmanager/engine.py.bak-20261209-1430`, `reports.py.bak-20261209-1430`, `world_arena.py.bak-20261209-1420`, `manager-config.json.bak-20261209-1430`.

## 2026-12-09 14:48 훈익 결과 화면 정지 (사용자 "훈익 멈췄다 등급배정때매 그런거같아 / 로직수정하지말고 너가 알아서 다시 돌려")
- 14:37:07 `close_result` 두 번 뒤, 승리 결과 화면(배치 3판 표시)이 닫히지 않은 채 11분 대기했다. 배치(등급 배정) 경기가 끝난 직후다.
- 사용자 지시에 따라 로직은 고치지 않았다. 14:48 결과 화면 아래쪽을 직접 한 번 탭 → 로비 → 14:49:16 봇이 매칭을 다시 시작 → 14:49:37 밴픽 진행.
- 기록: 훈익 10판(7승 3패), 게임 날개 21/30.
- 남은 확인: 배치 종료 결과 화면을 봇이 못 닫는 원인. 같은 일이 또 생기면 그때 조사(사용자가 수정 보류).
