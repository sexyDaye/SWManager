# 13. 자원 표시 (번개 · 붉은 번개 · 날개 · 아메리아 · 크리 · 탐색)

- 2026-11-17 월드보스: 에너지 부족 시에만 I/100번개/30크리 상품을 확인하고 충전한다. 크리 잔액 유지 기준은 적용하지 않지만 실제30개 지불 가능·상품/가격·구매 전후 변화 검증을 유지한다. 당일 진행 횟수와 결제 원장을 보존하며 일반/탐색/시탑 충전 정책과 혼용하지 않는다. [설계](20-world-boss.md).

## 원칙
- 2026-11-17 옥절 아메리아158 미표시: 숫자8 표본 부족으로 다중 조건 판독이 성립하지 않았고 카톡 압축이 미확인 항목을 숨겼다. 마을 표시 전용8 표본, 표시용 최근 관측 별도 저장/복원, 카톡 `아메리아 미확인` 상시 표기를 추가했다. 구매 승인용 판독/잔액/충전 정책은 그대로다. 세 계정 공통 진행·검증 결과는 [작업 기록](../../qa-native/ameria-display-20261117/REPORT.md).
- 완료: 관련110개 시험 통과 후 실행 중 관리자 반영. 15:22 실제 세 계정 화면·표시용 저장값·현황 보고가 다에41/옥절158/희옥0으로 일치하는 것을 확인했다. 미확인 거래0, 재기동 대기 해제.
- **화면에서 읽은 값만** 표시합니다. 추정·자동 증가 계산을 하지 않습니다(탐색 시간은 예외: 연속전투가 아닐 때만 차감, [06](06-exploration.md)).
- 각 값에는 읽은 시각이 있고, 오래되면 "(n분 전)" 또는 "확인 전"으로 표시합니다.

## 값별 출처

| 자원 | 읽는 곳 | 코드 | status 키 |
|---|---|---|---|
| 번개 | 연속전투 창/결과/마을 상단 | `numeric.read_energy`, 프로필 `energy` 신호 | `energy` |
| 붉은 번개 | 마을 상단, 차원 진행 화면 | `DimensionVision.home_resources`, `Worker.red_energy_status` | `red_energy` (`red_energy_snapshot`) |
| 날개 | 마을 상단·아레나 로비 | `ArenaVision.read_home_wings/read_wings`, `ArenaCycle.record_wings` | `wings` (`wings_snapshot`) |
| 아메리아 축복 | **마을 바, 연속전투 창**의 파란 원 아이콘 옆 숫자 / 번개 부족 안내창 | `ameria.read_display_remaining`, `read_shortage_remaining`, `Worker.record_ameria_snapshot` | `ameria_remaining`, `ameria_updated` |
| 크리스탈 | 마을 상단 | `Recognizer.read_home_crystals`, `Worker.record_crystal_snapshot` | `crystal_balance`, `crystal_updated` |
| 탐색 남은 시간 | 탐색 진행 창 OCR | `ExplorationCycle` 타이머 | `exploration_timer` |

## 사용자 규칙
| 날짜 | 규칙 |
|---|---|
| 11-10 | 아메리아 0과 '-'를 구분: 읽은 0은 0, 읽지 못했으면 '확인 전' |
| 11-10 | 아메리아는 마을/연속전투 창에서 보이면 읽어서 갱신 |
| 11-10 | 크리는 실제 보유량 |

## 표시 위치
카드·카톡·이미지 모두 `reports.resource_chips()` 하나를 씁니다 → [11](11-kakao-report.md).

## 테스트
`test_numeric_reports.py`, `test_numeric_antialias.py`, `test_readable_status.py`

## 2026-11-18 크리스탈 사용 안 함

| 날짜 | 사용자 규칙 |
|---|---|
| 2026-11-18 | 크리스탈은 어떤 경로로도 자동 사용하지 않는다(던전·카톡·축복·시험의탑·탐색·월드보스). `manager-config.json` `"crystal_spending_enabled": false` 명시. |

- 상세·시험 결과: `docs/crystal-off-and-fixes-20261118.md`.
