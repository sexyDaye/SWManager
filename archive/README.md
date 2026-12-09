# 보관 기능 (archive)

## SWC 챌린지 · SWC 스페셜배틀 — `swc-challenge-20261209.zip` (v1.2.0에서 제거)

- **사용자 2026-12-09**: "SWC챌린지는 이제 사라져서 필요없는기능이라 빼고 다음에 SWC챌린지 열리면 활용하게 백업파일형태로 빼고 관리자 기능상에선 제거해줘"
- 마지막 사용: 챌린지 11-22, SWC 스페셜배틀 11-25(이벤트 기간 11-20 ~ 12-06).
- 묶음 내용(188개 파일, 원래 경로 그대로):
  - `rta_challenge/`: 챌린지·SWC 모드 엔진(Runner·Session·Vision·SWC 드래프트)
  - `swmanager/challenge.py`: ChallengeService(관리자·카톡 요청, 입력 소유권 `challenge_owned`, 기록·통계)
  - `profiles/world-arena-challenge.json`, `profiles/world-arena-swc.json`, `profiles/templates/challenge/`, `profiles/templates/swc/`
  - `tools/build_swc_profile.py`, `tools/schedule_challenge_start.py`, `tools/rebuild_mode_drafts.py`
  - `docs/design/21-world-arena-challenge.md`, `docs/design/22-swc-special-battle.md`
  - 시험 15개(`tests/test_challenge_*`, `test_swc_*`, `test_mode_*`, `test_boot_with_challenge_*`, `test_stops_20261119`, `test_undecided_turn_20261121`)
- 같은 상태가 git 태그 **`archive/swc-challenge`**(v1.1.1 시점)에도 있다.

### 다시 쓰려면
1. 압축을 프로젝트 폴더에 풀어 같은 경로로 되돌린다(`swmanager/challenge.py`는 지금의 '꺼진' 대체물을 덮어쓴다).
2. 아래 관리자 연결부를 태그 `archive/swc-challenge`의 내용으로 되돌린다:
   - `swmanager/dashboard.py`(전체 줄 '챌린지 · SWC 스페셜배틀', 계정 전투 선택 메뉴 2개, 창 3개, `all_challenge`)
   - `swmanager/channel_tools.py`·`channel_menu.py`(카톡 메뉴·명령)
   - `swmanager/remote.py`(`N번 챌린지/SWC 시작·중지` 해석)
   - `swmanager/state_reset.py`(챌린지/SWC 화면 나가기, 리셋 시 소유권 해제)
   - 비교: `git diff archive/swc-challenge -- swmanager/`
3. 새 이벤트의 몬스터 풀·화면이 바뀌었으면 `tools/build_swc_profile.py`와 `profiles/templates/swc/rules.json`부터 다시 만든다. 설계 22 참조.
4. 보관된 시험을 돌린 뒤 재기동한다.
- 기록 데이터(`data-runtime/challenge/`, `data-runtime/swc/`)는 지우지 않고 그대로 두었다.
