# 19. 매일 오전 8시 PC·MuMu·서머너즈워 자동 시작

- 2026-11-18 월드보스 전환 보완: 별도 인식기 소유의 월드아레나 로비/안내도 기존 게임으로 판독해 무입력 반환. 관찰용 preflight의 배치 재개 부작용은 호출하지 않음. 재기동 후 살아 있는 월보/전환의 결과는 해당 소유권이 있을 때만 전용 판독기를 관찰 동안 켜서 일반 관리자에 반환한다. 정지·거래 보호 유지. 관련105개 시험 통과, 운영 확인은 [작업 기록](../../qa-native/world-boss-batch-20261118/REPORT.md).
- 10:17 운영 확인 완료: 실제 옥절 wb_result에서 접속 완료·기존 Worker 복귀, 세 계정 managed 및 오늘 월보3/3·보상·메인 복귀/중복 방지 확인. 계정별 정지·편성·충전 규칙 유지.

최종 갱신: 2026-11-17 밤. Windows 로그인 및 관리자 직접 실행 시각과 관계없이 관리자·MuMu 3개·서머너즈워 접속 준비를 자동 실행한다. BIOS와 Windows 비밀번호 입력은 사용자가 담당한다. 아래 기존 전원 안내는 참고이며 자동 로그인 설정을 다시 시도하지 않는다.

## 사용자 규칙

- Windows 로그인 후 시각과 관계없이 준비한다. 추가 매일 한국시간 오전 08:00 보완 예약도 유지한다. PC가 켜지는 시각과 실제 게임 관리 시작 시각을 구분한다.
- 다에·옥절·희옥 3계정 공통 적용. 단말 이름은 Android Device / Android Device-1 / Android Device-2다.
- 기존 긴급정지·사용자 일시정지·거래 미정산은 자동으로 해제하지 않는다. 이번 설치·종료에서도 긴급정지를 유지한다.
- 2026-11-17 최신 지시: 기존 관리 정지 중에도 단말 기동·게임 접속·광고/우편함 닫기까지만 수행한다. 구매·전투·판매는 시작하지 않는다. 접속 준비 중 새 긴급정지/F8/정지 상태 변경은 즉시 준비도 취소한다. [변경 기록](../../qa-native/startup-login-only-20261117/REPORT.md).
- **2026-12-04부터 게임 접속 순서로 바뀜(아래 12-04 절)**: 우편함 → 탐색 → 죽던30 → 월드보스3 → 아레나, 로그인마다.
- (옛) 2026-11-17 아침 순서: 오전 접속 준비 후 **탐색 완료 보상 정리·재시작/현재 상태 확인 → 세 계정 모두 죽던 심연 Hard 30회 실행 확인 → 배경 던전을 유지하며 아레나**. 단계는 재기동 후 유지한다. 관리 정지 중에는 접속 준비까지만 하고 이 관리 단계는 명시 재개를 기다린다. [변경 기록](../../qa-native/morning-order-20261117/REPORT.md).
- 광고와 우편함은 개수를 가정하지 않고 반복해서 닫는다. 매번 인식·안정 화면·입력 직전 새 화면 대조를 거치며, 게임 시작 자체의 반복 제한과 전체 준비 제한시간은 유지한다.
- 탐색·일반 던전·아레나·시탑·아메리아 모드·실시간 아레나는 기존 설정을 사용한다. 자동 시작에서 새 실시간 아레나 30판 요청을 만들거나 팀을 바꾸지 않는다.
- 일반 던전은 번개 50개 이상에서 재개하고, 크리스탈 2,000 기준은 일반 충전 구매에 적용한다. 탐색은 별도의 기존 잔액 유지 기준 없는 충전 정책을 유지한다.

## 실제 구성

| 구성 | 역할 |
|---|---|
| `profiles/daily-startup.json` | 활성 여부, 매일 08:00~12:00 보완 범위, 3계정, 실행 파일, 검증한 패키지 |
| `tools/daily_startup.py` | 로그인 예약은 `--now`로 시간과 관계없이 GUI 진입. 중복 관리자 유지. `--check`는 읽기 전용. 관리 정지는 보존하고 승인된 접속 준비만 수행 |
| `tools/launch-daily-startup.ps1` | 콘솔을 숨겨 실행, stdout/stderr 파일 보관 |
| `tools/install_daily_startup.ps1` | Windows 예약 등록/제거, 기존 작업 XML 백업, 설치 결과 기록 |
| `swmanager/daily_startup.py` | 관리자가 소유하는 예약·계정별 준비·정지 검사·진행 상태·재시도 |
| `swmanager/mumu_launcher.py` | 정확한 VM·ADB 바인딩, Android 준비, 설치 패키지·실행 Activity 검증과 실행 |
| `swmanager/startup.py` | 광고/공지 닫기 → 타이틀 시작 → 우편함 닫기. 기존 전투 문맥보다 먼저 새 접속 화면 처리 |
| `tools/configure_autologon.ps1` | 선택 설치 도구. 현재 사용하지 않음: Windows 비밀번호 입력은 사용자 담당으로 확정. 비밀번호 입력·저장 없음 |

초기 설계의 외부 조작 도우미·별도 API 대신 **기존 Manager 안에서 계정별 기동을 소유**하도록 구현했다. 디바이스가 원래 지연 연결되어 있어 초기화 코드를 중복 구현하지 않는다. Worker는 준비 중에 화면 조작을 양보하고, 게임 실행 후 기존 관리만 조작한다. 기존 로컬/카톡 인증 구조는 그대로 사용한다.

## 확인한 PC·단말

- ASUS TUF GAMING B650EM-E WIFI / Windows 11 Pro. S3·최대 절전 지원. Windows 시간대 Korea Standard Time.
- MuMu CLI 6.8.0.0, Android 12. 설치 경로 `C:/Program Files/Netease/MuMuPlayer/nx_main/mumu-cli.exe`.
- 기준 설정은 3계정이 있는 `manager-config.json`. 두 계정만 있는 `rta-config.json`을 자동 시작 대상 목록으로 복제하지 않는다.

| 소환사 | VM | 고정 ADB | 설치 패키지 |
|---|---:|---|---|
| 다에 | 0 | 127.0.0.1:16384 | com.com2us.smon.normal.freefull.google.kr.android.common |
| 옥절 | 1 | 127.0.0.1:16416 | 동일 |
| 희옥 | 2 | 127.0.0.1:16448 | 동일 |

세 VM 설정의 실제 포트 일치와 게임 9.3.9 설치를 확인했다. 세 단말에서 실제 launcher Activity를 조회해 `패키지/.SubActivity`로 확인했다. Activity는 실행 때 다시 조회한다.

## 실행 흐름

1. Windows 로그인 후 또는 매일 08:00에 예약 진입점 실행. 로그인 트리거는 `--now`로 실행하여 시간과 관계없이 준비한다. 기존 관리자의 매일 08:00~12:00 보완 루프는 유지한다.
   - 관리자 직접 실행도 서비스 시작 시 한 번 준비를 요청한다. 기존에는 로그인 실행 도구만 즉시 요청해 야간 직접 실행 시 MuMu가 켜지지 않았다. 이제 모든 GUI 시작 경로가 같은 준비 서비스를 사용하며, 당일 성공 기록이 있어도 실제 단말을 확인한다. 동일 프로세스의 중복 서비스 start는 요청/스레드를 중복 생성하지 않는다.
2. 기존 관리자 실행 잠금이 있으면 중복 관리자 실행 생략. 기존 관리자의 예약 루프가 준비를 담당한다.
3. 거래·잠금 화면·기존 실시간 아레나 상태 확인. 저장된 관리 정지가 있으면 접속 전용 허가를 만들고, 새 정지/상태 변경은 준비도 차단한다.
4. VM 0/1/2를 10초 간격으로 기동 요청하고 각 단말 준비는 독립적으로 진행.
5. 지정 serial 연결 → get-state=device → sys.boot_completed=1 확인. 단말별 최대 180초.
6. 실제 설치 패키지·Activity 확인. 이미 전면에서 실행 중인 게임은 유지. 백그라운드 게임은 강제 종료 없이 해당 Activity로 복귀.
7. 기동 조작권을 Worker에 넘김. 시작 도우미는 화면 터치를 하지 않는다.
8. 새 접속 화면을 먼저 인식해 오늘 숨기기/광고·공지 닫기, 게임 시작, 우편함 닫기 처리. 기존 프레임 2개와 입력 직전 새 화면 검증 유지.
9. 새 관리 화면을 안정적으로 확인한 뒤 `자동 관리 중`으로 표시. 프로세스 존재·연결 성공만으로 완료 처리하지 않는다.

한 계정 부팅 실패는 다른 두 계정과 분리한다. 준비 실패는 2분 간격·당일 최대 3회로 제한한다. 같은 날 재부팅해도 과거 성공 상태만 보고 생략하지 않고 실제 단말을 다시 확인한다. 이미 진행 중인 게임·전투를 강제 종료하지 않는다. 공유 adb kill-server, 새 Windows 캡처, 노란 테두리를 추가하지 않는다.

## 관리자·카톡

- 관리자 설정에 `아침 자동 시작`, 활성 체크, 소환사별 실제 단계, `지금 시작 준비 · 정지 유지` 추가.
- 카톡 설정 메뉴의 `자동 시작`: 현황/지금 시작 준비/켜기/끄기. 모든 실제 준비는 같은 Manager 서비스로 전달하고 긴급정지를 해제하지 않는다.
- 계정 현황 공통 `daily_startup` 정보를 관리자와 카톡 표시가 공유한다. 단말 기동·게임 실행·게임 화면 확인·실패·정지 보류를 구분한다.
- 진행 상태는 `ledger.sqlite3`의 계정 플래그 `daily_startup`, 상세 로그는 `runtime.log`에 저장한다. 별도 상태 DB/API를 중복 생성하지 않는다.
- 설치 로그 `data-runtime/daily-startup-<시각>.stdout.log`, `.stderr.log`; 최신 경로 `daily-startup-last-launch.json`. 같은 로그 동시 열기/덮어쓰기를 피한다. 전원 설정 정보는 `daily-startup-host.json`.

## Windows 예약 설치 결과

- 작업 경로 `\Summoners\DailyStartup`, 상태 Ready.
- 다음 실행 2026-11-17 오전 08:00 한국시간 확인.
- 매일 08시 + 사용자 로그인 20초 후 + 잠금 해제 트리거.
- 현재 사용자 InteractiveToken, 최소 권한, 중복 실행 IgnoreNew, StartWhenAvailable, WakeToRun.
- 실행 시각은 +09:00으로 명시. 놓친 실행은 프로그램이 08:00~12:00 안에서만 보완한다.
- 관리자 프로세스의 강제 종료 제한을 두지 않는다. 정상 종료 이후 다음 예약에서 다시 실행할 수 있다.
- BIOS RTC와 자동 로그인이 없어도 PC가 켜져 있고 Windows에 로그인돼 있으면 예약은 실행할 수 있다.

## 사용자가 처리할 전원·로그인

완전히 종료된 PC를 켜려면 BIOS RTC 설정이 필요하다. Windows 예약의 WakeToRun은 절전/최대 절전 복귀용이며 S5 전원 켜기 대신으로 보고하지 않는다.

ASUS 설정 경로: Advanced → APM Configuration → ErP Ready Disabled → Power On By RTC Enabled → 날짜 0(매일) → 08:00:00. 현지 시각과 대기 전원 공급을 확인해야 한다. 실제 BIOS 값은 설정하지 못했다.

자동 로그인 설치 스크립트는 구현했지만 현재 Windows 토큰이 관리자 권한이 아니어서 적용하지 못했다. 사용자 비밀번호는 프로젝트·로그·명령행·레지스트리에 저장하지 않았다. 관리자 권한으로 이 스크립트를 실행하면 숨김 입력을 받고 Windows LSA 비밀 저장소만 사용한다. Windows 빠른 시작 비활성화도 관리자 권한이 없어 보류했다.

현재 요청 범위는 Windows 로그인 이후 자동 실행이다. BIOS 전원 예약과 Windows 비밀번호 입력은 사용자가 처리한다. 로그인 이후 관리자·세 단말·게임 접속과 아침 순서는 실제 확인을 마쳤다.

## 시험·운영 기록

- 2026-11-18 18:14: 다에·옥절·희옥 모두 Google Play 공식 서머너즈워9.4.0(versionCode94001) 업데이트 및 설치 시각 검증. 추가14.40MB 자료 확인 후 기존 접속 보조로 반복 광고/게임 시작/우편함/추가 광고 정리, 세 계정 메인 접속 및 기존 관리 복귀 확인. 다에 단말만 ADB 무응답으로 MuMu 공식 restart/launch 복구, 다른 두 단말 유지. 임시 작업정지 원복·미결거래0·기존 던전/편성/충전 규칙 유지. [작업 기록](../../qa-native/kakao-unresponsive-20261118/REPORT.md).

- 2026-11-17 아침 최종: 관련137개 시험 통과. 세 계정 모두 접속 준비 managed·아침 순서 done, 죽던30회 유지/시작 확인과 아레나 관리 완료를 실제 확인했다. 사용자 로그인/게임 이용 중 바뀐 정지·재개 상태는 보존했다. [최종 작업 기록](../../qa-native/morning-order-20261117/REPORT.md).
- 2026-11-17 밤 관리자 직접 실행: 야간 즉시 준비 요청·3계정 공통·당일 성공 후 재확인·중복 start·정지/거래/진행 중 실레나 보호 시험. 반영 및 실제 단말0/1/2·게임 확인 결과는 [작업 기록](../../qa-native/manager-launch-startup-20261117/REPORT.md)에 기록한다. 밤에는 아침 죽던 강제 실행 순서를 새로 생성하지 않는다.
  - 완료(22:46): 관련99개 시험 통과. 별도 즉시 준비 명령 없이 직접 GUI 실행으로 세 단말·게임 실행→복수 광고/시작/우편함 정리→세 계정 managed 실제 확인. 희옥은 재접속 후 풀린30회 체크까지 복원해 기존 강철12층30회 running 확인. 정지/던전선택/월보자동/옥절 룬 공간 대기·일반50 규칙 유지, 미결거래0.

- 기존 광고/타이틀/우편함 실제 이미지 및 2026-11-17 세 단말의 실제 접속 광고로 인식 검증. 오늘 세 화면 모두 startup_notice / startup_notice_close 확인.
- 실제 세 VM 기동, 지정 ADB 연결, 게임 패키지·Activity 조회, 게임 실행과 현재 광고 캡처까지 확인했다. 화면 터치·전투 시작·긴급정지 해제는 하지 않았다.
- 최종 관련 시험·예약 실행 검사·수정 전 백업·관리자 반영·PC 종료 기록: [작업 기록](../../qa-native/daily-startup-20261117/REPORT.md).

## 공식 참고

- [ASUS RTC 전원 예약](https://www.asus.com/kr/support/faq/1043640/)
- [Microsoft InteractiveToken](https://learn.microsoft.com/en-us/windows/win32/taskschd/principal-logontype), [WakeToRun](https://learn.microsoft.com/en-us/windows/win32/taskschd/taskschedulerschema-waketorun-settingstype-element)
- [Microsoft 자동 로그인과 보호 저장](https://learn.microsoft.com/en-us/sysinternals/downloads/autologon)


## 2026-11-18 탐색 후 저에너지 아레나 전환
- 탐색 시작 후 번개50 미만이면 죽던은 회복 대기하고 아레나는 계속 관리. 취소한 죽던 변경 중 표시가 아레나까지 막던 원인을 수정. 해당 아침 요청의 오래된 잔여 표시도 보호 조건 아래 복원.
- 계정 설정·편성·기존 충전 상품/가격/잔액 검증 유지.
- 백업·시험·실제 운영 결과: [작업 기록](../../qa-native/arena-tier-refresh-20261118/REPORT.md).

- 운영 검증 중 기존 월드보스 지도에서 접속 보조가 대기하던 원인도 보완. 검증된 지도·던전 이동 화면과 월드보스 화면은 입력 없이 기존 관리 소유자에게 반환하고 실제 새 프레임으로 준비 완료를 확인한다. 이미 진행 중인 작업을 새로 시작하거나 보상을 접속 보조에서 정산하지 않는다. 관련 실제 지도와 기존게임 무입력 복귀 시험/운영 결과는 같은 작업 기록에 보관.

- 2026-11-18 운영 완료: 기본 아레나 포함78개 및 접속 복귀/선택 보존88개 관련 시험 통과(중복 포함, 합산하지 않음). 옥절 심판자★★/청록 테마 공통 값·카톡 실제 이미지 확인, 희옥 날개9→4 소모·아레나drain 확인, 다에 기존 지도→월드보스 전투 복귀 확인. 미결거래0. 세부 증거와 완료 상태는 arena-tier-refresh-20261118/REPORT.md·verified.json에 기록.

## 2026-11-19 부팅 후 MuMu 미실행 수정
- 원인: 관리 정지 중 접속 준비 허용 사유에 `challenge_owned`(챌린지 진행 중 종료)가 없어 세 계정 모두 "사용자 일시정지 유지"로 막힘 → MuMu 미기동. 챌린지 복구는 MuMu 없이 즉시 연결해 정지.
- 수정: `paused_login`에 `challenge_owned` 추가(접속만, 소유권 유지). 챌린지는 단말이 없으면 아침 준비가 끝날 때까지 `device_wait` 후 연결, 이미 게임이 실행 중이면 로그인 단계 생략. 종료 전 저장된 경기는 40분 초과 시 정리.
- 시험 `tests/test_boot_with_challenge_20261119.py`. 실기 08:26 MuMu 3개 기동·로그인, 08:35 예약된 일반아레나 실행 확인. 상세 `docs/crystal-off-and-fixes-20261118.md`.

## 2026-11-19 이미 실행 중인 게임은 로그인 절차 생략
- 관리자 재기동 때 게임이 이미 전면 실행 중이면 정지 여부와 관계없이 로그인 확인(마을 화면 최대 15분 대기)을 하지 않음 → 계정 관리 즉시 계속. 원인: 마을 외 화면(인페라스 준비·차원아레나)인 계정이 재기동마다 최대 15분 멈춤. 시험 `tests/test_boot_with_challenge_20261119.py`.

## 2026-11-22 — 게임 업데이트 요청 화면 자동 처리 (3계정 공통)
- 사용자: "겜키다가 업데이트 요청화면나오면 업데이트 누르도록 조치해요"
- 실제 화면(11-18 강제 업데이트 기록): 게임 팝업 '최신 버전이 등록되었습니다. 업데이트 후 다시 실행해 주세요.'[확인] → Google Play 게임 페이지 [업데이트]/[제거]
  → 설치 후 [플레이]/[제거] → 추가 자료(기존 `startup_download` 수락) → 기존 접속 보조(광고·시작·우편함).
- 변경(`swmanager/startup.py`·`startup_login.py`, 백업 `.bak-20261122-1053`, 템플릿 `profiles/templates/startup/update_*·store_*` + `anchors.json`):
  - `startup_update_required` → [확인], `startup_store_update` → 왼쪽 파란 [업데이트], `startup_store_play` → [플레이], `startup_store_wait`(진행 중) → 입력 없음.
  - 스토어 화면은 'Google Play' 머리글·게임 제목·[제거] 버튼이 모두 보일 때만 인정, [제거]는 위치 확인용일 뿐 절대 누르지 않음.
    [업데이트]/[플레이]는 같은 파란 버튼이라 색 평균으로는 구분 불가(둘 다 .93 이상) → 흰 글자 모양 비교(일치 1.0 / 불일치 0.126, 기준 .6).
  - [확인] 뒤 10초 동안 게임도 스토어도 아닌 화면(게임 종료)이면 adb로 설치된 게임의 공식 스토어 페이지(`market://details?id=<com.com2us.smon.*>`, Play 스토어 앱 지정)를 1회 열기.
    게임이 계속 진행되면(마을 등) 스토어를 열지 않음. 패키지가 하나로 확인되지 않으면 열지 않음.
  - 스토어 단계는 접속 제한시간 30분(일반 15분), 같은 버튼 3회 반복 시 정지(기존 규칙). 관리자 내부 접속 처리와 로그인 보조 둘 다 적용.
- 시험: `tests/test_game_update_20261122.py` 8건(실제 화면 4장, 수정 전 실패) + 시작·로그인·일일 기동·광고·우편함 관련 96건 통과.
- 반영: 2026-11-22 10:56:36 재기동. 실제 업데이트가 나올 때 처음 동작함(현재 업데이트 없음 — 실기 확인 대기).
- 같은 날 10:57 실기 발견: 옥절이 '총 0.02MB의 데이터가 다운로드 됩니다'(추가 자료) 창에서 `unknown_screen_persisted` 정지. 창이 4줄('다운로드 중에 홈버튼…' 추가)로 바뀌어
  기존 `data_*` 기준(3줄·'14.40MB' 포함)이 모두 불일치(.82~.88). 용량 줄을 빼고 Wi-Fi·홈버튼 문구·[예]·[아니오]로 두 번째 기준(`data2_*`) 추가 → 0.02MB·14.40MB 모두 인식, [예]만 누름.
  시험 1건 추가(시작 관련 97건 통과). 10:59:55 재기동 → 11:00:03 옥절 [예] → 게임 시작 → 광고 닫기 → 마을 진입 연출 중 다시 unknown 정지 → 11:01 재개 → 출석 광고 닫고 월드보스 진행.
- 11:15 추가(사용자 "왜 3번은 업데이트 안받고 시작안해요 ?"): 희옥은 관리 정지(`user_pause`, 11-21 22:08~) 상태에서 게임이 이미 실행 중이라
  `prepare`가 접속 화면 처리 없이 바로 'ready_paused'로 끝냄(11-19 '실행 중 게임은 15분 대기 없이' 규칙) → 추가 자료 창 방치.
  변경(`daily_startup.py`, 백업 `.bak-20261122-1114`): 실행 중 게임 + 정지(챌린지 소유 제외)면 현재 화면 1회 확인(`login_screen`) → 접속 화면이면 로그인 보조 실행, 아니면 기존대로 즉시 ready_paused.
  시험 3건(수정 전 실패) + 시작 관련 107건 통과. 11:16:17 재기동 → 희옥 11:16:48 추가 자료 수락 → 광고·시작·우편함·광고 → 11:17:28 마을 확인 →
  사용자 질문에 따라 관리 재개 → 월드보스 진행, managed.

## 2026-11-29 12:00 재부팅 뒤 다에·희옥 자동 시작 안 됨
- 증상: 11:59 아침 자동 시작에서 account1·3 `blocked · 기존 중단 사유 확인 필요` → MuMu도 안 켜짐(옥절만 시작).
- 원인: 전날 01:18~01:23 Claude가 월드아레나를 멈추려고 보낸 `dungeon:death`가 PC 종료로 끊겨 두 계정 일시정지 사유가 `dungeon_change_interrupted`로 남음. 부팅 복구 허용 사유(`startup_recovery`)에 없어서 막힘. 막힘 메시지에 사유가 안 나와 찾기 어려웠음.
- 변경(`swmanager/daily_startup.py` .bak-20261129-1230): 부팅 복구 허용 사유에 `dungeon_change_interrupted`·`remote_command_timeout`·`activity_unknown_screen`·`arena_navigation_unverified`·`arena_auto_enable_failed`·`arena_cycle_timeout`·`world_arena_entry_unacknowledged`·`world_arena_entry_screen_required`·`dimension_arena_unverified` 추가(구매·판매 미확인은 기존대로 막힘). 막힘 메시지에 사유 표시 `기존 중단 사유 확인 필요(사유)`.
- 조치: 12:52 재기동 → 12:54·12:55 두 계정 MuMu·게임 로그인 확인 → resume → 13:01 일반 관리(아레나) 진행 확인. 시험: 시작 관련 65개 중 실패 1(`test_one_active_world_arena_does_not_block_other_devices`, 변경 전에도 실패).
- 참고: 업데이트 뒤 일반 아레나 전투 화면은 기존 규칙으로 인식됨(13:01 arena_battle_off [183,528]) — 설계 05 '미확인' 해소.

## 2026-11-30 10:40 — 재부팅 뒤 옥절 'dungeon_change_interrupted' 반복 차단 (11-29 수정 보완)
- 증상: 10:36부터 옥절이 `blocked(기존 중단 사유 확인 필요(dungeon_change_interrupted))` → vm_starting을 10초마다 반복.
- 원인: 11-29에 넣은 복구 사유 목록(startup_recovery)이 `for_login=True`일 때만 적용. 게임이 이미 실행 중인 경로는 `allowed()`가 `blocked(w)`(for_login 없음)를 불러 그대로 막힘. 또 재개(resume) 사유 목록에도 빠져 있었음.
- 수정(`swmanager/daily_startup.py`, 백업 `.bak-20261130-1040`): 복구 목록을 두 경로 모두에 적용, 같은 목록을 재개 목록에도 추가(세 계정 공통). 시작 시험 65개 중 기존 실패 1개(test_one_active_world_arena…)만 남음.
- 재기동 주의: CloseMainWindow 뒤 'rta_local gui' 프로세스가 남아 새 관리자가 안 뜸(사용자가 창 꺼짐을 봄) → 루트 `.venv\Scripts\python.exe … rta_local` 프로세스 트리를 taskkill /T 후 explorer로 재실행. 10:39 정상 기동·옥절 게임 확인 단계 진행 확인.

## 2026-12-03 08:29 — 아침 시작 뒤 세 계정 정지 (수집기 정지 잔존 + 접속 중 캡처 시간초과)
- 사용자: "세개 계정 키다 또 멈췄는데 원인분석하고 …" — 상세 `qa-native/startup-stall-20261203/REPORT.md`.
- 원인 1(주원인, 세 계정): 12-02 23:06~23:27 리플레이 수집기가 세 계정에 `pause`(owner `local-replay-study`)를 걸고 녹화하던 중 00:13 PC 종료로
  수집 프로세스가 죽어 마지막 `resume`이 없음 → `manual_pause=user_pause` 잔존 → 08:29 접속은 끝났지만 `ready_paused`(관리 정지 유지).
  12-02 10:28(앱 업데이트로 수집 종료, 6시간 정지)과 같은 유형.
- 원인 2(부원인): 접속 루프(`startup_login.run`)에서 adb 화면 캡처(`exec-out screencap`, 5초 제한) 한 번의 `TimeoutExpired`가 접속 시도 전체를 'failed'로 끝냄 →
  2분 뒤 처음부터 재시도. 다에 08:31·08:35, 희옥 08:30·08:34(11-28·11-30에도 희옥 1회). 세 단말·게임 로딩이 겹칠 때만 느림(평소 0.3초).
  재기동 뒤 traceback으로 호출 위치 확인: `rta_local/device.py _read_frame → exec-out screencap timed out after 5 seconds`.
- 변경(세 계정 공통, 백업 `.bak-20261203-0840`):
  - `startup_login.py`: 캡처·화면 판정의 일시 읽기 오류(TimeoutExpired/TimeoutError/OSError/DeviceError, `InputUncertain` 제외)는 경고 후 2초 뒤 다시 보기,
    연속 10회면 기존처럼 중단. 탭 직전 확인 캡처가 실패하면 그 회차는 입력 없이 넘어감. 입력(탭)은 여전히 재시도 없음.
  - `daily_startup.py`: 예외로 실패하면 traceback 기록. `release_replay_orphans()`(60초마다, 접속 중 계정 제외): 수집기가 건 정지만 남은 계정 자동 재개.
  - `replay_study.py`: `orphan_pause()` = 상태 파일이 진행 중 + 그 계정 수집 프로세스 없음 + 마지막 pause/resume 명령이 수집기의 pause +
    수집 마지막 갱신 뒤 다른 `paused: user_pause` 기록 없음. 해당하면 상태 파일 'stopped'로 바꾸고 재개. 사용자가 건 정지(카톡·원격·관리자 버튼)는 유지.
    `_alive()`가 `-X utf8`에서 tasklist 한글 출력 해독 실패(스레드 예외 소음)하던 것도 바이트 읽기로 수정.
- 시험: `tests/test_startup_stall_20261203.py` 9건(읽기 오류 재시도·10회 중단·입력 불확실 비재시도·수집 정지 판별 5종·관리자 해제) 통과,
  시작·로그인 관련 77건 중 기존 실패 1건(`test_one_active_world_arena_does_not_block_other_devices`)만.
- 실기: 08:39 재기동 → 다에 08:39:21 `login-only screen read failed (1/10): TimeoutExpired` 뒤 그대로 진행 → 08:39:29 마을 확인(수정 전이면 실패·2분 대기).
  세 계정 정지는 08:39:3x 재기동 직후 재개됨(로그에 출처 없음 — 관리자 창 재개로 보임) → 자동 해제의 실기 발동은 다음 사례에서 확인 필요.
  남은 수집 상태 파일 3개는 08:42 'stopped'로 정리.

## 2026-12-04 13:5x — 게임 접속 순서 (아침 순서 대체, 세 계정 공통)
- 사용자(13:3x): "게임키잖아? 그럼 우편함 정리하고 탐색전투 선택판매하고 탐색전투 번충 500개짜리 해서 돌려놓고 그뒤로 에너지로 던전30회 돌리고 월드보스 3회돌리고 아레나날개소진하도록해야지 … 월드아레나 진행중일땐 안해도 되지만 다른건 해야지".
- 원인: 아침 순서에 월드보스가 없고 순서가 도는 동안 자동 월드보스도 막힘 / 탐색 재시작은 크리스탈 금지로 번개 450 부족 시 못 함 / 한 단계가 끊기면 'review'로 멈춤 / 12시 전 접속·하루 1번만.
- 변경(`swmanager/morning_routine.py` 재작성, `daily_startup.py`): **접속 도우미가 게임에 로그인할 때마다**(시각 무관, 로그인 1번 = 1회) `우편함 → 탐색(보상·룬 선택판매·번개 450 미만이면 IV 500/150 1회·8시간 시작) → 죽던 심연 Hard 30회 → 30회 묶음 끝 → 월드보스 3회 → 아레나 날개 소진`. 게임이 이미 실행 중인 관리자 재기동은 해당 없음.
  - 탐색 단계는 사용자 '탐색 8시간 시작'과 같은 요청 1건(source='game_start', 크리스탈 1회 허가, 설계 06·AGENTS.md).
  - 월드보스 입장이 돌고 있는 연속전투를 끝내므로 30회 묶음이 끝난 뒤(결과 화면·마을 대기·번개 대기, 최대 90분) 들어감.
  - 월드아레나 진행·시작 대기 중이면 기다렸다가 이어서. 단계가 실패하면 다시(최대 3번) → 다음 단계. 6시간이면 만료. 관리 정지 중엔 기다림.
  - 저장 이름은 'morning_routine' 그대로(관리자 표시 '게임 접속 순서').
- 검증: 관련 155개 시험 통과(`tests/test_game_start_routine_20261204.py` 20개 포함), 13:52 재기동 반영. 실제 다음 로그인 확인은 남음. [작업 기록](../../qa-native/game-start-routine-20261204/REPORT.md)

## 2026-12-05 09:41 — 리플레이 수집 시작이 재사용된 pid에 막힘 (세 계정 공통)
- 현상: PC 재시작(09:00) 뒤 희옥 수집기 시작(`run-replay-study-account3.vbs`)이 `account3 이미 진행 중 (녹화 중)`으로 거절(`replay-study-launch.log`). 상태 파일은 12-04 23:49에 멈춘 'recording' · pid 5600인데, 재부팅 뒤 5600은 **svchost**.
- 원인: `replay_study._alive(pid)`가 tasklist에 그 번호가 있는지만 봄 → 다른 프로그램이 같은 번호를 쓰면 '실행 중'. `running()`(시작·중지·현황)과 `orphan_pause()`(수집기가 건 정지 자동 해제)가 함께 틀림 — 후자는 재부팅 뒤 정지된 계정을 풀어 주지 못할 수 있었음.
- 변경(`swmanager/replay_study.py`, 백업 `.bak-20261205-0942`): `_alive(pid, account)` — 번호가 있고 이미지가 python이며, 계정을 주면 그 pid 명령줄이 `replay_study_run.py <account>`일 때만 참. 명령줄을 못 읽으면 예전 답(참)을 유지해 중복 수집을 만들지 않음. `running()`·`orphan_pause()`가 계정을 넘김.
- 시험: 새 `tests/test_replay_pid_reuse_20261205.py` 6건(다른 프로그램·다른 계정 python·이 계정 실행·명령줄 못 읽음·죽은 pid·세 계정 시작 막힘 없음) + `test_startup_stall_20261203` 9건 = 15/15 OK.
- 실기: 수정 직후 같은 상태에서 `running('account3')` False · 다에 실제 수집기 pid 34984 True(다른 계정으로 물으면 False) → 09:42:52 희옥 수집기 시작('열린 리플레이 정리' → 녹화). 관리자 09:42:45 재기동에도 실림(파일 09:42:28).

## 2026-12-05 15:2x 카톡 '재로그인'이 접속 도우미 루프를 씀

- 사용자 2026-12-05 "로그인만료는 내가 직접 로그인한케이스라. 차라리 카톡에다가 재로그인기능을 구현해줄래" — 만료 창 자동 처리는 하지 않고
  카톡 `N번 재로그인` 요청 때만(설계 10 같은 날 절, `swmanager/relogin.py`).
- `startup_login.run`에 선택 인자 `extra`(이미지 → 판독, 기존 판독보다 먼저), `extra_actions`(추가로 허용하는 동작 이름), `run_id`(증거 폴더)를
  더했다. 기본값이면 기존 아침 접속·로그인 전용 동작은 그대로(시험 `Route.test_without_extra_hook_the_route_is_unchanged`).
- 아침 접속 도우미는 `extra`를 넘기지 않는다 → 만료 창·계정 선택은 여전히 자동으로 누르지 않음(사용자 결정).

## 2026-12-07 10:11 — MuMu 플레이어 광고 닫기 + 월요일 '아레나 보상' 창 (세 계정 공통)
- 사용자(10:1x): "지금 광고뜬거는 플레이어 광고인데 최초 실행할때만 뜨거든 ? 그때 닫기누르는 로직추가해".
- 실제: 10:10 관리자 시작 → 세 계정 'Touch to Start' 위에 MuMu 플레이어 광고(오른쪽 위 '광고 제거' + ×, 광고 그림·'다운로드'). 10:11:57부터 `login-only screen unrecognized`로 12분 멈춤. 아래 '오늘은 그만보기'·원형 X는 기존 게임 공지(`notice_today`·`notice_close` 위치)가 광고 밑에서 어둡게 비친 것.
- 변경 1(`swmanager/startup.py`, 템플릿 `profiles/templates/startup/player_ad_remove.png`·`player_ad_close.png`, anchors 기준 0.95): '광고 제거' 버튼 + × 둘 다 맞으면 맨 먼저 `startup_player_ad` → `startup_player_ad_close` = × (1000 기준 [862,73]). '광고 제거'(구매)·'다운로드'는 누르지 않음. `startup_login` LOGIN_ACTIONS·CLOSE_ACTIONS(여러 번 닫기 허용)·진행 문구 '플레이어 광고 닫는 중'. 관리 중 경로(`startup.preflight`)도 같은 판독.
- 판독 검사: 광고 화면 18장(세 계정) 모두 인식, 다른 접속·게임 프레임 415장 오인식 0(가장 비슷한 값 0.885/0.924).
- 실제 확인: 10:23 재기동 → 10:23:32 옥절·10:23:42 다에·10:23:52 희옥 `action=startup_player_ad_close` → 공지 닫기 → 게임 시작 → 출석 팝업 닫기 → 관리 진행.
- 변경 2(`swmanager/dungeons.py`, 템플릿 `profiles/templates/dungeon/arena_weekly_title/label/ok.png`, 기준 0.96): 월요일 첫 접속의 주간 '아레나 보상' 창('Arena Reward', 크리 '획득!!!' — 이미 지급됨)을 `dungeon_promotion` overlay `arena_weekly_reward`, '확인'([500,428]) 누름. 등급 배지·보상량은 주마다 달라 판별에 안 씀. 10:24 다에·희옥이 이 창을 모르는 화면으로 봐 10:26 정지(`arena_navigation_unverified`·`exploration_screen_unverified`). 판독: 실제 4장 인식, 다른 390장 오인식 0. 10:30 재기동 전에 이미 닫혀 있어(손으로 닫은 것으로 보임) **실제 동작은 다음 월요일 확인**.
- 시험: `tests/test_player_ad_20261207.py`(광고 인식 3해상도·×만 누름·'광고 제거'/'다운로드' 안 누름·기준 둘 다 필요·접속 흐름 세 계정; 아레나 보상 인식·기준 셋 다 필요) + 접속 관련 시험 69개 통과. 작업 기록 `qa-native/player-ad-20261207/REPORT.md`.

## 2026-12-09 접속 순서와 남아 있던 월드보스가 서로 기다림 (사용자 "옥절은 왜저렇게 자꾸 멈춰요 ? 조치좀해요 제대로")
- 사실: 옥절 00:04 자동 월드보스 시작 직후 adb 끊김(정지). 08:31 접속 뒤에도 `world_boss_task` enabled(phase entry). 접속 순서가 우편함 단계에서 마을을 잡았지만
  우편함은 월드보스 진행 중이라 시작 안 함(6분) → 탐색 단계도 마을을 잡았지만 탐색은 월드보스에 양보 → 월드보스는 엔진에서 접속 순서 뒤라 화면을 못 받음.
  08:31~08:42 번개 200을 두고 아무것도 안 함(정지 표시 없음).
- 수정(`morning_routine.tick`, 세 계정): 이미 진행 중인 월드보스가 있으면(월드보스 단계 제외) 접속 순서가 양보하고 끝난 뒤 이어감. 백업 `swmanager/morning_routine.py.bak-20261209-0850`.
- 시험: 새 `tests/test_morning_yields_world_boss_20261209.py` 2개(수정 전 1개 실패) + 접속 순서·월드보스 49개 통과.
- 반영: 08:42 재기동 → 08:43:26 옥절 월드보스 입장·진행(08:44 1회 보상). 남은 확인: 월드보스 3회 뒤 접속 순서(우편함·탐색·죽던 30) 이어짐.

## 12-10 ADB 'offline' 굳음 → 그 단말만 끊고 다시 연결 (v1.3.12)
- 08:31 다에(127.0.0.1:16384): MuMu는 `start_finished`인데 `adb devices`가 offline. 부팅 대기 반복은 `adb connect`(답: already connected)만 해서 그대로 남았다. 손으로 `adb disconnect 127.0.0.1:16384` → `connect` 하자 바로 device·boot_completed=1, 08:33:57 게임 실행.
- 변경: 연결 뒤 `get-state`가 device가 아니면 그 serial만 `adb disconnect` 후 다음 반복에서 다시 connect(`mumu_launcher.prepare_android`). 캡처 재연결(`swmanager/adb.py reconnect`)·단말 연결(`rta_local/device.py connect`)도 한 번 끊고 다시 연결. `kill-server`는 쓰지 않는다(세 계정 공유).

## 12-10 Android 15 단말·꺼진 게임을 켜면 작업 초기화 (v1.3.14)
- 세 계정이 Android 15 단말(MuMuPlayerGlobal-15.0-3/4/5)로 옮겨졌다. 접속 도우미(`mumu_launcher`)는 12·15 두 엔진을 받고 단말 엔진 번호로 켠다. 이유·글꼴 조치는 설계 37 12-10 v1.3.14 절.
- 접속 도우미가 **꺼진 게임을 켰을 때**(`last_open_launched=True`, 값은 공유 실행기라 켠 직후 바로 읽음) 로그인 전에 `state_reset.fresh_game`으로 옛 게임 작업을 지운다. 로그인 뒤 접속 순서는 기존대로 우편함부터. 이미 실행 중인 게임은 그대로(작업 유지).
- 화면 확인 실패 정지(`stall_recovery.SCREEN_PAUSES`)는 차단 판정·재개 모두 같은 목록을 쓴다. 월드보스 화면 확인 실패도 이제 접속 때 풀린다.

## 2026-12-13 13:0x — 멈춘 MuMu 단말은 그 단말만 다시 켬(다에 보고, 세 계정 공통 · v1.4.21)

- 사용자: "하나가 자꾸 안켜지네 확인해서 조치해줘"
- 증상:
  - 다에(MuMu 4번, 127.0.0.1:16512)가 11:41과 12:18 두 번 모두 접속에 실패했다.
    - 11:41: 화면 인식 실패로 정지.
    - 12:18: '접속 화면 읽기 반복 실패 · TimeoutExpired' → `adb_disconnected`.
  - 13:07 확인:
    - MuMu는 `start_finished`라고 보고했다.
    - 그러나 단말 프로세스(MuMuNxDevice pid 25416)는 '응답 없음'이었다. 50분 동안 CPU 12,487초를 썼고 ADB는 `offline`이었다.
    - MuMu의 shutdown 명령에도 반응하지 않았다.
  - 4번 단말만 강제 종료하고 다시 켜자 25초 만에 부팅됐다. 재로그인 명령으로 13:11에 접속했다.
- 원인:
  - 단말 프로세스가 멈추는 것은 MuMu 쪽 문제다. 전날 02:20 PC를 `shutdown /f`로 끈 것이 영향을 줬을 수 있으나 확정은 못 했다.
  - 관리자 쪽 빈틈: 단말이 켜져 있다고 보고되는 한, 그 단말을 다시 켜는 경로가 없었다. 12-10의 ADB 연결만 끊고 다시 잇는 조치로는 멈춘 단말이 돌아오지 않는다.
- 수정(`swmanager/mumu_launcher.py`):
  - `restart_vm(account)`:
    - 그 계정 단말만 MuMu `control … shutdown`으로 끈다.
    - 20초 안에 꺼지지 않으면, MuMu가 알려 준 그 단말의 pid를 강제 종료한다. 이때 tasklist로 MuMu 프로세스인지 먼저 확인하고, 아니면 종료하지 않는다.
    - 그다음 다시 켠다. 다른 단말은 건드리지 않는다.
  - `prepare_android`: Android 준비를 기다린 지 90초가 지나도 ADB가 안 되면 단말을 한 번 다시 켠다. 이 대기에서 직접 켠 단말이면 150초를 기다린다. 그 뒤 다시 기다린다.
  - `adb_ready(account)`: 연결·부팅 확인. 안 되면 그 serial의 연결만 끊는다.
- 멈춤 자동 복구 쪽 변경은 설계 37 같은 날 절에 적었다.
- PC 종료 도구(`tools/claude/shutdown_after_wa.py`): PC를 끄기 전에 MuMu 단말을 먼저 정상 종료한다(`MuMuManager control -v all shutdown`).
- 검증:
  - `tests/test_vm_restart_20261213.py` 7개 통과. 수정 전 코드에서는 5개가 실패한다.
  - 기동·복구 시험 80개 중 1개 실패(`test_one_active_world_arena_does_not_block_other_devices`)는 수정 전에도 실패한다.

## 2026-12-13 15:2x — 접속 순서 '던전 30회'가 마을 포털을 못 눌러 멈춤(칸다소바 보고, 세 계정 공통 · v1.4.22)

- 사용자: "칸다소바는왜또멈췄니"
- 증상:
  - 칸다소바(3번 창)가 14:13, 14:36, 15:11에 `remote_command_timeout`으로 멈췄다. 앞의 두 번은 멈춤 자동 복구가 게임을 다시 켰다(14:23, 14:54).
  - 매번 같은 흐름이었다.
    1. 재로그인 → 접속 순서 시작.
    2. 우편함 확인 못함(6분).
    3. 탐색 실패('레이드 입구 확인 실패').
    4. '던전 30회 준비'에서 마을 포털 탭을 누르기 직전 재확인이 5분 동안 매번 거부됐다(`facility fresh rejected=point_missing route=arena_home_basic before=[389, 372] point=None`).
    5. 시간 초과로 정지.
  - 같은 거부가 12-10에 392번, 12-11에 226번 있었다(모두 3번 창).
- 원인:
  - 마을 판독은 포털을 몸체 그림(`locate_exact_body`·내비게이션 포털 템플릿)으로 [389, 372]에서 찾았다. 진행 중 표식이 없는 빈 포털이다.
  - 그러나 엔진의 누르기 직전 재확인(`engine.py`의 `repeat_navigation`)은 아레나 표식 찾기(`arena.locate_facility`)만 썼고, 빈 포털에서는 None을 돌려준다.
  - 12-09 19:43 훈익 때 같은 문제를 `arena.py` 경로(아레나·활동의 시설 탭)에만 고쳤고(`navigation.locate_facility_body`로 확인), 엔진의 던전 진입 경로에는 빠져 있었다.
  - 오늘 실제 화면으로 확인했다(세 프로필 판독기 모두 같은 결과): 몸체 찾기는 [389, 372], 표식 찾기는 None.
- 같은 날 15:06 겹친 문제:
  - 카톡 '전체 차원아레나 시작'이 들어왔을 때 칸다소바에는 접속 순서의 죽던 티켓(`morning-…-death`, 사용자 요청 아님)이 아직 남아 있었다.
  - 차원아레나 요청은 'initial' 티켓만 정리했다. 그래서 그 티켓이 전투 중 15:11에 만료돼 관리 전체가 멈췄다.
- 수정:
  - `swmanager/engine.py`: 시설 탭 재확인에서 표식 찾기가 못 찾거나 위치가 8px 넘게 다르면, 같은 판독에 쓴 포털 몸체(`navigation.locate_facility_body`, 그다음 `arena.locate_exact_body`)로 다시 확인한다. 처음 위치에서 8px 안일 때만 누른다. 포털이 사라진 새 화면에서는 누르지 않는다.
  - `swmanager/dimension_arena.py`: 차원아레나 요청은 자동 티켓(idle 'initial', 접속 순서 `morning-…`, `home-…`)도 '취소'로 정리한다. 사용자 요청 티켓은 그대로 둔다.
  - `swmanager/morning_routine.py`: 차원아레나 요청이 진행 중이면 접속 순서는 기다린다. 끝나면 던전 단계를 다시 시도한다(최대 3번 규칙 그대로).
- 검증:
  - 오늘 칸다소바 마을 화면을 `tests/data/hunik-village-20261213/village-1000.png`로 넣었다.
  - `tests/test_village_portal_recheck_20261213.py` 6개 통과. 수정 전 코드에서는 3개가 실패한다(포털 탭 거부, 접속 순서 티켓 남음, 접속 순서가 차원아레나 중에 던전 재요청).
  - 관련 시험 147개 중 실패 2개(`test_darena_new_season…draw_confirm`, `test_initial_entry…scaled_clicks`)는 수정 전에도 실패한다.
  - 첫 묶음 실행에서 `test_navigation_ack` 5개가 오류를 냈지만, 단독 실행과 재실행에서는 모두 통과했다(실시간 관리 부하 중 타이밍).
  - 실제 반영: 15:3x 재기동. 실제 진행 확인은 아래에 적는다.
