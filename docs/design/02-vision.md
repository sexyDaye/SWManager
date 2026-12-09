# 02. 화면 인식

## 목적
캡처한 화면(1920x1080 등)을 `Observation(state, facts, evidence)`로 바꿉니다. 모든 판단은 이 결과만 봅니다.

## 파일 지도

| 파일 | 역할 |
|---|---|
| `vision.py` `Recognizer.recognize()` | 인식 진입점. 각 전용 인식기를 순서대로 시도 |
| `dungeons.py` `Navigation` | 마을(dungeon_home)·월드맵·던전 목록·팝업(promotion) 인식. `templates/dungeon/navigation.json` |
| `arena.py` `ArenaVision` | 아레나 화면 + 마을의 아레나 레이아웃, 날개 수, COMPLETE 배지, 시설 위치 |
| `exploration.py` `ExplorationVision` | 탐색 창 |
| `dimension.py` `DimensionVision` | 차원홀 |
| `tower.py` `TowerVision`, `raid.py` `RaidVision` | 탑, 레이드 |
| `startup.py` `StartupVision` | 게임 시작/점검 화면 |
| `framecache.py` | 프레임별 1000x562 정규화 캐시 + 병렬 풀(`POOL`, 12 스레드) |
| `numeric.py` | 숫자 템플릿 인식(번개·크리 등). `profiles/digits.json`, `energy-digits.json` |
| `screen_hold.py` | 전투 화면/빈 화면은 unknown 허용 시간을 늘림 |

## 좌표 규칙
- **모든 좌표는 1000x562 정규화 기준**입니다(16:9). 실제 화면 1920x1080이면 ×1.92.
- 프로필 `profiles/accountN.json`의 `actions` 좌표는 프로필 `size` 기준이며 `action_coordinates()`로 변환합니다.

## 인식 순서 (`Recognizer.recognize`)

```
프로필 신호(signals) 계산 → matches(연속전투 계열 상태 후보)
→ 차원홀 인식(enabled일 때) → 레이드 → 아레나(ArenaVision.facts)
→ 탑 → battle_failed → 아레나 결과 처리(마을/월드맵이면 Navigation 정보 합침)
→ battle_continue_confirm → 팝업(promotion) → matches가 1개가 아니면 Navigation.facts
→ 그래도 없으면 'unknown'
```

주요 상태 이름: `running`, `finished`, `sold`, `sell_select`, `sell_confirm`, `restart`, `charge_method`, `shop`, `purchase_*`, `dungeon_home`, `dungeon_map`, `dungeon_world`, `dungeon_list`, `dungeon_promotion`, `arena_*`, `exploration_*`, `dimension_*`, `tower_*`, `world_arena_*`, `unknown`

### 마을(dungeon_home) facts
| 키 | 의미 |
|---|---|
| `menu` | `repeat`(연속전투 메뉴) / `basic`(기본 메뉴) / `facility`(다른 건물 선택됨) |
| `battle_button` | 접힌 연속전투 진행 버튼 위치 → 연속전투가 돌고 있다는 뜻 |
| `facility_button` | 전투 시설(포탈) 위치 |
| `arena_layout`, `arena_action`, `arena_xy` | 아레나 진입 경로 |
| `wings`, `energy`, `red_energy`, `exploration_balance`(크리) | 자원 |
| `exploration_complete(_xy)`, `dungeon_complete` | COMPLETE 배지 |

## 템플릿 추가 · 판정 방식
- 템플릿: `profiles/templates/<영역>/*.png` + 사양 JSON(roi, threshold). 예: `templates/dungeon/navigation.json`
- 같은 이름에 `_변형` 접미사를 붙이면 자동으로 후보에 포함됩니다(`hit(name)` = name 또는 `name_*`).
- 판정 방식은 3가지를 섞어 씁니다:
  1. 색 그대로 평균 차이(기본, threshold .94~.975)
  2. 색 마스크(글자·아이콘 색만) IoU — 배경이 바뀌는 곳
  3. 밝기 무관 정규화 상관(NCC) — 화면이 어둡게 그려지는 곳 (예: `Navigation.dim_repeat_menu`)
- **임계값을 낮추기보다** 다른 판정 방식을 추가하고, 오인 방지 조건(팝업 양피지 비율, 전체 밝기 등)을 함께 넣습니다.

## "알 수 없는 화면" 진단 절차

1. 로그에서 `paused: unknown_screen_persisted` 시각 확인.
2. 같은 시각의 `data-runtime/screens/<폴더>/*.png` 찾기.
3. 재현:
   ```python
   from swmanager.vision import Recognizer
   r=Recognizer('profiles/account3.json'); o=r.recognize(Image.open(p).convert('RGB'))
   r.navigation.facts(im); r.arena.facts(im)   # 어느 인식기가 놓쳤는지
   ```
4. 해당 템플릿 점수를 직접 출력해서 기준선과 비교 → 원인(배경색/밝기/새 UI) 파악.
5. 고친 뒤 **오인 화면(팝업, 다른 메뉴)** 으로 음성 테스트도 추가.
6. 캡처는 `qa-native/<주제-날짜>/`에 보관하고 테스트에서 사용.

## 성능
- 인식 중앙값 약 150ms. 무거운 판정은 `framecache.POOL`로 병렬 처리.
- 같은 프레임의 정규화 이미지는 `framecache.normalized()` 캐시 재사용.
- `OPENBLAS/OMP_NUM_THREADS=1`(패키지 `__init__`) — 메모리 절약용, 지우지 마세요.

## 자주 생긴 문제 (이력)
| 날짜 | 증상 | 원인 → 해결 |
|---|---|---|
| 11-12 | 3번 마을이 unknown → 정지 | 메뉴가 어둡게 그려짐 → `dim_repeat_menu`(NCC) 추가 |
| 11-13 | 2번 마을 unknown(앞 건물이 연속전투·탐색 버튼을 반투명하게 가림) | 불투명한 "차원이동" 글자(`village_dimension_move`)로 보조 판정 |
| 11-12 | 탐색 COMPLETE 못 봄 | 게임 업데이트로 배지 변경 → `exploration_badge_20261112.png` |
| 11-12 | 새 swords 템플릿이 너무 느슨 | COMPLETE 판정(`complete_swords`)에서 `_20261112` 제외 |
| 11-09 | 선택된 건물 메뉴 | `menu='facility'` 분기 |

## 테스트
`test_dim_repeat_menu_20261112.py`, `test_home_recovery.py`, `test_village_selected_20261109.py`, `test_arena_fast_home.py`, `test_dungeons.py`, `test_fast_transitions.py`
