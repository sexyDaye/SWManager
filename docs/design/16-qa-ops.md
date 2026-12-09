# 16. QA · 테스트 · 운영 절차

## 수정 작업 표준 순서

```
1. 증상 확인   : runtime.log + data-runtime/screens 의 그 시각 화면
2. 재현        : 저장 화면을 Recognizer/해당 cycle에 넣어 같은 결과 확인
3. 원인 범위   : 3계정 모두 같은 조건이 있는지 확인 (저장 화면 전체 스캔)
4. 수정        : 수정 파일은 먼저 백업  <파일>.bak-<날짜>-<주제>
5. 테스트 추가 : 실제 화면은 qa-native/<주제-날짜>/ 로 복사해서 사용, 음성(오인) 테스트도 함께
6. 관련 테스트 실행 (아래 명령)
7. 재기동 → 프로세스 확인 → 로그로 첫 동작 확인
8. 이 설계 문서의 "사용자 규칙/자주 생긴 문제" 갱신
```

## 테스트 실행

```bash
PYTHONPATH=tests .venv/Scripts/python.exe -X utf8 -m unittest tests.test_arena tests.test_arena_resume_20261112
```
- 공용 픽스처: `tests/test_safety.py` `SafetyTests` (가짜 디바이스·인식기·Store가 붙은 Worker)
- 실제 화면 테스트는 `qa-native/`, `evidence/` 이미지 사용

### 기능별 우선 실행 묶음
| 수정 영역 | 테스트 |
|---|---|
| 화면 인식/마을 | `test_dim_repeat_menu_20261112 test_home_recovery test_village_selected_20261109 test_arena_fast_home test_dungeons` |
| 아레나 | `test_arena test_arena_match_20261110 test_arena_resume_20261112 test_arena_settlement test_wing_controls` |
| 탐색 | `test_exploration test_exploration_probe_20261112 test_exploration_complete_home` |
| 전환/요청 | `test_transitions_20261112 test_rta_activity_handoff test_remote_and_images` |
| 보고/표시 | `test_numeric_reports test_readable_status test_mobile_presentation test_recovery_reports` |
| 월드아레나 | `test_world_arena* test_rta_*` |

### 이미 실패하던 테스트 (2026-11-12 기준, 이번 수정과 무관)
- `test_remote_and_images` … `test_third_profile_ready_but_not_falsely_live_verified`
- `test_channel_convenience` … 답장 개수(7 > 6)
- `test_screen_reconcile` … `test_actual_energy_shortage_sequence_at_multiple_sizes`
- `test_initial_entry` complete_idle_entry, `test_uiux` 메뉴 버튼, `test_progress_reader`, `test_rta_user_failures`(first_picker 등), `test_world_arena_batch` request_progress

> 새로 실패가 생기면 위 목록과 비교해서 **새 실패만** 원인을 찾습니다.

## 재기동

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tools\restart-manager.ps1
```
- 스크립트 동작: `rta_local gui`로 뜬 python과 그 콘솔(cmd, run-manager.bat)을 모두 종료(taskkill) → 15초 안에 종료 확인 → `run-manager.bat` 하나만 다시 실행 → 실행 중 관리자 수 출력.
- 확인: `Get-Process python*` 에 새 StartTime이 있어야 함. 없으면 `explorer.exe "<경로>\run-manager.bat"` 다시 실행(Claude 앱에서 띄울 때는 explorer 경유가 안전).
- 백그라운드 작업에서 재기동하면 안 뜨는 경우가 있음 → 전면 실행.
- 월드아레나 진행 중이면 `RESTART_HOLD`로 새 매칭만 막고 현재 판은 마무리.

## 로그 빠른 검색 (PowerShell)
```powershell
$l='data-runtime\runtime.log'
Select-String $l -Pattern 'paused' | Select -Last 20                 # 최근 정지
Select-String $l -Pattern 'account2.*action=' | Select -Last 30      # 2번 입력 내역
Select-String $l -Pattern 'Traceback|ERROR' | Select -Last 10        # 오류
```

## 성능 기준 (11-11 측정)
- 인식 중앙값 약 150ms(단일), 동시 평균 약 400ms
- 화면→터치 약 0.67초
- 메모리(private) 약 860MB (스레드 1개 BLAS 설정 유지)
