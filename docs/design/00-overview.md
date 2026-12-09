# 00. 개요 · 개발 스택 · 실행

## 무엇을 하는 프로그램인가

MuMu 에뮬레이터 3대(계정 1·2·3)에서 돌아가는 서머너즈워를 **화면을 읽고 → 판단하고 → 터치**하는 방식으로 자동 관리합니다.

- 게임 내부 함수 호출·메모리 조작 없음. 화면 인식 + 터치 입력만 사용합니다.
- 계정마다 독립된 작업 스레드(`Worker`)가 1초 안팎 간격으로 화면을 보고 한 가지 행동을 합니다.
- 관리하는 콘텐츠:

| 콘텐츠 | 요약 | 문서 |
|---|---|---|
| 던전 연속전투 30회 | 용던/거던/죽던 심연 Hard, 레이드 5단계. 룬 판매·재시작·번개 충전 | [04](04-dungeon-repeat.md) |
| 아레나 | 10분마다 날개 확인, 5개 이상이면 소모(대전 3마리 이하 → 라이벌 → 아미르) | [05](05-arena.md) |
| 탐색전투 | 레이드 5단계 8시간. COMPLETE 보상 정리 후 다시 시작, 남은 시간 표시 | [06](06-exploration.md) |
| 차원홀 | 붉은 번개 100 이상이면 인페라스 자동 | [07](07-dimension.md) |
| 시험의탑 | 노말/하드 | [08](08-tower.md) |
| 월드아레나(실레나) | 드래프트·전투 자동, 30판 단위 | [09](09-world-arena.md) |
| 일일미션 | 매시 완료 미션 보상 수령 | [14](14-daily-overlays.md) |
| 카톡 보고·원격 명령 | 현황 텍스트/이미지, 메뉴로 명령 | [11](11-kakao-report.md) |

## 개발 스택

| 구분 | 내용 |
|---|---|
| 언어 | Python 3.12 (`.venv`) |
| 화면 처리 | numpy, OpenCV(`opencv-python-headless`), Pillow |
| OCR | Windows OCR(탐색 시간·탑 텍스트), pytesseract(보조), 자체 숫자 인식(`numeric.py`, 숫자 템플릿) |
| GUI | tkinter (`swmanager/dashboard.py`) |
| 저장 | SQLite (`data-runtime/ledger.sqlite3` 등), JSON 프로필 |
| 에뮬레이터 | MuMu Player 12 (`MuMuNxDevice.exe`), ADB `C:/Program Files/Netease/MuMuPlayer/nx_device/12.0/shell/adb.exe` |
| 입력 | `mumu_direct`(MuMu 직접 터치/캡처, `rta_local/device.py`) — 설정 `input_backend` |
| 알림 | 카카오톡 API(`notify.py`), ngrok 원격(`connector.py`), keyring으로 토큰 보관 |
| 테스트 | `unittest` (`tests/`, 약 130개 모듈) |

## 폴더 구조

```
SummonersRtaLocal-0.2.0/
├─ run-manager.bat          ← 실행 (python -m rta_local gui)
├─ manager-config.json      ← 개인 설정 (계정, 카톡, 충전 규칙…)  ※배포 제외
├─ swmanager/               ← 관리자 본체 (엔진·인식·각 기능)
├─ rta_local/               ← 월드아레나 로컬 엔진 + GUI 진입점 + MuMu 디바이스
├─ profiles/                ← 계정별 화면 프로필(JSON) + templates/ (인식용 이미지)
├─ data-runtime/            ← 실행 데이터 (DB, runtime.log, 화면 근거, 보고 이미지)
├─ data-reference/          ← 외부 통계·초상화 등 참고 데이터
├─ qa-native/, evidence/    ← 테스트용 실제 화면 캡처
├─ tests/                   ← 단위·회귀 테스트
├─ tools/                   ← 보정·분석·재기동 스크립트 (restart-manager.ps1 등)
└─ docs/design/             ← 이 설계 문서
```

## swmanager 모듈 지도 (한눈에)

| 영역 | 파일 |
|---|---|
| 진입·조립 | `app.py`(Manager: 계정별 Worker 생성, 보고 루프), `__main__.py` |
| 엔진 | `engine.py`(Worker, 틱 루프, 일시정지·복구, 상태 `status()`) |
| 화면 인식 | `vision.py`(Recognizer), `dungeons.py`(Navigation), `framecache.py`, `numeric.py`, `screen_hold.py` |
| 기능 | `arena.py`, `arena_match.py`, `arena_notice.py`, `exploration.py`, `dimension.py`, `dimension_drops.py`, `tower*.py`, `raid.py`, `daily_missions.py`, `ameria.py`, `battle_continue.py`, `siege_overlay.py`, `startup.py` |
| 전환 | `activity.py`(메인 화면 복귀 후 목표 활동 시작) |
| 월드아레나 | `world_arena*.py`, `skill_catalog.py` + `rta_local/` |
| 입력 | `adb.py`, `windows_input.py`, `rta_local/device.py`, `rta_local/backend.py` |
| 보고·원격 | `reports.py`, `report_image.py`, `notify.py`, `remote.py`, `channel_*.py`, `connector.py`, `image_bridge.py` |
| GUI | `dashboard.py` |
| 저장 | `store.py` |

## 실행 · 재기동

- 실행: `run-manager.bat` (더블클릭). **Claude 앱 업데이트 시 자식 프로세스가 죽으므로** 자동화로 띄울 때는 `explorer.exe "<경로>\run-manager.bat"`로 실행합니다.
- 재기동: `powershell -NoProfile -ExecutionPolicy Bypass -File tools\restart-manager.ps1`
  - 재기동 중 월드아레나 새 매칭을 막는 `data-runtime/RESTART_HOLD` 파일이 쓰이고, GUI가 뜨면 지워집니다.
- 재기동 후 반드시 `python` 프로세스가 떠 있는지 확인합니다. 없으면 다시 실행합니다.

자세한 운영 절차: [16-qa-ops.md](16-qa-ops.md)
