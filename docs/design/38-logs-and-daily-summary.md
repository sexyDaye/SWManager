# 38. 날짜별 로그와 일일 요약 — v1.1.0

## 왜
- 사용자 2026-12-09: 같은 에러를 잡느라 토큰을 계속 쓴다. 계획 2번.
- `data-runtime/runtime.log`가 127MB(11-03부터 한 파일)까지 커졌다. 조사할 때마다 큰 파일을 뒤졌고, 검색이 시간 초과로 끊겼다.

## 동작 (`swmanager/log_archive.py`)
- **관리자 시작 시**(프로세스 잠금 뒤, 로그 파일을 열기 전):
  - 오늘(한국시간) 이전 줄을 `data-runtime/logs/runtime-YYYY-MM-DD.log`로 옮긴다. 오늘 줄은 `runtime.log`에 남는다. 그래서 `runtime.log` 끝을 읽는 도구(replay_study, finish_after_n, okjeol_digest 등)는 그대로 동작한다.
  - Traceback 같은 날짜 없는 줄은 앞 줄의 날짜를 따른다.
  - 다른 프로세스가 파일을 잡고 있어 교체가 안 되면 이번에는 건너뛴다(원본 유지).
  - 45일보다 오래된 날짜 파일은 지운다.
- **일일 요약** `data-runtime/daily/daily-YYYY-MM-DD.md`:
  - 담는 내용:
    - 관리자 시작 수, 정지·자동 복구·오류 수
    - 월드아레나 계정별 판수·승패(정체성별 DB 포함, 예: `account3 #hunik`)
    - 계정·사유별 정지 시각
    - 자동 복구(설계 37) 줄
    - 오류·경고 상위(숫자·ID는 N/<id>로 묶음)
  - 갱신 시점:
    - 옮긴 날짜마다 시작 시 한 번
    - 오늘 것은 1시간마다(스레드 'daily-summary')
  - 직접 만들기: `.venv\Scripts\python.exe -X utf8 -m swmanager.log_archive [YYYY-MM-DD]`
- **조사 순서(다음 세션)**: 먼저 `daily/daily-*.md`를 보고, 필요한 날짜의 `logs/runtime-날짜.log`만 연다.

## 확인
- 시험 `tests/test_log_archive_20261209.py` 2개 통과.
- 실제 로그 사본(127MB): 36일치로 나누는 데 0.9초, 남은 `runtime.log` 3MB.
- 12-08 요약이 정지 9건과 월드아레나 30판씩을 바르게 냈다(실제 기록과 일치).
- [x] 15:56 재기동에서 실제로 나뉨: 36일치가 `data-runtime/logs/`로 옮겨졌고 `runtime.log` 127MB → 3.6MB, 일일 요약 37개. 요약은 처음에 `reports/`(정지 스크린샷 수천 장과 섞임)에 썼다가 `daily/`로 옮겼다.
