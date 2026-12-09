# 변경 기록 (CHANGELOG)

버전 규칙: `주.부.수` (예: 1.0.0)
- **주**: 설정·데이터 형식이 바뀌어 예전 것과 호환되지 않을 때
- **부**: 새 기능
- **수**: 버그 수정·작은 조정

버전 값은 `VERSION` 파일, `rta_local/__init__.py`, `swmanager/__init__.py`, 대시보드 제목(`swmanager/dashboard.py`)에 함께 적는다. 커밋 태그는 `v1.0.0` 형식.

## 1.0.0 (2026-12-09)
- git 저장소로 관리 시작(이전 0.2.0 + 수정 13까지의 누적 상태를 기준점으로 삼음). 이전 이력은 `docs/HANDOFF.md`·`docs/design/`·`수정4_변경기록.md`에 있다.
- 비밀값·실행 데이터·게임 화면 기록은 저장소에 넣지 않는다(`.gitignore`): `manager-config.json`, `config.json`, `rta-config.json`, `ngrok.env`, `data-runtime/`, `evidence/`, `captures/`, `qa-native/`, `wa_audit/logs/`, `*.bak*`.
- 12-09: 3번 창 게임 계정 구분(희옥/훈익, 설계 36), 훈익 월드아레나 프로필, 닉네임 자동 전환·자기 재기동.
