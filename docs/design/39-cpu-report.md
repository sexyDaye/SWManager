# 39. 스레드별 CPU 기록 — v1.1.0

## 왜
- 사용자 2026-12-09 "프로그램이 무거워지기도했고"(계획 4번).
- 15:2x 측정(10초): 관리자 python 하나가 CPU 21%(16코어 기준, 약 3.4코어)와 메모리 2.3GB를 썼다. MuMu 세 개를 합친 것(약 13%, 5.5GB)보다 CPU를 더 쓴다.
- 배너 감시(20/10fps)는 월드아레나 전투 중에만 돈다(`rta_local/banner_watch.py` active()). 그래서 전투 밖의 부하는 다른 곳에서 나온다. 추측해서 줄이지 않고 먼저 잰다.

## 동작 (`swmanager/cpu_report.py`)
- 10분마다 모든 파이썬 스레드의 CPU 시간을 Windows `GetThreadTimes`(threading.native_id)로 읽어 직전 값과 비교한다.
- 결과:
  - `data-runtime/daily/cpu-latest.txt`: 상위 20개 스레드, 코어 1개 기준 %
  - 로그 `cpu top: total N% · 스레드 n% …` 한 줄
- 진단 전용이다. 아무것도 늦추지 않는다.

## 확인·다음
- 시험: 바쁜 스레드 1개를 1.5초 측정해 98%로 읽혔다.
- [x] 첫 기록 16:07(10분):
  - 파이썬 스레드 합계 216%(코어 1개 기준).
  - 작업자 account2 94%, account1 91%, account3 25%, 메인(GUI) 4%. 배너 감시·나머지는 0%.
  - 원인: `Worker.poll_delay`가 `dungeon_home`을 '활성' 0.1초 주기로 읽는다. 8시간 탐색(`exploration_cycle.active`) 때문이다.
- [x] v1.1.1 조치:
  - 마을에서 예상 전환 없음·작업 없음·원격 요청 없음·접속 도우미 아님·마지막 입력 8초 경과면 1초 주기(`poll_seconds`).
  - 시험 `tests/test_village_poll_20261209.py` 3개, 기존 `test_fast_transitions` 11개 통과.
- [x] 16:19 기록(v1.1.1, 10분):
  - 합계 216% → **134%**.
  - account2 94 → 53%, account1 91 → 51%, account3 25 → 24%, 메인 4%.
- [ ] 남은 부하: 1초마다 읽어도 계정당 코어 절반을 쓴다. 마을 화면 한 장 판독(`rec.recognize`)에 약 0.5초 CPU가 드는 것으로 보인다.
  - 다음: 판독기 한 장 시간 측정 → 마을 대기 중에는 필요한 템플릿만 보기, 또는 2~3초 주기.
