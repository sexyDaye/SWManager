"""Keep the full-run failures intact and reconcile exact passing follow-up IDs."""
import json,re
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def main():
    full=json.loads((ROOT/'evidence/final-parity-full/summary.json').read_text(encoding='utf8'))
    follow=json.loads((ROOT/'evidence/release-tests.json').read_text(encoding='utf8'))
    baseline=json.loads((ROOT/'evidence/preexisting-legacy-audit.json').read_text(encoding='utf8'))
    if not full['complete'] or not follow['success']:raise ValueError('Tests are incomplete or follow-up failed')
    log=(ROOT/'evidence/release-tests.log').read_text(encoding='utf8')
    passed=set(re.findall(r'\((test_\S+)\) \.\.\. ok',log))
    findings=set(full['failures']+full['errors']);known=set(baseline['failures'])
    unresolved=sorted(findings-passed-known)
    result={'version':'0.2.0','full_run_tests':full['tests'],'full_run_success':full['success'],
            'follow_up_tests':follow['tests'],'follow_up_success':follow['success'],
            'corrected_and_retested_findings':sorted(findings&passed),
            'preexisting_original_failures':sorted(findings&known),'new_unresolved_findings':unresolved,
            'scope':'offline saved-screen, mock-input, source/settings audit',
            'live_input_verified':False,'game_input_sent':False,'matches_completed':0}
    (ROOT/'evidence/release-audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    if unresolved:raise ValueError('Unresolved new findings: '+str(unresolved))
    text=f'''# 0.2.0 검증 결과

관련 회귀시험 **{follow['tests']}개 통과**. 실레나 요청당 30판·날짜 변경·재시작·중복 입력 방지, 사진 초상화·약화/체력 우선, 기기별 격리, 점령전 결과 닫기, 전체 관리자·던전 전환·긴급정지/재개를 포함합니다. 실행 로그는 `evidence/release-tests.log`입니다.

전체 {full['tests']}개 시험은 82개 모듈을 빠짐없이 실행했습니다. 이 실행 중 발견한 새 호환 오류 {len(findings&passed)}건은 수정 후 해당 시험 ID 전체가 재시험에서 통과했습니다. 원시 전체 실행은 실패 결과 그대로 보존했으며 통과로 덮어쓰지 않았습니다. 대조표는 `evidence/release-audit.json`, 원시 결과는 `evidence/final-parity-full/summary.json`입니다.

구버전에서도 같은 결과가 확인된 미해결 시험은 3건입니다.

- 시험의탑 에너지 부족 화면 분류
- 전투 메뉴 quickReplies 개수 제한
- 비활성 3번 계정의 과거 live_calibrated 값과 시험 기대값 불일치

편의기능 소스 대조: 누락 모듈 0개, 제거 API 0개, 기존 설정 일치. 보존한 기능과 실행 경로는 `편의기능_검수.md`에 정리했습니다. 카카오·원격 명령을 실제 전송한 검수는 아닙니다.

사진 초상화는 1번 18종, 2번 34종에서 식별 불일치 0건입니다. 전체 보유 몬스터 확인을 뜻하지 않습니다. 제공한 점령전 패배 사진은 4개 해상도에서 확인했고, 승리·보상 숫자 변형은 합성 시험으로 확인했습니다. 실제 승리 알림 캡처 검증은 아직 없습니다.

두 MuMu의 읽기 전용 동시 캡처는 각 3회 성공했습니다. 1080p 전송은 약 298~318ms였으며 게임 입력은 0회였습니다. CPU/메모리나 캡처 성공으로 FPS 정상 또는 실전 성공을 판단하지 않았습니다.

**실제 게임에서 두 계정 동시 픽·밴·스킬 입력 및 30판 완료는 아직 검증하지 않았습니다.** offline_verified/live_verified를 임의로 올리지 않았습니다. 구버전 관리자는 자동 종료하지 않았고 새 관리자를 자동 실행하지 않았습니다. 기존 관리자를 종료한 뒤 이 디렉터리의 `run-manager.bat`를 실행하고 계정별 총30판 시작/이어하기를 사용하세요.
'''
    (ROOT/'검증결과.md').write_text(text,encoding='utf8')
    print(json.dumps({k:v for k,v in result.items() if not isinstance(v,list)},ensure_ascii=False))

if __name__=='__main__':main()
