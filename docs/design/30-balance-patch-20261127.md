# 30. 2026-11-27 밸런스 패치 반영 + 옥절 오컬트(니키) 중점 픽

## 사용자 지시 (2026-11-27)
- "우리가 가진 정보에서 밸런스패치 반영해요" (패치 공지 이미지: 스킬 밸런스 41행, 각성 효과 3, 리더 1, 오류 수정 5, 설명 수정 1).
- "옥절 계정은 어둠속성 오컬트가 있는데 상향이 많이 된거같아요. 중점적인 픽이 될수있도록해줘요."
- "룬아티는 내가 세팅해줄테니 픽순서가 바뀔수있다는점 참고해서 수정부터 하고 완료후 알려줘요."
- "암이프리트는 즐겨찾기목록에서 지웠어요 즐겨찾기몬스터 참고해요." (게임 화면 1장)

## 데이터 흐름(무엇을 고치나)
- `data-reference/skill-kb-ko.json`: 게임에서 수집한 한국어 스킬 문장.
- `data-reference/skill-kb.json`: 엔진 지식베이스(문장·쿨타임·타수·배율·역할). 아래가 읽음:
  - policy(mechanics), power, tempo, threat, enemy_skills.
  - 빌드 도구 skill_rules, dealer_profile, kill_priority.
- `data-reference/swarfarm/catalog.json`: 드래프트·플래너가 쓰는 스킬 효과 목록·기본 쿨타임·리더.
- 패치는 `data-reference/balance-patch-20261127.json`(구조화 목록)으로 적고, `tools/apply_balance_patch.py`로 세 파일에 반영함.
  - 다시 실행해도 같은 결과(멱등)이고, `build_skill_kb.py`를 다시 돌린 뒤에도 다시 적용할 수 있음.
- 이어서 `build_skill_rules.py` 재생성. 딜러 프로필·처치 우선순위는 재생성 결과의 차이가 패치 몬스터에만 있을 때만 받아들임(다른 세션 보정 보호).

## 작업 체크리스트
- [x] 1. 패치표 → 몬스터 ID 매핑(각성 전 이름 대신 스킬 이름·영문 이름으로). 웨폰마스터=도미니크, 인드라 어둠=데바라자, 오컬트 어둠=니키(16115) 등.
- [x] 2. `balance-patch-20261127.json` 작성(문장 치환, 쿨타임, 타수, 배율, 효과 추가, 리더, 각성 효과).
- [x] 3. `tools/apply_balance_patch.py` 작성·실행(백업 후), 시험 추가.
- [x] 4. skill-rules 재생성, dealer/kill-priority 영향 확인.
- [x] 5. 옥절 즐겨찾기 갱신(37마리): 베라모스(19215)·공작(33813) 제외, 니키(16115) 추가, 초상 저장.
- [x] 6. 옥절 드래프트에서 니키 중점 픽.
- [x] 7. 관련 시험, 기록, 다른 세션 전달(재기동은 다른 세션).
- [ ] 8. 재기동 후 실전 확인: 드래프트 로그 'draft policy pick=16115 reason=고정 코어 확보', 니키 초상·스킬 판독.

## 결과 (2026-11-27 19:50)
### 패치 반영 (`tools/apply_balance_patch.py`, 패치 목록 `data-reference/balance-patch-20261127.json`)
- 스킬 41행 → 몬스터 단위 83건(콜라보 쌍둥이·속성 포함), 각성 효과 6건, 리더 1건. 대응 실패 0.
- 바뀐 것:
  - 문장(`text_ko`): skill-kb.json, skill-kb-ko.json 둘 다.
  - 쿨타임: 슈타르크 불, 페론·루엔 물, 프리렌·프로이 바람 −1턴. 문장의 '(쿨타임 n턴)'도 같이 바뀜.
  - 타수: 손대성 6→5, 이노스케·백호 1→2, 클라라 3→4.
  - 배율: 손대성 ×0.83, 라미에라·벨라스카 ×0.9, 프사마테 ×1.2, 도미니크 ×1.1, 니키 ×1.08.
  - catalog 효과:
    - 니키·그림자술사에 낙인 추가.
    - 화랑·태백 바람: 침묵 대신 강화 해제.
    - 라이카: 흡혈 대신 피해 경감 무시.
    - 프리렌 불: 지속피해. 카산드라 계열: 지정 방깎. 달심 빛: 해제 불가. 간달프 계열: 게이지 감소. 슈타르크 불: 위협. 페론 바람: 공속 증가.
    - 화담 리더: 치명 17% → 체력 22%.
- 각 스킬에 `balance_patches`·`patch_note_ko`를 기록함. 다시 실행해도 바뀌지 않음(멱등, 시험으로 확인).
- **catalog 무결성**: `SkillPlanner.load`는 catalog 해시가 manifest와 다르면 거부함(`compiled_catalog_integrity_failure`). 이를 놓치면 재기동 때 월드아레나가 시작되지 않음.
  - 도구가 `catalog.manifest.json`의 `catalog_sha256`을 갱신함(원래 값은 `compiled_sha256`, 적용 패치는 `balance_patches`).
  - `build_skill_catalog.py`나 `build_skill_kb.py`를 다시 돌리면 패치가 사라지므로 이 도구를 다시 실행할 것.
- 재생성 결과:
  - skill-rules: 7마리(패치 몬스터만).
  - dealer-profile: 12마리(패치 몬스터만).
  - kill-priority: 9마리(패치 몬스터만).
  - 다른 세션 보정(power-corrections)은 그대로임.
- 백업: `*.bak-20261127-patch`(skill-kb, skill-kb-ko, catalog, catalog.manifest, skill-rules, dealer-profile, kill-priority, policy.py, rta-local-account2.json).
- 영향이 큰 변화(상대로 만날 때):
  - 라이카: 흡혈 → 피해 경감 무시. 기존 '피격 반격' 위협 근거 중 흡혈이 사라짐.
  - 화랑·태백 바람: 침묵 → 강화 해제.
  - 페론·루엔 어둠: 게이지 100% 감소.
  - 베로니카: 쿨타임 최대 증가.
  - 오베론: 매 사용 후 무적.
### 옥절 즐겨찾기 (게임 화면 대조, 초상 일치도 0.87~0.96)
- 게임 즐겨찾기 37마리. 빠짐: 베라모스(19215, 암이프리트), 공작(33813). 추가: 니키(16115).
- 니키 초상: `evidence/user-rosters-20261127/portraits/account2-16115.png`. 화면의 MuMu 키 안내 'X'를 지운 것이고, 원본은 `-raw.png`.
### 니키 중점 픽 (`rta_local/policy.py` `DraftPolicy.FIXED_CORE['account2']=('16115',)`)
- 비어 있으면 첫 번째로 확보함. 화면에 없으면 풀 이동으로 찾음(기존 고정 코어 경로).
- 상대가 먼저 가져가거나 밴하면 데이터 엔진 순위대로 진행함.
- 로그: 'draft policy pick=16115 reason=고정 코어 확보'.
- 사용자가 룬·아티를 다시 맞추면 니키의 역할(딜·낙인·해제힐)이 바뀔 수 있음. 픽 순서는 이후 전적·사용자 지시로 조정함.
### 시험
- `tests/test_balance_patch_20261127.py` 5개 통과: 문장·수치·효과, 멱등, manifest·플래너 로드, 즐겨찾기 37, 니키 첫 픽(상대가 가져가면 제외).
- 관련 시험 통과: skill_rules, kill_priority, kill_value, dealer, power_v2, tempo, threat, enemy_skills, status_catalog, draft_coverage, wa_draft_data, okjeol_meta, rta_draft_variants, rta_local.
- test_focus_fire 실패 4건은 이번 변경 전 policy.py로도 같음(기존). `-X utf8` 없이 돌리면 arena rules.json cp949 읽기 오류가 남(기존, 관리자는 `-X utf8`로 실행).
- **다음 재기동 때 반영**(재기동은 다른 세션).

## 2026-11-29 01:15 니키 고정 코어를 첫 픽에서 빼기 (변경 B)
- 관찰: 옥절 첫 픽이 매판 니키(11-29 0:50~1:17, 3승 4패 중 첫 픽 전부). 첫 픽은 상대 픽이 공개되기 전이라 상대가 니키에 맞춰 드래프트할 수 있다.
- 변경(`rta_local/policy.py` .bak-20261129-0115 `pick_order`): 우리 픽도 상대 픽도 없는 첫 픽에서는 고정 코어를 앞세우지 않고 일반 순위(첫 픽 안전도 포함)로 고른다. 니키는 우리 다음 픽 차례에 확보(같은 몬스터를 양쪽이 고를 수 있어 상대가 가져갈 수 없음, 밴만 가능). 사용자 '니키 중점 픽'은 유지.
- 시험: 드래프트 92개 통과. 다음 시작부터 적용.
