# 변경 기록 (CHANGELOG)

버전 규칙: `주.부.수` (예: 1.0.0)
- **주**: 설정·데이터 형식이 바뀌어 예전 것과 호환되지 않을 때
- **부**: 새 기능
- **수**: 버그 수정·작은 조정

버전 값은 `VERSION` 파일, `rta_local/__init__.py`, `swmanager/__init__.py`, 대시보드 제목(`swmanager/dashboard.py`)에 함께 적는다. 커밋 태그는 `v1.0.0` 형식.

## 1.1.0 (2026-12-09)
- **멈춤 자동 복구**(설계 37, `swmanager/stall_recovery.py`):
  - 월드아레나 결과 화면이 안 닫히면 90초 뒤 다시 닫기(최대 3번).
  - 봇 쪽 사유로 10분 넘게 정지하면 게임 재시작 → 재로그인 → 관리 재개.
  - 수동 정지·구매·판매·화면 변화(사람이 하는 중) 때는 하지 않는다. 30분 간격, 하루 3번까지. 끄기: `"stall_recovery_enabled": false`.
- **날짜별 로그·일일 요약**(설계 38, `swmanager/log_archive.py`): 시작 시 지난 날 로그를 `data-runtime/logs/`로 옮기고, `data-runtime/reports/daily-날짜.md`에 정지·복구·월드아레나·오류를 요약한다.
- **스레드별 CPU 기록**(설계 39, `swmanager/cpu_report.py`): 10분마다 `reports/cpu-latest.txt`.
- `.bak` 1,202개(71.5MB)를 `_archive/bak-20261209/`로 옮겼다. 이후 백업은 git으로 한다(AGENTS.md).

## 1.0.0 (2026-12-09)
- git 저장소로 관리 시작(이전 0.2.0 + 수정 13까지의 누적 상태를 기준점으로 삼음). 이전 이력은 `docs/HANDOFF.md`·`docs/design/`·`수정4_변경기록.md`에 있다.
- 비밀값·실행 데이터·게임 화면 기록은 저장소에 넣지 않는다(`.gitignore`): `manager-config.json`, `config.json`, `rta-config.json`, `ngrok.env`, `data-runtime/`, `evidence/`, `captures/`, `qa-native/`, `wa_audit/logs/`, `*.bak*`.
- 12-09: 3번 창 게임 계정 구분(희옥/훈익, 설계 36), 훈익 월드아레나 프로필, 닉네임 자동 전환·자기 재기동.
