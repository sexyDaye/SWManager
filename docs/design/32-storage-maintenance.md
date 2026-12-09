# 32. 녹화·화면 기록 저장 공간 관리 (2026-11-30)

## 사용자 지시
> "지금 디렉토리 용량이 엄청나게 큰데 왜 이렇게 큰지, 만약 녹화 때문이면 2단계 압축해서 용량 최대한 줄이고 보관기간 7일 이상이면 자동 삭제하도록"

## 원인 (21:30 측정 — 폴더 속성 창의 72GB는 열었을 때 값, 실제 262GB)
| 폴더 | 크기 | 7일 지난 것 | 내용 |
|---|---|---|---|
| data-runtime/world-arena-evidence | 102.4GB | 72.0GB | 월드아레나 경기 화면(JPG 평균 377KB) |
| qa-native/replay-rec | 101.8GB | 0 | 리플레이 녹화 — **배너 PNG 86.6GB**(배너마다 1920×1080 전체 화면, 평균 2.6MB) |
| data-runtime/challenge | 36.7GB | 35.4GB | 챌린지 화면 |
| data-runtime/swc | 13.1GB | 10.0GB | SWC 화면 |
- 학습 데이터(경기 로그·jsonl·분석 결과)는 1GB 미만. 디스크 86% 사용, 여유 135GB.

## 구성 (`tools/claude/storage_maintenance.py`, 6시간마다, 낮은 우선순위, `run-manager.bat`에서 함께 시작)
- 대상: 화면 기록 폴더만 — world-arena-evidence, challenge/evidence, swc/evidence, screens, arena-focus, startup-login-evidence, banner-debug, qa-native/replay-rec·replay-focus·replay-popups·enemy-capture. 로그·학습 데이터는 건드리지 않음.
- 1단계
  - 리플레이 배너: 배너 주변만 잘라 저장(`tools/claude/rec_store.py`). 원래 크기·위치는 `crops.json`, 분석 때 검은 바탕에 원위치로 붙여 좌표 그대로. 녹화 끝나고 30분 뒤.
  - 하루 지난 JPG: 품질 60으로 한 번만 다시 저장(폴더 표시 `.stage1`). 결과 화면 프레임은 명예 보상 숫자 판독 때문에 제외.
- 2단계: 3일 지난 리플레이 녹화 폴더는 압축 파일 하나(`<key>.zip`, JSON 압축·이미지 저장)로 묶고 폴더 삭제. 분석기는 압축 파일에서 바로 읽음. 월드아레나 기록은 명예 보상(`swmanager/honor.py`)이 폴더에서 읽으므로 묶지 않음.
- 삭제: 7일 지난 파일. 단, 회귀 시험이 읽는 기록(시험 코드와 시험이 여는 사례 파일에 나오는 경기 id·파일명, 139개)은 영구 보존.
- 수집기는 앞으로 배너를 처음부터 잘라 저장(`replay_watch.py`, `save_banner`).

## 검증
- 배너 자르기 전후 같은 녹화를 분석: 결과 파일 바이트 단위 동일(행동 12개), 녹화 하나 37MB 절약.
- 표본: 배너 PNG 2.9MB → 130KB(4.4%), 경기 JPG 재저장 61%, JSON 묶기 12%.
- 보존 목록: 처음엔 오래된 QA 폴더의 모든 경기 id(1,458개)를 넣어 7일 지난 파일 24만 개가 남음 → 시험이 실제로 읽는 것만(139개)으로 좁힘. 시험 코드에 적힌 기록 경로 누락 0.
- 모의 실행(좁히기 전): 7일 지난 32만 개·69.9GB 삭제 대상.
- 우선순위: 첫 실행에서 낮춤이 적용되지 않음(Windows 핸들 형 변환 오류를 조용히 삼킴) → 외부에서 낮추고 코드 수정(`c_void_p`).

## 진행
- [x] 21:58 상시 실행 시작(첫 회 바로 실행)
- [~] 첫 회 진행 중(23:32): C: 여유 135GB → 324GB(사용률 86% → 67%, 약 189GB 확보). 리플레이 녹화 586개 중 582개 배너 자르기 완료, JPG 재저장 64개, 압축 묶기는 3일 지난 녹화부터(아직 0). 첫 회 끝나면 `data-runtime/storage-maintenance.json`에 결과 기록.

## 2026-12-04 — 실행 중 관리자의 빈 폴더 삭제 사고와 수정
- 사고: 11:22:53 재기동으로 생긴 세 계정 `data-runtime/screens/<run>` 폴더가 아직 비어 있을 때 11:26 정리 회차가 '빈 폴더'로 지움 → 12:20 옥절 진단 저장 FileNotFoundError로 70분 정지(설계 05 12-04).
- 변경(`tools/claude/storage_maintenance.py`, 백업 `.bak-20261204-1331`): 빈 폴더는 **폴더 자체가 7일 넘게 바뀌지 않았을 때만** 삭제. 관리자 쪽은 진단 저장이 폴더를 다시 만들고 예외를 내지 않음(`Worker.save_diagnostic`).
- 시험: `tests/test_diagnostic_save_20261204.py` `MaintenanceKeepsFreshEmptyFolders`(새 빈 폴더 보존·8일 된 빈 폴더 삭제) 통과.
- 반영: 13:37 재기동 때 정리 데몬도 교체(기존 8464·1928 종료, 잠금 파일 삭제 → 새 데몬 27028→41256). 13:39 즉시 회차: 삭제 0.61GB(4,746개)·1단계 0.46GB, 세 계정 새 실행 폴더(빈 폴더) 모두 남음.
