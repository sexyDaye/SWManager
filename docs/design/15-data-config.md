# 15. 데이터 · 설정 · 저장소

## 설정 파일 `manager-config.json` (개인 설정, 배포 제외)

### 전역 키
| 키 | 현재값 | 의미 |
|---|---|---|
| `mode` | `live` | `live` / `dry_run`(입력 없음) / `observe` |
| `poll_seconds` / `active_poll_seconds` | 1 / 0.1 | 화면 확인 주기(평상시/작업 중) |
| `stable_frames` | 2 | 상태 확정 프레임 수 |
| `unknown_grace` | 15 | 알 수 없는 화면 허용 초 |
| `loading_grace` | 60 | 로딩 허용 초 |
| `transition_timeout` | 30 | 입력 후 기대 화면 대기 초 |
| `recovery_check_seconds` | (기본 60) | 정지 중 자동 복구 확인 간격 |
| `input_backend` | `mumu_direct` | 입력 방식 |
| `auto_initial_dragon` | true | 빈 마을에서 자동 던전 진입 허용 |
| `arena_rivals_enabled` | true | 아레나 라이벌 사용 |
| `recharge_min_crystals` | 2000 | 이 미만이면 자동 충전 금지 |
| `report_interval_minutes` | 15 | 카톡 정기 보고 |
| `kakao`, `remote_control`, `channel_notifications` | | 카톡·원격 |
| `adb_executable`, `mumu` | | 디바이스 |

### 계정 키 (`accounts[]`)
| 키 | 예 | 의미 |
|---|---|---|
| `id`, `name` | account3 / 3번 계정 | |
| `summoner_name` | 실제 소환사명 | 관리자 카드·통계·상세/전투 창·최근 동작 및 카톡 전체/개별 현황 글·이미지 표시용(11-13). 내부 ID·카톡 번호 명령·장부 키는 유지 |
| `serial`, `window`, `vm_config` | 127.0.0.1:16448 | 디바이스 연결 |
| `profile` | `profiles/account3.json` | 화면 프로필 |
| `recharge` | `{enabled, period:'daily', automatic_policy:'below_100', max_count, max_crystals}` | 번개 충전 규칙 |
| `sale_conditions_confirmed` | true | 룬 선택판매 허용 |
| `exploration` | `{target:'chaos5', recharge_enabled:true}` | 탐색 기본값 |
| `activity_mode` | `normal` / `world_arena_only` | |
| `world_arena_profile` | `profiles/world-arena-account3.json` | |
| `ameria_run_day` | | 아메리아 용던 실행일 |

> 설정 수정 전 백업: `manager-config.json.bak-<날짜>-<주제>`

## 프로필 `profiles/accountN.json`
`size`, `signals`(템플릿 신호), `states`(신호 조합 → 상태, facts), `actions`(버튼 좌표), `progress_reader`, `numeric_digits`, `energy_digits`, `direct_recharge`, `dungeon_navigation`.
3계정 프로필은 **같이 수정**합니다(백업 `*.json.bak-<날짜>-<주제>`).

## 저장소 `data-runtime/`
| 경로 | 내용 |
|---|---|
| `ledger.sqlite3` | 구매·판매 기록(operations), 이벤트, **account_flags**(계정별 상태 JSON) |
| `remote.sqlite3` | 원격 명령 기록 |
| `world-arena.sqlite3` | 월드아레나 경기 기록 |
| `runtime.log` | 실행 로그(UTF-8) |
| `screens/<id>/*.png` | 정지·보고 시 화면 근거 |
| `reports/*.png` | 카톡 보고 이미지 |
| `arena-focus/` | 아레나 점사 근거 |
| `world-arena-evidence/` | 월드아레나 판별 근거 |
| `manager.lock` | 중복 실행 방지 |
| `RESTART_HOLD`, `STOP` | 재기동 보류 / 정지 표시 |

### account_flags 읽기·쓰기
코드: `w.store.flag(w.id, 'name')`(읽기), `w.store.flag(w.id, 'name', value)`(쓰기, `False`로 지움)
직접 확인:
```python
import sqlite3,json
db=sqlite3.connect('data-runtime/ledger.sqlite3')
for a,n,v in db.execute("select account,name,value from account_flags where name like 'exploration%'"):print(a,n,v)
```
> 봇이 실행 중이면 값이 메모리에도 있으니, 플래그를 바꿀 때는 **봇 정지 → 수정 → 재기동**.

### 주요 플래그 (기능별)
| 기능 | 플래그 |
|---|---|
| 던전 | `dungeon`, `dungeon_change_pending`, `next_balance_probe`, `energy_hold`, `channel_repeat_batch`, `user_dungeon_priority`, `sale_reopen` |
| 아레나 | `arena_cycle`, `arena_next_probe`, `arena_context`, `wings_snapshot`, `arena_return_dragon`, `arena_match_*`, `arena_rivals_retry_after`, `arena_settlement_notice` |
| 탐색 | `exploration_task`, `exploration_timer`, `exploration_probe_at` |
| 차원 | `dimension_task`, `red_energy_snapshot` |
| 탑 | `tower_task` |
| 월드아레나 | `world_arena_task`, `world_arena_manual_validation` |
| 전환 | `activity_transition` |
| 공통 | `manual_pause`, `battle_continue_input`, `siege_overlay_ack`, `daily_missions` |
| `명예훈장_기록.xlsx` | 계정별 명예훈장 장부(10분마다 갱신) |

## 템플릿 `profiles/templates/`
`arena/`, `dungeon/`(navigation.json), `exploration/`, `dimension/`, `raid/`, `tower/`, `world_arena/`, `daily_missions/`, `startup/`, `live/`(연속전투 신호) + 루트 `*_reference.png`
