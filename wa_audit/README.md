# wa_audit — 월드아레나 판별 기록·인식 문제 기록 (설계 31)

관리자(봇)와 따로 도는 기록 도구입니다. 게임에 입력을 보내지 않고, 실패해도 경기에는 영향이 없습니다.
관리자를 켤 때(run-manager.bat, 아침 자동 시작) 함께 켜집니다. 수동으로 켤 때는 `start_watch.bat`을 실행합니다.

## 볼 파일 (`wa_audit/logs/`)
| 파일 | 내용 |
|---|---|
| `okjeol/summary.md` | 옥절 전체 집계: 승률, 판당 판단 실수, **위협 보정 제안**, 자주 만난 적, 우리 픽·밴·리더 성적 |
| `okjeol/suggestions.json` | 위협 보정 제안(기계용) |
| `okjeol/matches.csv` | 판마다 한 줄(엑셀로 열기) |
| `okjeol/matches/날짜/시각_match_결과.md` | 한 판 전체: 드래프트(픽 근거·후보 점수·밴·리더), 턴마다 행동·대상·판단 표시·공격 뒤 변화, 적 스킬 순서 |
| `okjeol/matches/.../*.json` | 같은 내용(기계용) |
| `recog/summary-날짜.md` | 세 계정 인식 문제 요약(종류별 횟수, 판별 적 수·미식별·체력 급등, 저장한 화면) |
| `recog/계정/날짜.jsonl` | 인식 문제 이벤트 전부 |
| `recog/계정/shots/날짜/*.png` | 정지·미인식 순간 화면(계정당 2분에 1장까지) |
| `watch.log` | 도구 자체 오류 |

## 판단 표시(턴)
- `not_top_threat`: 최고 위협보다 3 이상 낮은 적을 침(마무리 아님). `not_top_threat_small`: 3 미만 차이.
- `finish`: 체력 30% 이하 마무리.
- `hit_invincible`: 무적·방어 대상 공격.
- `hit_guarded:…`: 보호막·반사·영혼 보호·인내·면역 대상 공격.
- `target_no_drop`(공격 뒤): 대상 체력이 줄지 않음.

## 명령
```
.venv\Scripts\python.exe -X utf8 -m wa_audit.okjeol --since 2026-11-28   # 옥절 판 기록 다시 만들기
.venv\Scripts\python.exe -X utf8 -m wa_audit.analyze                     # 집계·제안 다시 만들기
.venv\Scripts\python.exe -X utf8 -m wa_audit.analyze --apply             # 제안을 power-corrections.json에 반영(백업)
.venv\Scripts\python.exe -X utf8 -m wa_audit.recog --day 2026-11-28      # 그날 인식 문제 다시 만들기
```
- 위협 보정 제안: 같은 적 3판 이상, (평균 피해 몫 − 평균 시작 위협 몫) × 20, 한 번에 ±6, 누적 ±15.
- 승패 학습은 옥절만 씀(AGENTS.md). 다에·희옥 판은 인식 문제 기록에만 들어감.
