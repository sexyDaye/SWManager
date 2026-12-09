# 월드아레나 승률 개선 작업 노트

작업이 중간에 끊겨도 이 파일만 보고 이어서 진행할 수 있도록 정리합니다.
마지막 갱신: 2026-11-09 (작업 시작)

## 사용자 요청
1. 상대 픽 인식 + 밴 개선
2. 데이터 기반 픽·리더 (계정별)
- 순서대로 진행. 진행 상황은 이 파일에 계속 기록.
- 재기동은 반드시 `powershell -NoProfile -ExecutionPolicy Bypass -File tools\restart-manager.ps1` (기존 창 닫고 재기동).

## 분석 결과 요약 (2026-11-09)
- 데이터: 우리 경기 312판(`data-runtime/world-arena-evidence/<match>/NNNN.json` + `data-runtime/world-arena.sqlite3`),
  분석 스크립트 `tools/analyze_world_arena.py`.
- 외부: Lucksack 시즌39 가디언(All, rank=102) 통계. API는 브라우저에서만 열림(직접 요청은 Cloudflare 403).
  - `https://api.lucksack.gg/monsters/<com2us_id>/summary?season=39&rank=102`
  - `https://api.lucksack.gg/monsters/<id>/solo?season=39&rank=102&limit=100&offset=0&order_by=played_against&order_direction=desc&min_played_with=100&min_played_against=100`
    - solo 레코드: other_unit, played_with, winrate_with(같은 팀), played_against, winrate_against(이 몬스터가 상대를 만났을 때 승률)
- 결과: 1번 37%(153판), 2번 47%(159판). 2번 선픽 70% / 후픽 36%.
- 원인
  1. 밴 단계에서 상대 5마리 중 인식 0마리가 61%(191/312), 5마리 전부 인식은 0판.
  2. 밴: 인식 0 → `opponent:0`(상대 첫 픽), 1~2마리 인식 → 그 안에서만 선택.
     후픽 때 "인식한 몬스터 중 밴" 승률 27%/26% vs "첫 픽 밴" 67%/50%.
  3. 픽: 보이는 풀 순서 + 고정 우선순위(2번 FIXED_CORE). 상대 대응 거의 없음.
  4. 점사: 딸피 대상 비율 승/패 모두 약 82% → 승패 차이 원인 아님.

## 관련 코드 위치
- 드래프트 화면 인식: `swmanager/world_arena_adapter.py` (`opponent_identities`, pick/ban/leader frame 생성)
- 드래프트 정책: `rta_local/policy.py` `DraftPolicy` (`pick_order`, `ban`, `leader`), `LocalController.plan`
- 기본 컨트롤러: `swmanager/world_arena.py` `Controller.plan`
- 초상화 매칭: `rta_local/portrait.py`, 데이터 `data-reference/swarfarm/portrait-*.np*`
- 프로필: `profiles/rta-local-account1.json`, `profiles/rta-local-account2.json` (favorites = 보유 목록)

## 진행 상황
- [x] 1-1 상대 초상화 인식 실패 원인 파악
  - 기존 `CatalogOpponentPortraits`(SIFT 키포인트, swarfarm 아이콘)가 85px 초상화에서 특징점이 부족해 거의 실패.
    시간 문제 아님(0.02s). 
- [x] 1-2 인식 개선 + 증거 이미지로 검증
  - `rta_local/portrait.py` `DenseCatalogPortraits`: 각성 아이콘 1181장에 얼굴 템플릿(TM_CCOEFF) + 색상(chroma)으로
    속성 변형 구분. 축소 이미지로 상위 40개만 정밀 비교 → 약 40ms/초상화. 슬롯별 캐시(재검증 0.1ms).
  - 기준: 점수 ≥ .84, chroma ≤ .13(카탈로그 아이콘과 드래프트 타일 색감 차이), 점수 .03 이내는 변형으로 보고 색이 가장 가까운 것.
  - `rta_local/runner.py` `PolicyAdapter.opponent_identities`: dense 먼저(프레임당 새 슬롯 2개까지), 그다음 기존 SIFT.
    `install_local_policy`에서 미리 로드.
  - 검증: 우리 쪽 초상화 600개 중 599 정답 / 1 오답(율리안 속성 변형) / 0 미인식.
    상대 밴 화면 293판: 5마리 전부 226판, 4마리 이상 285판 (기존: 0마리 61%).
  - 테스트 `tests/test_wa_opponent_recognition.py`, 기준 화면 `evidence/wa-opponent-20261109/`.
- [x] 1-3 밴: 인식 3마리 미만이면 상대 첫 픽 밴 (`DraftPolicy.BAN_MIN_KNOWN=3`)
  - 3마리 이상 인식 시 밴 선택은 기존 위협 모델. 2-x에서 데이터 기반으로 교체 예정.
- [x] 2-1 Lucksack 데이터 프로젝트에 저장 (`data-reference/lucksack-s39/`)
  - 실제로 된 방법: 내장 브라우저에서 lucksack.gg 페이지를 열고 JS로 API 호출(요청 간 0.45s) →
    압축 텍스트(`packed.txt`, 승률은 천분율, 판수는 /10)를 두 번에 나눠 읽어 파일로 저장 →
    페이지에서 계산한 체크섬과 일치 확인(38603자, 8338개 숫자, 262472200).
  - 안 된 방법: Python/curl 직접 요청(Cloudflare 403, 우회 시도 금지), localhost로 POST/iframe/popup(페이지 정책으로 차단).
    `tools/receive_json.py`는 그 시도의 흔적이며 현재 사용하지 않음.
  - 변환: `python -X utf8 tools/build_meta_stats.py data-reference/lucksack-s39/packed.txt`
    → `stats.json` (요약 82종, 상대 승률 1747쌍, 조합 842쌍). 2026-11-09 07:49Z 수집.
  - 범위: 1·2번 보유 몬스터 전부(요약 + 상대 상위 50 + 같은 계정 보유 파트너), 자주 만나는 상대 요약.
- [x] 우리 기록 통계: `python -X utf8 tools/analyze_world_arena.py --own-stats`
  → `data-runtime/world-arena-own-stats.json` (계정별 출전 몬스터/리더 [판수, 승수]). 가끔 다시 생성.
- [x] 2-2 픽 점수
  - `rta_local/meta_stats.py` `MetaStats`: 승률 차이(0.01=1%p)를 표본 크기로 축소
    (상대/조합 prior 1500판, 요약 3000판, 우리 기록 30판).
    - popularity: 가디언 픽률 5% 기준 log 스케일 ±4%p, 가디언에서 안 쓰이는 몬스터는 -4%p
      (가디언 승률은 다 50% 근처라 픽률이 더 강한 신호).
    - 우리 기록은 50%가 아니라 계정 평균 대비(1번 평균 약 35%).
  - `DraftPolicy._rank_picks`: 기존 기계적 점수 + `DATA_WEIGHT(2.5)×%p`(승률+인기+상대별+조합) + `OWN_WEIGHT(0.5)×%p`.
    - 처음 1.2로 했더니 유지 타입 점수(최대 19)에 묻혀 거의 안 바뀜 → 2.5.
  - 2번 FIXED_CORE(바네사·카밀라·갑수·미스티)는 사용자 지정이라 유지.
  - 비교 결과(예): 1번 vs 손대성 첫 픽 유지 이타도리 → 어둠 슈타르크·갑수, 2번 vs 바람 슈타르크 → 베라모스(상대 승률 58%).
- [x] 2-3 리더/밴
  - 리더: 가디언 리더 사용률(속성 리더는 해당 속성 3마리 미만이면 절반) + 2×우리 리더 기록(계정 평균 대비).
    데이터 없으면 기존 방식. 예: 1번 슈타르크 없으면 갑수→베라모스, 2번 테츠야→갑수.
    우리 팀에 속도 제한(레오 등)이 있으면 공속 리더는 0점(기존 규칙 유지, test_rta_local이 잡아줌).
  - `tests/test_rta_leader_ack_replay.py`는 녹화 당시 리더(다프니스) ACK 검증용이라 데이터 끄고 실행.
  - 전체 테스트 1288개: 실패 8개는 작업 전부터 있던 것(channel_convenience, initial_entry, progress_reader,
    remote_and_images, rta_user_failures first_picker, screen_reconcile, uiux, world_arena_batch).
  - 밴(3마리 이상 인식 시): 기존 위협 점수 + `DATA_WEIGHT×%p`(우리 5마리가 그 몬스터 상대로 지는 정도 + 그 몬스터 승률).
  - 테스트: `tests/test_wa_draft_data.py` (작은 가짜 데이터로 고정 검증).
- [ ] 테스트, 재기동, 실전 확인

## 작업 로그
- 2026-11-09: 분석 완료, 이 파일 생성.
- 2026-11-09 16:57: 1·2단계 코드 반영 후 관리자 재기동(기존 창 닫음). 1번 번개 대기, 2번 죽던 정상 복귀.
  월드아레나는 오늘 날개 소진(마지막 경기 10:38)이라 실전 드래프트 확인은 다음 월드아레나 실행 때.

## 다음에 확인할 것 (실전)
- 드래프트 로그(`world_arena action=ban/pick/leader`)와 증거 프레임의 `monster_ids`가 5마리 채워지는지.
- 다시 분석: `python -X utf8 tools/analyze_world_arena.py <out.json>` → 인식 수/밴/승률 비교(개선 전 1번 37%, 2번 47%).
- 우리 기록 갱신: `python -X utf8 tools/analyze_world_arena.py --own-stats` (재기동 시 반영).
- 2번 후픽 36% 문제: FIXED_CORE가 상대와 무관하게 먼저 잡힘. 데이터 반영 후에도 낮으면 코어 강제 여부를 사용자와 상의.
- 시즌 40 시작 시 Lucksack 데이터 다시 수집(위 2-1 방법).
