import math
import time
from datetime import datetime
from zoneinfo import ZoneInfo

STATE_NAMES = {'screen_stalled': '화면 정체 · 진행 확인 필요', 'running': '플레이 중', 'finished': '전투 종료', 'sold': '판매 완료',
               'sell_select': '판매 대상 선택', 'sell_confirm': '판매 확인',
               'restart': '재시작 준비', 'unknown': '화면 확인 중', 'waiting': '연결 대기',
               'loading': '로딩 중', 'charge_method': '번개 충전 경로 선택',
               'shop': '번개 충전 상점', 'purchase_confirm': '번개 구매 확인',
               'purchase_done': '번개 구매 완료', 'energy_required': '번개 부족'}
STATE_NAMES.update({'dungeon_world':'던전 선택 중','dungeon_list':'심연 Hard 확인 중',
                    'dungeon_restart':'30회 편성 확인 중','dungeon_stop_confirm':'현재 전투 완료 후 종료 확인'})
STATE_NAMES.update({'dungeon_home':'메인에서 용던 진입 준비','dungeon_map':'메인 화면으로 복귀 중',
                    'dungeon_return':'열린 화면 닫고 복귀 중','dungeon_promotion':'게임 안내 닫는 중'})
STATE_NAMES.update({'arena_rivals':'아레나 최상단 라이벌 확인','arena_lobby':'아레나 라이벌 진입',
                    'arena_battle':'아레나 전투 중',
                    'arena_choice':'일반 아레나 선택','arena_preparation':'아레나 기존 편성 확인',
                    'arena_battle_off':'아레나 자동전투 켜기','arena_victory':'아레나 승리 보상',
                    'arena_rival_result':'아레나 라이벌 결과(다음 라이벌/그만하기)','arena_rival_popup':'아레나 다음 라이벌 선택','arena_rival_confirm':'아레나 라이벌 전투 확인(덱 유지)',
                    'arena_notice':'아레나 장비 안내 확인','arena_offer0':'게임 광고 닫기','arena_offer1':'게임 광고 닫기'})
STATE_NAMES.update({'tower_choice':'시험의탑 선택','tower_map':'시험의탑 층 확인',
                    'tower_modes':'시험의탑 난이도 선택','tower_preparation':'시험의탑 편성 확인',
                    'tower_battle':'시험의탑 전투 중','tower_result':'시험의탑 승리 확인',
                    'tower_chest':'시험의탑 상자 수령','tower_loot':'시험의탑 보상 확인','tower_summary':'시험의탑 다음 묶음 준비'})
ACTION_NAMES_DUNGEON={'stop_battle':'현재 판 완료 후 종료 요청','confirm_stop_battle':'현재 판 완료 후 종료 예약',
                     'select_dungeon':'던전 선택 열기','open_cairos':'카이로스 던전 열기',
                     'choose_giant':'거인의 던전 선택','choose_dragon':'용의 던전 선택','choose_death':'죽음의 던전 선택',
                     'choose_steel':'강철의 던전 선택','choose_punisher':'심판의 던전 선택',
                     'dungeon_scroll_list_down':'던전 이름 찾는 중','dungeon_scroll_list_up':'던전 이름 찾는 중',
                     'dungeon_scroll_stage_down':'12층 심연 Hard 찾는 중',
                     'choose_hard':'심연 Hard 선택','set_repeat_30':'30회 연속전투 설정'}
ACTION_NAMES = {'open_sell': '선택판매 열기', 'sell': '선택 룬 판매', 'confirm_sell': '판매 확정',
                'cancel_sell': '선택판매 닫기', 'restart': '같은 던전 다시하기', 'start': '30회 전투 시작',
                'open_charge': '번개 충전 열기', 'open_remote_charge': '카톡 요청 · 번개 충전 열기', 'charge_shop': '충전 상점 열기',
                'select_product': '번개 300 선택 · 90 크리스탈', 'confirm_purchase': '번개 구매 확정',
                'close_purchase': '구매 완료 확인', 'close_shop': '상점 닫고 던전 복귀',
                'cancel_purchase': '구매 취소'}
ACTION_NAMES.update({'tower_open_completed_dungeon':'완료된 백그라운드 던전 열기','arena_cancel_preparation':'아레나 준비 취소'})
ACTION_NAMES.update({'tower_start_boundary':'10층 경계 전투 시작','tower_enable_auto':'시탑 자동전투 재생 켜기','tower_close_reward_info':'시탑 보상 설명 닫기'})
ACTION_NAMES.update(ACTION_NAMES_DUNGEON)
ACTION_NAMES.update({'tower_fold_dungeon':'연속전투 화면 접고 시험의탑 이동',
                     'tower_open_world':'시험의탑으로 이동할 지도 열기','tower_open_trial':'지도에서 시험의탑 열기',
                     'tower_choose_trial':'시험의탑 선택','tower_open_modes':'시험의탑 난이도 열기',
                     'tower_choose_normal':'노말 선택','tower_choose_hard':'하드 선택',
                     'tower_select_floor':'진행할 층 선택','tower_start_batch':'10층 묶음 자동진행 시작',
                     'tower_collect_result':'시험의탑 승리 보상 확인','tower_open_chest':'시험의탑 상자 열기',
                     'tower_confirm_loot':'시험의탑 보상 목록 확인','tower_next_floor':'다음 10층 묶음 준비',
                     'tower_finish_mode':'100층 보상 정리','tower_close_map':'시험의탑 지도 닫고 던전 복귀',
                     'tower_cancel_preparation':'시험의탑 준비 화면 닫기','tower_close_dungeon':'던전 결과 화면 접기',
                     'tower_notice_today':'오늘 하루 장비 안내 숨기기','tower_notice_close':'장비 안내 닫기'})
ACTION_NAMES.update({'arena_peek':'던전 창 접고 날개 확인','arena_world':'전투 지도 열기',
                     'arena_deselect':'메인 전투 메뉴 복원','arena_building':'아레나 입장 열기',
                     'arena_choose':'일반 아레나 입장','arena_rivals':'라이벌 목록 열기',
                     'arena_challenge':'최상단 라이벌 대전 신청','arena_start':'기존 몬스터로 아레나 시작',
                     'arena_auto':'아레나 자동전투 켜기','arena_reward':'아레나 승리 보상 받기',
                     'arena_close_rivals':'라이벌 목록 닫기','arena_back':'아레나에서 메인 복귀',
                     'arena_notice_today':'오늘 하루 장비 안내 숨기기','arena_notice_close':'장비 안내 닫기'})
ACTION_NAMES.update({'select_battle_facility':'전투지원센터 선택','open_repeat':'연속전투 메뉴 열기',
                     'close_energy_notice':'에너지 부족 안내 닫고 복귀',
                     'close_repeat_world':'연속전투 선택 창 닫고 메인 복귀',
                     'open_active_battle':'기존 연속전투 창 복귀','return_home_map':'지도에서 메인 복귀',
                     'close_map_list':'일반 던전 목록 닫기','cancel_preparation':'준비 화면 취소 후 복귀',
                     'close_magic_shop':'마법 상점 닫고 복귀','close_promotion':'게임 안내 닫기'})
REASONS = {
    'game_identity_switch':'게임 계정 변경 감지(마을 닉네임) · 그 계정 기록으로 관리자 재기동',
    'game_identity_loop':'게임 계정 전환이 10분 안에 반복됨 · 닉네임 확인 필요',
    'identity_rotation':'3번 게임 계정 교대(설계 40) · 그 계정 기록으로 관리자 재기동',
    'daily_missions_unverified':'데일리 미션 보상 화면 확인 필요 · 보상 보존',
    'startup_timeout':'게임 시작이 지연되어 화면 확인이 필요합니다',
    'startup_route_unverified':'시작 화면이 바뀌지 않아 재시도를 멈췄습니다',
    'startup_during_unresolved_operation':'이전 거래 결과 확인 후 게임 접속을 재개합니다',
    'tower_battle_failed':'시험의탑 전투 실패 · 편성과 장비 확인 필요',
    'repeat_battle_defeated':'연속전투 패배 종료 · 편성 확인 후 직접 재시작 필요',
    'tower_batch_timeout':'시험의탑 10층 진행 시간 초과 · 상태 확인 필요',
    'tower_start_unverified':'시험의탑 시작 결과 미확인 · 중복 시작 차단',
    'tower_progress_unverified':'시험의탑 다음 층 확인 필요',
    'tower_unknown_screen':'시험의탑 미등록 화면 · 입력 중단',
    'tower_reward_unverified':'시험의탑 보상 전환 미확인 · 반복 입력 중단',
    'tower_preparation_unverified':'시험의탑 층수 또는 5마리 편성 확인 필요',
    'tower_result_unverified':'시험의탑 승리 모드·층수 확인 필요 · 보상 화면 보존',
    'tower_untracked_battle':'시험의탑 진행 문맥 확인 필요',
    'unsettled_rewards_require_review':'정리할 보상을 보존했습니다 · 결과 화면 확인 필요',
    'home_menu_recovery_failed':'메인 메뉴 복귀를 확인하지 못했습니다 · 반복 입력 중단',
    'arena_auto_enable_failed':'아레나 자동전투 켜기를 확인하지 못했습니다 · 입력 중단',
    'arena_reward_unverified':'아레나 보상 화면 전환 확인 필요 · 입력 중단',
    'dungeon_selection_required': '던전 변경 버튼에서 거던·용던·죽던을 선택해 주세요',
    'dungeon_hard_locked': '선택한 던전 심연 Hard가 잠겨 있습니다 · 해금 후 변경 재요청',
    'dungeon_target_unverified': '선택한 던전과 심연 Hard를 확인하지 못했습니다 · 시작 차단',
    'repeat_facility_not_found': '마을에서 연속전투 시설을 찾지 못했습니다 · 월드맵 입장은 단일 전투라 중단',
    'dungeon_change_interrupted': '중단된 던전 변경 · 변경을 다시 요청해 주세요',
    'crystal_recharge_blocked': '이전 크리스탈 부족 · 잔액 재확인 대기 · 전투 유지',
    'ameria_complete': '용던 연속전투 완료',
    'dungeon_repeat_energy_wait': '번개가 부족합니다 · 회복 후 던전 30회를 다시 요청해 주세요',
    'world_arena_dungeon_service_unverified': '완료된 던전 정산 화면 확인 필요 · 월드아레나 매칭 보류',
    'screen_stalled': '전투 화면이 60초간 동일 · MuMu 상태 확인 필요',
    'windows_other_app_active': '다른 프로그램 사용 중','unknown_screen_persisted': '화면 인식 재확인 중 · 게임 전투 중단을 뜻하지 않음',
           'adb_disconnected': 'MuMu 연결 대기 · 1분마다 자동 재연결',
           'macro_test': '매크로 검사 감지 · 해당 계정 정지 · 직접 확인 필요',
           'macro_test_suspected': '매크로 검사 의심 · 구매 뒤 새 화면 · 해당 계정 정지',
           'rune_inventory_full': '룬 인벤토리 가득 참 · 룬 정리 필요',
           'energy_recharge_setup_required': '에너지 부족 · 일반 자동 충전 설정 확인',
           'channel_repeat_insufficient_crystals': '요청 던전 충전 대기 · 크리스탈 200개 미만',
           'transition_timeout': '다음 화면으로 이동하지 못했습니다',
           'navigation_input_unacknowledged': '메뉴 입력 3회 후에도 화면이 바뀌지 않았습니다 · MuMu 응답 확인 필요',
           'Missing numeric evidence: energy': '번개 숫자 다시 확인 필요',
           'Missing numeric evidence: balance': '크리스탈 숫자 다시 확인 필요',
           'Insufficient crystals': '크리스탈 부족 · 번개 충전 중단',
           'user_pause': '사용자가 일시정지했습니다', 'global_emergency_stop': '전체 긴급정지',
           'unresolved_operation_after_restart': '이전 작업 결과를 확인하고 있습니다'}
REASONS.update({
    'world_boss_purchase_unverified':'월드보스 충전 결과 확인 필요 · 재구매하지 않음',
    'world_boss_transition_unverified':'월드보스 화면 이동 확인 필요',
    'world_boss_count_unverified':'월드보스 횟수·선택 수량 확인 필요',
    'world_boss_start_unverified':'월드보스 전투 시작 확인 필요 · 중복 시작하지 않음',
    'world_boss_screen_unverified':'월드보스 화면 확인 필요',
    'windows_window_missing': 'MuMu 창을 찾을 수 없습니다 · 창 연결 확인 필요',
    'windows_window_minimized': 'MuMu 창이 최소화되어 있습니다',
    'windows_window_ambiguous': '같은 창 이름이 여러 개입니다 · 계정 연결 확인 필요',
    'windows_account_collision': '서로 다른 계정이 같은 창에 연결되어 입력을 차단했습니다',
    'windows_focus_denied': 'MuMu 창 활성화 실패 · 다른 창 또는 권한 상태 확인 필요',
    'windows_focus_changed': '입력 직전 다른 창으로 바뀌어 클릭을 중단했습니다',
    'windows_geometry_changed': '창 위치·크기가 바뀌어 다시 확인합니다',
    'windows_window_obscured': 'MuMu 화면이 다른 창에 가려져 있습니다',
    'windows_user_active': '사용자 키보드·마우스 입력 감지 · 자동 입력 대기',
    'windows_viewport_offscreen': '게임 화면이 모니터 영역 밖에 있습니다',
    'windows_viewport_too_small': '게임 화면이 너무 작습니다 · 창 크기를 늘려 주세요',
    'windows_viewport_unverified': 'Windows 게임 영역·좌표 검수가 필요합니다',
    'windows_frame_expired': '입력 근거 화면이 오래되어 클릭을 중단했습니다',
    'windows_click_uncertain': '마우스 입력 결과 확인 필요 · 같은 클릭을 반복하지 않습니다',
    'windows_emergency_stop': 'F8 또는 관리자 긴급정지 · 입력 중단',
    'windows_legacy_manager_running': '운영 버전 실행 중 · Windows 버전 실제 입력 차단',
})

def interval_minutes(value):
    if isinstance(value, bool):
        raise ValueError('보고 주기는 1~1440 사이의 정수(분)로 입력해 주세요.')
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = float('nan')
    if not math.isfinite(number) or not number.is_integer() or not 1 <= number <= 1440:
        raise ValueError('보고 주기는 1~1440 사이의 정수(분)로 입력해 주세요.')
    return int(number)

REASONS.update({'activity_home_timeout':'메인 복귀 시간 초과 · 입력 중단','activity_unknown_screen':'메인 복귀 중 미확인 화면 · 입력 중단','activity_route_unverified':'메인 복귀 경로 전환 미확인 · 반복 입력 중단','tower_background_setup_failed':'백그라운드 용던 새 시작 실패 · 상태 재확인 필요','tower_background_open_unverified':'완료된 던전 열기 결과 미확인','tower_background_return_unverified':'던전 정산 후 시탑 복귀 미확인'})
REASONS.update({'tower_retry_unverified':'시탑 재도전 화면 전환 미확인 · 반복 입력 중단','tower_pause_resume_unverified':'시탑 PAUSE 해제 결과 미확인'})
REASONS['tower_retry_controls_unverified']='시탑 패배 후 재도전 버튼 확인 대기'
REASONS['tower_ready_unverified']='시탑 지도에서 READY 층을 못 읽음 · 입력 중단'
REASONS['village_shop_crystal_changed']='상점 구매 중 크리스탈 감소 · 확인 필요(설계 44)'
REASONS['daily_summon_return_unverified']='미션 소환 뒤 마을 전투 시설을 못 찾음 · 화면 확인 필요(설계 44 C)'
REASONS.update({'dimension_target_unverified':'차원 지역·5단계 확인 필요',
                'dimension_screen_unverified':'차원 화면 확인 대기 · 입력 중단',
                'dimension_transition_unverified':'차원 화면 전환 미확인 · 반복 입력 중단',
                'dimension_scroll_unavailable':'차원 목록 스크롤 지원 확인 필요'})
ACTION_NAMES.update({'dimension_choose_region':'차원 지역 선택','dimension_choose_guardian':'고대 가디언 선택',
                     'dimension_choose_five':'최고 난이도 5단계 선택','dimension_start':'차원 30회 전투 시작',
                     'dimension_retry':'같은 편성 재도전','dimension_again':'차원 30회 재시작',
                     'dimension_select_dungeon':'다음 차원 지역으로 이동','dimension_close_shortage':'붉은 에너지 부족 안내 닫기',
                     'dimension_cancel_preparation':'차원 준비 취소 후 보상 정리',
                     'dimension_world_tab':'차원 종료 후 일반 던전 목록 복귀',
                     'dimension_close_result':'차원 선택 화면 닫고 보상 확인'})

def tower_foreground(status):
    t=status.get('tower') or {};state=status.get('state','')
    if state=='dungeon_promotion':return False
    if state=='unknown' and not t.get('inflight'):return False
    return bool((t.get('enabled') or state.startswith('tower_'))
                and not (status.get('activity') or {}).get('enabled')
                and not state.startswith(('arena_','world_arena_','exploration_'))
                and (not state.startswith('dimension_') or t.get('background_dimension')))

def dimension_foreground(status):
    """2026-12-14 15:2x 다에: the red-energy Inferas batch (30 runs) ran under a '번개 회복 대기' card because the yellow
    energy hold was still set. A running dimension batch is the account's current work, not the wait."""
    d=status.get('dimension') or {}
    return bool(d.get('enabled') and not d.get('inspect_only'))


def tower_progress(status):
    t=status.get('tower') or {};state=status.get('state','')
    facts=(status.get('observed_activity') or {}).get('facts') or {}
    floor=facts.get('floor') or facts.get('cleared_floor') or t.get('current_floor')
    prefix=f'{floor}층 ' if type(floor) is int and 1<=floor<=100 else ''
    if state.startswith('tower_defeat') or t.get('retry_pending'):return prefix+'동일 편성 재도전 중'
    if state in {'energy_required','dungeon_energy_notice','charge_method','shop','purchase_confirm','purchase_done'}:return prefix+'번개 충전 중'
    if state in {'tower_result','tower_chest','tower_loot','tower_summary'}:return prefix+'보상 수령 중'
    if state=='tower_preparation':return prefix+'자동진행 준비 중'
    return prefix+'클리어 중'

def tower_activity(status):
    t=status.get('tower') or {}
    observed=status.get('observed_activity') or {};actual=observed.get('state',status.get('state',''))
    facts=observed.get('facts') or {}
    if actual=='dungeon_promotion':return '광고·게임 안내 정리 중'
    if actual.startswith('arena_'):return None
    if actual=='unknown' and not t.get('inflight'):return None
    if actual.startswith('tower_'):
        mode=facts.get('mode') or t.get('verified_mode')
        name={'normal':'노말','hard':'하드'}.get(mode,'난이도 확인 중')
        if actual in {'tower_defeat','tower_defeat_result','tower_defeat_wait'}:
            return f'시험의탑 {name} · 패배 확인 · 동일 편성 재도전'+(' · 관리 중지' if status.get('paused') else '')
        floor=facts.get('cleared_floor') if actual in {'tower_result','tower_chest','tower_summary'} else facts.get('floor')
        if actual=='tower_chest' and facts.get('chest_verified'):
            return f'시험의탑 {name} · 보상 상자 처리 중'+(' · 관리 중지' if status.get('paused') else '')
        if actual=='tower_pause':
            return f'시험의탑 {name} · PAUSE 해제 대기'+(' · 관리 중지' if status.get('paused') else '')
        if actual in {'tower_choice','tower_modes'}:
            label='시험의탑 선택 화면 · 기존 진행 복귀 중' if actual=='tower_choice' else '시험의탑 난이도 선택 중'
            return label+(' · 관리 중지' if status.get('paused') else '')
        if type(floor) is int:
            suffix='층 클리어 · 보상 처리' if actual in {'tower_result','tower_chest','tower_summary'} else '층 진입 대기' if actual=='tower_map' else '층 전투 준비' if actual=='tower_preparation' else '층 진행 중'
            return f'시험의탑 {name} · {floor}{suffix}'+(' · 관리 중지' if status.get('paused') else '')
        if actual=='tower_battle':
            last=t.get('current_floor')
            return f'시험의탑 {name} · 전투 진행 중 · 층수 확인 중'+(f' (마지막 확인 {last}층)' if type(last) is int else '')+(' · 관리 중지' if status.get('paused') else '')
        return f'시험의탑 {name} · 현재 층 판독 중'+(' · 관리 중지' if status.get('paused') else '')
    if actual=='unknown' and t.get('enabled') and t.get('inflight'):
        name={'normal':'노말','hard':'하드'}.get(t.get('verified_mode'),'난이도 확인 중')
        last=t.get('current_floor')
        return f'시험의탑 {name} · 화면 재확인 중'+(f' (마지막 확인 {last}층)' if type(last) is int else '')+(' · 관리 중지' if status.get('paused') else '')
    if not t.get('enabled'):
        state=status.get('state','')
        return STATE_NAMES.get(state,'시험의탑')+' · 관리 대기' if state.startswith('tower_') else None
    name='하드' if t.get('mode')=='hard' else '노말'
    if t.get('stop_requested'):return f'시험의탑 {name} · 현재 묶음 정산 후 메인 복귀 중'
    if t.get('phase')=='bootstrap':return f'시험의탑 {name} 준비 · 용던 Hard 30회 새로 시작 중'
    if t.get('service'):return f'시험의탑 {name} · 백그라운드 던전 판매·충전·재시작 중'
    if t.get('phase')=='return':return '시험의탑 완료 · 던전 복귀 중'
    if t.get('phase')=='result':
        return f"시험의탑 {name} · {t.get('batch_end')}층 보상 수령 중"+(' · 중단' if status.get('paused') else '')
    if t.get('inflight') and t.get('batch_start') and t.get('batch_end'):
        label=f"시험의탑 {name} · {t['batch_start']}~{t['batch_end']}층 자동진행"
        floor=t.get('current_floor');updated=t.get('updated',0)
        if floor:
            label=f"시험의탑 {name} · {floor}층"+(' 마지막 확인값' if time.time()-updated>60 else ' 진행 중')
        return label+(' · 중단' if status.get('paused') else '')
    floor=t.get('current_floor')
    label=f"시험의탑 {name}"+(f" · {floor}층" if floor else ' 진입 중')
    return label+(' · 중단' if status.get('paused') else '')

def arena_transition_active(status,now=None):
    """Presentation only: retain ordinary Arena context across loading frames."""
    now=time.time() if now is None else now
    if status.get('state') not in {'unknown','waiting','loading'}:return False
    if (status.get('paused') or status.get('user_wait') or status.get('unresolved')
            or status.get('frame_stalled') or not status.get('last_seen')
            or now-status['last_seen']>90):return False
    if status.get('reason') not in (None,'','energy_hold','crystal_recharge_blocked','Insufficient crystals'):return False
    if (status.get('observation_only') or status.get('activity_mode')=='world_arena_only'
            or world_arena_visible(status) or status.get('arena_returning')
            or status.get('arena_phase')=='return'):return False
    if any((status.get(key) or {}).get('enabled') for key in
           ('activity','exploration','dimension_arena','tower')):return False
    # Inferas may keep running behind an explicitly started ordinary Arena
    # fight. A phase alone cannot replace the visible dimension owner.
    if ((status.get('dimension') or {}).get('enabled')
            and not (status.get('arena_inflight') is True and status.get('arena_phase')=='drain')):return False
    facts=(status.get('observed_activity') or {}).get('facts') or {}
    if facts.get('battle_name'):return False
    return status.get('arena_phase') in {'probe','drain'} or status.get('arena_inflight') is True


def arena_refresh_visible(status):
    """Keep a deferred list clock, but never present it as part of a fight."""
    state=status.get('state','')
    if (status.get('arena_inflight') or status.get('arena_opponent_pending')
            or status.get('arena_returning') or status.get('arena_phase')=='return'):return False
    if state in {'arena_preparation','arena_notice','arena_battle','arena_battle_off',
                 'arena_battle_paused','arena_victory','arena_match_result','arena_rival_result','arena_draw_offer',
                 'arena_draw_confirm'}:return False
    return True


def arena_refresh_text(status,now=None):
    """Shared live countdown while awaiting the list, including background work."""
    if not arena_refresh_visible(status):return ''
    r=status.get('arena_refresh') or {};ready=r.get('ready_at')
    if type(ready) not in (int,float):return ''
    now=time.time() if now is None else now
    left=max(0,int(ready-now+.999999))
    count=f"{r.get('count',0)}/{r.get('max',3)}회"
    if not left:return '리스트 갱신 가능 · '+count
    label='갱신 시간 재확인' if r.get('source')=='retry' else '리스트 갱신'
    return f'{label} · {left//60:02}:{left%60:02} 남음 · {count}'

def arena_activity(status):
    if (status.get('activity') or {}).get('enabled'):
        return '현재 작업 정산 · 메인 화면 복귀 중'+(' · 중단' if status.get('paused') else '')
    state=status.get('state','');phase=status.get('arena_phase','')
    if state.startswith('tower_') and tower_activity(status):return tower_activity(status)
    if state in {'arena_choice','arena_world','arena_world_account1'}:label='아레나 진입 중'
    elif state in {'arena_lobby','arena_rivals'}:label='라이벌 선택 중'
    elif state in {'arena_match','arena_refresh_wait','arena_no_wings'}:
        label='대전 상대 찾는 중 (방어 3마리 이하)'
        r=status.get('arena_refresh') or {}
        if r and arena_refresh_visible(status):
            # 2026-11-13 user: show when the next list refresh is possible.
            left=int((r.get('ready_at') or 0)-time.time()+.999)
            label+=f" · 갱신 {r.get('count',0)}/{r.get('max',3)}회 · "+(f'{left}초 후 갱신' if left>0 else '갱신 가능')
    elif state in {'arena_preparation','arena_notice'}:label='아레나 전투 준비 중'
    elif state in {'arena_battle','arena_battle_off'}:label='아레나 전투 중'
    elif state in {'arena_victory','arena_rival_result'}:label='아레나 보상 수령 중'
    elif arena_transition_active(status):label='아레나 진행 중'
    elif phase=='return' or status.get('arena_returning'):label='던전 복귀 중'
    elif phase=='probe':label='날개 확인 중'
    elif phase=='drain':label='아레나 진입 중'
    else:return tower_activity(status)
    return label+(' · 중단' if status.get('paused') else '')

def status_text(status):
    if (status.get('dimension') or {}).get('enabled'):return account_summary(status)['title']
    return arena_activity(status) or STATE_NAMES.get(status.get('state'),'화면 확인 중')

def progress_text(status, now=None):
    if (status.get('dimension') or {}).get('enabled'):return account_summary(status,now)['title']+' · '+account_summary(status,now)['progress']
    activity=arena_activity(status)
    if activity:
        p=status.get('progress') or {}
        if p.get('source')=='building' and (time.time() if now is None else now)-(p.get('updated') or 0)<=60:
            return activity+f" · 던전 {p['count']}/{p['total']}판"
        return activity
    p = status.get('progress', {})
    if p.get('count') is None:
        return '횟수 확인 중'
    stale = (time.time() if now is None else now) - (p.get('updated') or 0) > 60
    return f"{p['count']}/{p['total']}판" + (' · 마지막 확인값' if stale else ' 진행')

def pause_text(data, account=''):
    reason = data.get('reason', '')
    name = data.get('name') or account
    if name.startswith('account') and name[7:].isdigit():
        name = name[7:] + '번 계정'
    if reason=='crystal_recharge_blocked':
        return f'💎 {name} · 이전 크리스탈 부족 기록\n현재 잔액 재확인 대기 · 남은 번개로 전투 유지\n프로그램 시작 시 1회, 번개 부족 시 최대 5분마다 구매 없이 잔액을 재확인합니다.'
    if reason == 'Insufficient crystals':
        facts = (data.get('recognition') or {}).get('facts', {})
        balance = facts.get('balance')
        amount = f'현재 크리스탈 {balance}개 · ' if balance is not None else ''
        threshold=data.get('recharge_min_crystals',90)
        requirement=(f'자동 충전은 구매 전 크리스탈 {threshold:,}개 이상일 때 가능합니다.' if threshold>90 else '충전에 90개가 필요합니다.')
        return f'💎 {name} · 크리스탈 부족\n{amount}{requirement}\n자동 충전은 차단하고 남은 번개로 전투를 유지합니다. 화면은 1분마다 확인합니다.'
    descriptions = {
        'adb_disconnected': 'MuMu 화면에 연결되지 않습니다.\n1분마다 자동 재연결합니다.',
        'unresolved_operation_after_restart': '이전 구매 결과를 확인 중입니다.\n결과가 확인되면 자동으로 재개합니다.',
        'unknown_screen_persisted': '현재 화면을 확인하지 못했습니다.\n정상 화면이 확인되면 자동 재개합니다.',
        'transition_timeout': '화면 이동을 확인 중입니다.\n정상 화면이 확인되면 자동 재개합니다.',
        'loading_timeout': '로딩 화면을 다시 확인 중입니다.',
        'user_pause': 'PC에서 일시정지한 상태입니다.',
        'swc_exhausted': 'SWC 스페셜배틀 오늘 20판을 모두 진행했습니다.\n메인 화면으로 돌아와 노란 번개·아레나 날개·붉은 번개 관리를 이어갑니다.',
        'challenge_exhausted': '챌린지 오늘 도전 횟수를 모두 사용했습니다.\n메인 화면으로 돌아와 노란 번개·아레나 날개·붉은 번개 관리를 이어갑니다.',
        'rune_inventory_full': '룬 인벤토리가 가득 차서 연속 전투가 끝났습니다.\n룬을 정리한 뒤 다시하기를 누르면 자동으로 이어갑니다.',
        'global_emergency_stop': '전체 긴급정지한 상태입니다.',
    }
    detail = descriptions.get(reason, REASONS.get(reason, '화면 확인이 필요합니다. PC 관리자에서 확인해 주세요.'))
    return f'⚠ {name} · 자동 관리 대기\n{detail}\n게임의 전투 정지를 뜻하지 않습니다.'

def age_text(stamp, now=None):
    if not stamp:return '확인 전'
    age=max(0,(time.time() if now is None else now)-stamp)
    if age<60:return '방금'
    if age<3600:return f'{int(age//60)}분 전'
    return f'{int(age//3600)}시간 전'


def resource_chips(status, now=None):
    """Dashboard chips (2026-11-11 user: short, and always show 아메리아 · 크리).

    Returns [(key, label, value, stale)]. Stale values keep their last reading
    with its age instead of disappearing.
    """
    now=time.time() if now is None else now;s=status;chips=[]
    def add(key,label,value,stamp,ttl,unit=''):
        if value is None:
            # 2026-11-11 user: '-' looked like a value next to a real '0'.
            chips.append((key,label,'확인 전',True));return
        text=(f'{value:,}' if type(value) is int else str(value))+unit
        stale=not stamp or now-stamp>ttl
        if stale and stamp:text+=f' ({age_text(stamp,now)})'
        chips.append((key,label,text,stale))
    if world_arena_visible(s):
        wa=s.get('world_arena') or {}
        score=daily_rta_score(wa,now)
        remaining=wa.get('remaining');source=wa.get('wing_observation') or {}
        today=datetime.fromtimestamp(now,ZoneInfo('Asia/Seoul')).date().isoformat()
        if source.get('day') and source['day']!=today:remaining=None
        add('rta','월드아레나',f"{remaining if remaining is not None else '-'}/30",now,60)
        chips.append(('score','오늘',f"{score.get('wins',0)}승 {score.get('losses',0)}패",False))
    else:
        energy=s.get('energy')
        if energy is not None or not (s.get('dimension') or {}).get('enabled'):
            add('energy','번개',int(energy) if str(energy).isdecimal() else energy,
                s.get('energy_updated') or s.get('last_seen'),60)
        red=s.get('red_energy');red_at=s.get('red_energy_updated')
        if red is None and (s.get('dimension') or {}).get('enabled'):
            red=s['dimension'].get('red_energy');red_at=s['dimension'].get('energy_updated')
        add('red','붉은',red,red_at,600)
    add('wings','날개',s.get('wings'),s.get('wings_updated'),600,'개')
    # 2026-11-11 user: '177시간 전 0', '다 썼는데 149'. The counter is only
    # visible on the 용던 하드 repeat screens, so an old reading is not the
    # current balance. Show it only while it was read within the last hour.
    # 2026-11-13 user: the blessing resets at 00:00 (KST), so any reading taken
    # since today's midnight IS the balance (e.g. 400 read at 07:00).
    count=s.get('ameria_remaining');stamp=s.get('ameria_updated')
    fresh=type(count) is int and 0<=count<=500 and stamp and stamp>=kst_midnight(now)
    if fresh:chips.append(('ameria','아메리아',f'{count:,}',False))
    else:add('ameria','아메리아',None,stamp,600)
    add('crystal','크리',s.get('crystal_balance'),s.get('crystal_updated'),1800)
    chips.append(exploration_chip(s.get('exploration_timer') or {},now))
    return chips


def exploration_chip(info,now):
    """2026-11-12 user: exploration (Chaos Beast 5, 8 h) remaining time.

    The game's timer stops while a repeat battle runs, so the stored remaining
    seconds are only counted down outside repeat battles (exploration.py).
    """
    remaining=info.get('remaining')
    if info.get('complete'):return ('exploration','탐색','완료',False)
    if info.get('running') and type(remaining) in (int,float):
        if remaining<=0:return ('exploration','탐색','완료 확인 중',False)
        left=int(remaining)
        text=f'{left//3600}:{left%3600//60:02d}'+(' 정지' if info.get('repeat') else ' 남음')
        stale=now-info.get('read_at',now)>7200
        return ('exploration','탐색',text,stale)
    if info.get('running'):return ('exploration','탐색','진행 중',False)
    return ('exploration','탐색','확인 전',True)

def kst_midnight(now=None):
    now = time.time() if now is None else now
    day = datetime.fromtimestamp(now, ZoneInfo('Asia/Seoul'))
    return day.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def ameria_balance_text(status, now=None):
    count = status.get('ameria_remaining')
    if type(count) is not int or not 0 <= count <= 500:
        return '아메리아 축복 미확인'
    stamp = status.get('ameria_updated')
    if not stamp or stamp < kst_midnight(now):
        return '아메리아 축복 00시 초기화 후 미확인'
    return f'아메리아 축복 {count}개 (마지막 확인 {age_text(status.get("ameria_updated"), now)})'


def simple_reason(status):
    if status.get('reason')=='external_battle_complete':return '별도로 선택한 전투가 끝났어요 · 다음 전투를 선택해 주세요'
    reason=status.get('reason','')
    if status.get('unresolved'):return '구매·판매 결과 확인이 필요해요'
    if status.get('user_wait'):return 'PC 사용이 끝나면 자동으로 이어집니다'
    if reason in {'user_pause','remote_pause'}:return '사용자가 관리를 일시정지했어요'
    if reason in {'global_emergency_stop','windows_emergency_stop','emergency_stop'}:return '긴급정지 상태예요 · PC에서 확인해 주세요'
    if reason in {'Insufficient crystals','crystal_recharge_blocked'}:
        if not status.get('paused') and (status.get('arena_phase') in {'probe','drain'} or status.get('state','').startswith('arena_')):return ''
        if status.get('paused') and reason=='Insufficient crystals':
            return '일반 번개·충전 크리스탈 부족 · 번개 회복 또는 날개 5개 이상 확인 시 자동 재개'
        return '크리스탈 부족 · 자동 충전은 중단하고 남은 자원으로 진행해요'
    if reason.startswith('Missing numeric evidence:'):return '충전에 필요한 숫자를 다시 확인 중이에요'
    if reason in {'arena_cycle_timeout','tower_batch_timeout','arena_navigation_unverified'}:return '진행이 오래 멈춰 화면 확인이 필요해요'
    if reason=='remote_command_timeout':return '요청한 작업이 시간 안에 끝나지 않아 관리를 멈췄어요'
    if reason.startswith(('windows_window','windows_focus','adb_')):return '게임 창을 확인하거나 연결을 복구하는 중이에요'
    if reason.startswith(('worker_error','input_outcome','sale_result')):return '작업 결과 확인이 필요해 자동 입력을 멈췄어요'
    if status.get('paused'):return '화면을 읽지 못해 자동 관리를 멈췄어요'
    if status.get('frame_stalled'):return '화면 변화가 없어 진행을 다시 확인 중이에요'
    return ''


def world_arena_visible(s):
    wa=s.get('world_arena') or {}
    if ((s.get('activity') or {}).get('enabled') and not wa.get('enabled')
            and not wa.get('start_requested') and s.get('activity_mode')!='world_arena_only'):
        return False
    return (s.get('activity_mode')=='world_arena_only'
        or s.get('state','').startswith('world_arena_') or wa.get('enabled') or wa.get('start_requested')
        or ((s.get('observation_only') or
             (s.get('paused') and s.get('reason','').startswith('world_arena_')))
            and wa.get('phase')=='halted'))

def daily_rta_score(task, now):
    today = datetime.fromtimestamp(now, ZoneInfo('Asia/Seoul')).date().isoformat()
    return (task.get('summary') or {}) if task.get('day') in (None, today) else {}


def account_summary(status, now=None):
    """One mobile presentation shared by text, image and account menus."""
    now=time.time() if now is None else now
    s=status;state=s.get('state','unknown');p=s.get('progress') or {};t=s.get('tower') or {}
    observed=s.get('observed_activity') or {};facts=observed.get('facts') or {}
    name=str(s.get('summoner_name') or '').strip() or s.get('name') or s.get('id','계정')
    if name.startswith('account') and name[7:].isdigit():name=name[7:]+'번 계정'
    stale=not s.get('last_seen') or now-s['last_seen']>90 or s.get('frame_stalled',False)
    badge='관리 멈춤' if s.get('paused') else '입력 대기' if s.get('user_wait') else '갱신 지연' if stale else '자동 진행'
    if s.get('paused') and s.get('reason')=='Insufficient crystals':badge='자원 회복 대기'
    progress='';bar=None
    pending=s.get('dungeon_change_pending')
    dungeon={'dragon':'용던','giant':'거던','death':'죽던','steel':'강철던전 12층','punisher':'심판던전 12층','raid':'레이드'}.get(pending or s.get('dungeon'),'던전')
    arena_return_dungeon = ('용던' if s.get('arena_returning') else
                            '레이드' if s.get('dungeon') == 'raid' else dungeon)
    exploration=s.get('exploration') or {}
    if (s.get('challenge') or {}).get('enabled'):
        ch=s['challenge']
        if ch.get('mode')=='swc':
            # 2026-11-20: SWC Special Battle has its own records (never challenge's).
            title='월드아레나 · SWC 스페셜배틀'
            progress=(f"오늘 {ch.get('today_played',0)}/20판 · {ch.get('today_wins',0)}승 {ch.get('today_losses',0)}패"
                      f" · 누적 {ch.get('played',0)}판 {ch.get('wins',0)}승 {ch.get('losses',0)}패")
            badge='SWC 진행'
        else:
            title='월드아레나 · 챌린지'
            progress=f"누적 {ch.get('played',0)}판 · {ch.get('wins',0)}승 {ch.get('losses',0)}패"
            badge='연속 진행'
    elif state=='dungeon_promotion':
        title='광고·게임 안내';progress='광고 닫는 중'
    elif ((s.get('daily_startup') or {}).get('phase')=='ready_paused' and s.get('paused')
          and not (s.get('world_boss') or {}).get('enabled')):
        # 2026-11-19: only while the account is really paused; a resumed account
        # shows its actual work (crystals stay blocked by the crystal policy).
        title='접속 준비 완료';progress='메인화면 · 자동 관리 정지 유지'
    elif (s.get('daily_startup') or {}).get('login_only') and (s.get('daily_startup') or {}).get('phase') in {'vm_starting','android_wait','game_starting','game_wait'}:
        title='접속 준비 중';progress=(s.get('daily_startup') or {}).get('detail','게임 접속 중')+(' · 관리 정지 유지' if s.get('paused') else ' · 접속 후 기존 관리 재개')
    elif (s.get('daily_startup') or {}).get('phase') in {'vm_starting','android_wait','game_starting'} and not s.get('paused'):
        title='아침 자동 시작';progress=(s.get('daily_startup') or {}).get('detail','시작 준비 중')
    elif (s.get('world_boss') or {}).get('enabled'):
        boss=s['world_boss'];title='월드보스'
        progress=f"오늘 {boss.get('played',0)}/3회 · "+{'entry':'입장 중','prepare':'몬스터 자동배치',
            'battle':'전투 진행 중','charge':'번개100 충전 · 크리스탈30','close_shop':'충전 확인 완료',
            'reward':'보상 수령 중','return':'메인 복귀 중'}.get(boss.get('phase'),'진행 확인 중')
        bar=min(1,boss.get('played',0)/3)
    elif world_arena_visible(s):
        title='월드아레나 · 랭킹전'
        wa=s.get('world_arena') or {};score=daily_rta_score(wa,now)
        progress=f"오늘 {score.get('played',0)}/30판 · {score.get('wins',0)}승 {score.get('losses',0)}패 {score.get('draws',0)}무"
        bar=min(1,score.get('played',0)/30)
    elif state.startswith('startup_'):
        title='게임 실행 중'
        progress={'startup_download':'업데이트 데이터 다운로드 확인','startup_notice':'시작 공지 정리',
                  'startup_mail':'접속 우편함 닫는 중','startup_title':'게임 접속 중','startup_loading':'게임 데이터 로딩 중'}.get(state,'시작 화면 확인')
    elif ((s.get('rune_inventory_hold') or {}).get('enabled')
          and (s.get('rune_inventory_hold') or {}).get('phase')=='checking'
          and state in {'dungeon_home','dungeon_map','dungeon_world','dungeon_list','dungeon_restart','restart'}
          and not s.get('arena_phase') and not exploration.get('enabled')):
        title='룬 공간 재확인';progress='기존 전투·재개 기준으로 확인 중'
    elif ((s.get('rune_inventory_hold') or {}).get('enabled')
          and state=='dungeon_home' and not s.get('arena_phase') and not exploration.get('enabled')):
        title='룬 공간 대기';progress='아레나·탐색 관리 중'
    elif ((s.get('rune_inventory_hold') or {}).get('enabled')
          and state in {'finished','sold','sell_select','sell_confirm','sale_warning'}):
        title='룬 보상 정리';progress='선택판매·메인 복귀 중'
    elif arena_transition_active(s,now):
        title='아레나';progress='아레나 진행 중'
    elif tower_foreground(s):
        mode=facts.get('mode') or t.get('verified_mode') or t.get('mode')
        title='시험의탑 '+{'normal':'노말','hard':'하드'}.get(mode,'난이도 확인 중')
        progress=tower_progress(s)
    elif facts.get('battle_name'):
        title=facts['battle_name']
        progress=(f"{p['count']} / {p['total']}회" if p.get('count') is not None and p.get('total') else '전투 진행 확인 중')
        if p.get('count') is not None and p.get('total') and not stale:bar=p['count']/p['total']
    elif state.startswith('exploration_') or (exploration.get('enabled') and state in {'dungeon_home','shop','charge_method','purchase_done','unknown'}):
        title={'chaos5':'탐색전투 · 혼돈의 마수 5단계','kairos_dragon8':'탐색전투 · 카이로스 용의 던전'}.get(exploration.get('target'),'탐색전투')
        if pending: title+=' · '+dungeon+' 대기'
        progress=('마을로 복귀 중' if exploration.get('phase')=='exit' else
                  '8시간 탐색 중' if exploration.get('running') else
                  {'exploration_result_closed':'탐색 보상 수령',
                   'exploration_loot':'탐색 룬 확인','exploration_loot_sold':'룬 판매 확인',
                   'exploration_selection':'탐색 룬 판매','exploration_sale_confirm':'탐색 룬 판매',
                   'exploration_result_open':'8시간 재시작 준비',
                   'exploration_preparation':'8시간 전투 준비',
                   'exploration_charge':'탐색 충전 준비','exploration_shop':'번개 500 충전',
                   'exploration_purchase':'150 크리스탈 구매'}.get(state,'탐색 보상 확인'))
    elif (s.get('activity') or {}).get('enabled'):
        title='작업 마무리 · 마을 복귀'
    elif (s.get('dimension') or {}).get('enabled') or state.startswith('dimension_'):
        from .dimension import REGIONS
        d=s.get('dimension') or {};regions=d.get('regions') or []
        key=regions[min(d.get('index',0),len(regions)-1)] if regions else facts.get('region')
        title='차원 '+REGIONS.get(key,('지역 확인 중',''))[0]+' · 고대 가디언 5단계'
        # A batch left to the game (World Arena / a user dungeon choice) keeps its
        # last saved count; the screen's own counter is the current one.
        count=d.get('count') if d.get('enabled') else facts.get('count',d.get('count'));phase=d.get('phase')
        progress=('룬 판매 후 용던·아레나 복귀' if phase in {'energy_wait','exit_sale'} else
                  '차원 모드 종료 · 용던 복귀 중' if phase=='exit_route' else
                  '드롭 세트 정보 확인 중' if d.get('inspect_only') else
                  '30회 완료' if phase=='complete' and d.get('completed') else
                  '같은 편성 재도전' if phase=='retry' else
                  f'{count} / 30회' if type(count) is int else '30회 전투 준비')
        if type(count) is int:bar=count/30
        if d.get('inspect_only'):
            title='차원홀 드롭 정보 수집 · 전투 없음'
            progress=f"{min(d.get('index',0)+1,len(regions))} / {len(regions)}개 지역 · "+REGIONS.get(key,('지역 확인 중',''))[0]
            bar=None;badge='정보 수집 중' if not s.get('paused') and not s.get('user_wait') else badge
    elif (s.get('dimension_arena') or {}).get('enabled') or state.startswith('darena_'):
        da=s.get('dimension_arena') or {}
        title='차원 아레나 전투 중' if state in {'darena_battle','darena_prep'} else '차원 아레나 날개 소모 중'
        progress=f"{da.get('fought',0)}판 {da.get('wins',0)}승" + (f" · 날개 {da['wings']}/30" if type(da.get('wings')) is int else '')
    elif state.startswith('arena_') or s.get('arena_phase') or s.get('arena_returning') or s.get('arena_inflight'):
        title=((arena_return_dungeon + ('로 복귀 중' if arena_return_dungeon == '레이드' else '으로 복귀 중')) if s.get('arena_phase')=='return' or s.get('arena_returning') else
               '아레나 전투 중' if state in {'arena_battle','arena_battle_off'} else
               '아레나 보상 수령' if state in {'arena_victory','arena_rival_result'} else
               '아레나 날개 확인' if s.get('arena_phase')=='probe' else
               '아레나 날개 소모 중' if s.get('arena_phase')=='drain' else '아레나 입장 준비')
        if state in {'arena_match','arena_refresh_wait'}:
            progress='대전 상대 찾는 중'
        elif arena_transition_active(s,now):
            title='아레나';progress='아레나 진행 중'
        elif p.get('source')=='building' and now-(p.get('updated') or 0)<=60:
            progress=f"백그라운드 던전 {p['count']} / {p['total']}회"
    elif state.startswith('tower_') or t.get('enabled'):
        mode=facts.get('mode') or t.get('verified_mode') or t.get('mode')
        title='시탑 '+{'normal':'노말','hard':'하드'}.get(mode,'난이도 확인 중')
        floor=facts.get('floor');cleared=facts.get('cleared_floor')
        if t.get('phase')=='return':title='시탑 완료 · 용던 복귀'
        elif state in {'tower_result','tower_chest','tower_loot','tower_summary'}:progress='보상 수령 중'
        elif state.startswith('tower_defeat'):progress='같은 덱으로 재도전'
        elif type(floor) is int:progress=f'{floor}층 '+('전투 준비' if state=='tower_preparation' else '전투 중')
        elif type(t.get('current_floor')) is int:progress=f"최근 {t['current_floor']}층"
        if type(cleared) is int:progress=f'{cleared}층 보상 수령'
    else:
        title=('던전 · 종류 확인 중' if state in {'running','finished','sold'} else '레이드 · 5단계') if (pending or s.get('dungeon'))=='raid' else dungeon+' · 심연 하드' if pending or s.get('dungeon') else '던전'
        if state in {'sell_select','sell_confirm','sold'}:progress='룬 판매 중'
        elif state in {'charge_method','shop','purchase_confirm','purchase_done','energy_required'}:progress='번개 충전 중'
        elif state=='dungeon_home' and p.get('source')=='building' and p.get('count') is not None and now-(p.get('updated') or 0)<=60:
            progress=f'{p["count"]} / {p["total"]}회 · 건물 표시'
            if not s.get('paused') and not stale:bar=max(0,min(1,p['count']/p['total']))
        elif state in {'dungeon_promotion','dungeon_return'}:progress='열린 화면 닫는 중'
        elif state in {'dungeon_home','dungeon_map','dungeon_world','dungeon_list','dungeon_restart','restart'}:progress='던전 30회 입장 준비'
        elif p.get('count') is not None and p.get('total'):
            count,total=p['count'],p['total'];recent=not stale and now-(p.get('updated') or 0)<=60 and not s.get('paused')
            progress=f'{count} / {total}회' if recent else f'최근 {count}/{total}회 · {age_text(p.get("updated"),now)}'
            if recent:bar=max(0,min(1,count/total))
        else:progress='현재 화면 확인 중'
        if s.get('paused') and s.get('reason')=='Insufficient crystals':
            title='일반 던전 자원 대기';progress='사냥 대기 · 날개 5개 이상이면 아레나 진행'
    if (s.get('dungeon_energy_wait') and not s.get('paused') and not tower_foreground(s) and not dimension_foreground(s)
            and not (s.get('world_boss') or {}).get('enabled')):
        progress = '번개 회복 대기 · 확인되면 던전 30회 시작'
        badge, bar = '대기', None
    if (s.get('energy_hold') and not (s.get('rune_inventory_hold') or {}).get('enabled') and not s.get('paused') and not s.get('arena_phase')
            and not state.startswith('arena_') and not world_arena_visible(s) and not tower_foreground(s)
            and not dimension_foreground(s) and not (s.get('world_boss') or {}).get('enabled')):
        from .arena import ENERGY_HOLD_RESUME
        title=dungeon+' · 심연 하드' if dungeon!='레이드' else '레이드 · 5단계'
        progress=f'번개 회복 대기 · {ENERGY_HOLD_RESUME} 이상이면 던전 30회 시작'
        badge,bar='번개 회복 대기',None
    resources=[]
    # 2026-11-09 user request: always show red (dimension) energy next to energy.
    for key,label,ttl in [('energy','번개',60),('red_energy','붉은 번개',600),('wings','날개',600)]:
        if key=='red_energy' and s.get('red_energy') is None and (s.get('dimension') or {}).get('enabled'):
            d=s['dimension'];s=dict(s,red_energy=d.get('red_energy'),red_energy_updated=d.get('energy_updated'))
        value=s.get(key)
        if key=='energy' and value is None and (s.get('dimension') or {}).get('enabled'):
            continue  # Dimension screens never show yellow energy; omit instead of '확인 중'.
        stamp=s.get(key+'_updated') or (s.get('last_seen') if key=='energy' else None)
        text=label+' '+(str(value) if value is not None else '확인 중')
        if key=='wings' and value is not None:text+='개'
        if value is not None and (not stamp or now-stamp>ttl):text+=' ('+age_text(stamp,now)+')'
        resources.append(text)
    if world_arena_visible(s):
        wa=s.get('world_arena') or {};remaining=wa.get('remaining');source=wa.get('wing_observation') or {}
        today = datetime.fromtimestamp(now, ZoneInfo('Asia/Seoul')).date().isoformat()
        if source.get('day') and source['day'] != today:remaining=None
        if wa.get('require_wing_provenance') and (source.get('account')!=s.get('id')
                or source.get('serial')!=wa.get('device_serial') or source.get('session')!=wa.get('wing_session')
                or source.get('remaining')!=remaining):remaining=None
        resources=['월드아레나 날개 '+(str(remaining) if remaining is not None else '확인 중')+' / 30']
        if wa.get('wing_reset_pending') and remaining is None:resources=['월드아레나 날개 자정 갱신 확인 중 / 30']
    note=simple_reason(s)
    morning_order=s.get('morning_routine') or {}
    from .morning_routine import ACTIVE as GAME_START_PHASES
    if morning_order.get('phase') in GAME_START_PHASES:
        note=' · '.join(x for x in (note,'게임 접속 순서: '+morning_order.get('detail','진행 확인 중')) if x)
    morning=s.get('daily_startup') or {}
    if morning.get('phase') in {'blocked','failed','game_wait'} and morning.get('detail'):
        note=' · '.join(x for x in (note,'자동 시작: '+morning['detail']) if x)
    blessing=s.get('blessing_mode') or {}
    if blessing.get('enabled'):
        state_text={'running':'축복 소진 중','settling':'보상 정리·메인 복귀','completed':'축복 완료 · 일반 던전·아레나·탐색 관리'}.get(blessing.get('phase'),'확인 중')
        if (s.get('rune_inventory_hold') or {}).get('enabled') and blessing.get('phase')=='running':
            state_text=('룬 공간 재확인 중' if (s.get('rune_inventory_hold') or {}).get('phase')=='checking'
                        else '룬 공간 대기 · 축복 소진 보류')
        target_text={'dragon':'용던','giant':'거던','death':'죽던'}.get(blessing.get('target'),'')
        note=' · '.join(x for x in (note,'아메리아 '+target_text+' · '+state_text) if x)
    if world_arena_visible(s) and s.get('paused') and (s.get('world_arena') or {}).get('automation_blocked') and (s.get('world_arena') or {}).get('halt_reason')=='real_time_input_not_verified':note='실시간 입력 미검증 · 자동 매칭 차단'
    if not note and stale:note='최신 화면을 기다리고 있어요'
    if not note and state in {'unknown','waiting','screen_stalled'} and not arena_transition_active(s,now):note='화면을 다시 확인하고 있어요'
    return {'name':name,'badge':badge,'title':title,'progress':progress,'resources':' · '.join(resources),
            'note':note,'seen':'화면 확인 '+age_text(s.get('last_seen'),now),'bar':bar,'paused':bool(s.get('paused'))}


def readable_summary(status,now=None):
    """Short display copy; never changes telemetry or recovery decisions."""
    c=account_summary(status,now);s=status;reason=s.get('reason','')
    title=c['title'];headline=c['progress'].replace(' · 건물 표시','') or title
    detail='';next_step='';badge='진행 중';tone='good';bar=c['bar']
    if title.startswith('차원 '):title=title.replace('차원 ','차원던전 · ').replace(' · 고대 가디언 5단계',' 5단계')
    if (s.get('challenge') or {}).get('enabled'):
        ch=s['challenge'];swc=ch.get('mode')=='swc'
        title='월드아레나 · SWC 스페셜배틀' if swc else '월드아레나 · 챌린지';headline=c['progress'];bar=None
        badge='SWC 진행' if swc else '연속 진행';tone='good'
        detail='오늘 20판까지 진행 후 일반 관리' if swc else '중지 또는 다른 작업 요청까지 계속 진행'
        if ch.get('stop_requested'):badge='전환 대기';tone='wait';detail='현재 경기 후 '+('다른 작업으로 전환' if ch.get('next_action') else '중지')
        elif ch.get('phase')=='waiting_reset':badge='초기화 대기';tone='wait';detail='오늘 도전 횟수 소진 · 다음 초기화 후 계속'
        elif ch.get('phase')=='attention':badge='확인 필요';tone='error';detail=ch.get('halt_reason','입력 결과 확인 필요')
        elif ch.get('phase')=='device_wait':badge='단말 대기';tone='wait';detail='MuMu·게임 접속 준비 후 챌린지 이어서 진행'
        next_step='';
    elif (s.get('world_boss') or {}).get('enabled') and not s.get('paused'):
        title='월드보스';headline=c['progress'];detail=''
        badge='월드보스 진행 중';tone='good'
        next_step='오늘 남은 횟수 진행 후 메인 복귀'
    elif s.get('state')=='world_arena_manual_validation' and (s.get('manual_world_arena') or {}).get('active'):
        title='월드아레나 · 1경기 검증';headline=c['progress']
        detail='실제 밴픽·스킬 입력 확인 중';next_step='승패는 결과 확인 후 기록합니다.';badge='검증 중';tone='good'
    elif s.get('observation_only') and (s.get('world_arena') or {}).get('phase')=='halted':
        title='월드아레나 · 검증 중단';headline=c['progress']
        score=daily_rta_score(s.get('world_arena') or {},time.time() if now is None else now)
        headline=f"오늘 {score.get('played',0)}/30판\n{score.get('wins',0)}승 · {score.get('losses',0)}패 · {score.get('draws',0)}무"
        detail='입력 지연 확인 · 추가 매칭 중단';next_step='승패·잔여 날개 기록은 유지합니다.';badge='검증 중단';tone='error';bar=None
    elif s.get('observation_only') and not s.get('paused') and not (s.get('world_arena') or {}).get('enabled') and not s.get('unresolved'):
        title='화면 관찰';headline='3번 계정 연결됨' if s.get('id')=='account3' else '계정 연결됨'
        if s.get('state')=='world_arena_lobby':title='월드아레나 · 랭킹전';headline='로비 확인 · 자동 매칭 꺼짐'
        if s.get('state')=='world_arena_support_notice':title='월드아레나 준비';headline='지원 몬스터 갱신 알림'
        if s.get('state')=='world_arena_engraving_warning':title='월드아레나 준비';headline='룬·아티팩트 각인 확인 필요'
        detail='관찰 전용 · 일반 전투·구매·판매 입력 없음'
        next_step='현황·게임 화면 조회 가능';badge='관찰 중';tone='wait';bar=None
    elif (s.get('world_arena') or {}).get('dungeon_service') and not s.get('paused'):
        title='월드아레나 · 랭킹전';headline='완료된 던전 정리 중'
        next_step='정리 후 월드아레나로 이동합니다.';badge='매칭 보류';tone='wait';bar=None
    elif (s.get('world_arena') or {}).get('start_requested') and not s.get('paused'):
        title='월드아레나 · 랭킹전';headline='월드아레나 입장 준비'
        detail=(s.get('world_arena') or {}).get('start_wait_reason','로비 이동 경로를 확인 중입니다.')
        next_step='로비·날개 확인 후 요청당 총 30판을 진행합니다.';badge='시작 대기';tone='wait';bar=None
    elif ((s.get('world_arena') or {}).get('start_error')
            and world_arena_visible(s) and not (s.get('activity') or {}).get('enabled')
            and (not reason or reason.startswith('world_arena_'))):
        title='월드아레나 · 입장 확인';headline='입장 이동 중단'
        detail=s['world_arena']['start_error'];next_step='화면 확인 후 총 30판 시작/이어하기를 사용하세요.'
        badge='입장 대기';tone='wait';bar=None
    elif (s.get('activity_mode')=='world_arena_only'
            and (s.get('world_arena') or {}).get('automation_blocked')
            and not s.get('unresolved')
            and reason not in {'global_emergency_stop','windows_emergency_stop','emergency_stop'}):
        title='월드아레나 · 입력 검증'
        headline='검증 준비 · 일시정지' if s.get('paused') else '입력 검증 대기'
        detail='밴픽·스킬 입력 확인 필요 · 자동 매칭 차단'
        next_step='입력 검증이 끝나면 1경기만 확인합니다.'
        badge='검증 대기';tone='wait';bar=None
    elif s.get('unresolved'):
        headline='거래 결과 확인 필요';next_step='PC에서 구매·판매 결과를 확인해 주세요.';badge='확인 필요';tone='error';bar=None
    elif s.get('paused') and reason=='Insufficient crystals':
        title={'dragon':'용던 · 심연 하드','giant':'거던 · 심연 하드','death':'죽던 · 심연 하드','steel':'강철던전 12층 · 심연 하드','punisher':'심판던전 12층 · 심연 하드','raid':'레이드 · 5단계'}.get(s.get('dungeon'),'일반 던전')
        headline='번개 회복 대기';detail='충전할 크리스탈이 부족해요.'
        next_step='자동 재개: 번개 회복 또는 날개 5개 이상';badge='자원 대기';tone='wait';bar=None
        if s.get('recharge_min_crystals',90)>90:
            detail=f"크리스탈 {s['recharge_min_crystals']:,}개 미만 · 자동 충전 중단"
    elif (s.get('energy_hold') and not (s.get('rune_inventory_hold') or {}).get('enabled') and not s.get('paused') and not s.get('arena_phase')
            and not s.get('state','').startswith('arena_') and not world_arena_visible(s) and not tower_foreground(s)
            and not dimension_foreground(s)):
        # 2026-11-11: account1 played World Arena under a '번개 회복 대기' card.
        headline='번개 회복 대기';badge='번개 회복 대기';tone='wait';bar=None
        # 2026-11-11 user: show held crystals (chip), not the rule; no resume rules.
        detail='';next_step=''
    elif s.get('dungeon_energy_wait') and not s.get('paused') and not tower_foreground(s) and not dimension_foreground(s):
        headline=c['progress'];badge='자원 대기';tone='wait';bar=None
    elif s.get('paused') and reason in {'channel_repeat_insufficient_crystals','energy_recharge_setup_required'}:
        headline='번개 충전 대기';badge='자원 대기';tone='wait';bar=None
        detail=('요청 던전 충전 기준은 크리스탈 200개입니다.' if reason=='channel_repeat_insufficient_crystals'
                else '일반 던전의 자동 충전 설정을 확인해 주세요.')
    elif s.get('paused') and reason=='ameria_complete':
        headline='용던 연속전투 완료';badge='완료';tone='wait';bar=None
    elif s.get('paused') and reason=='exploration_funds_wait':
        title='탐색 충전 대기';headline='탐색 충전 대기';detail='번개 500개 구매에 필요한 크리스탈 150개가 부족합니다.'
        next_step='자동 재개 조건은 번개 100, 날개 5개 또는 크리스탈 200개입니다.';badge='자원 대기';tone='wait';bar=None
    elif s.get('paused'):
        badge='중단';tone='error';bar=None
        if reason in {'exploration_screen_unverified','exploration_transition_unverified'}:
            headline='탐색 작업과 현재 화면 불일치';detail='이전 탐색 작업이 현재 던전 화면을 기다리고 있어요.'
            next_step='일반 던전이 다시 확인되면 탐색 대기를 해제합니다.'
        elif reason=='external_battle_complete':
            headline='전투 완료';detail='별도로 선택한 전투의 보상을 확인해 주세요.'
            next_step='다음 전투를 선택해 주세요.';badge='완료';tone='wait'
        elif reason in {'user_pause','remote_pause'}:
            headline='일시정지';detail='';next_step='계속하려면 관리 재개를 눌러 주세요.';badge='일시정지';tone='wait'
        elif reason in {'global_emergency_stop','windows_emergency_stop','emergency_stop'}:
            headline='긴급정지';next_step='PC에서 상태를 확인한 뒤 재개해 주세요.'
        elif s.get('unresolved') or reason.startswith(('sale_result','input_outcome')):
            headline='거래 결과 확인 필요';next_step='PC에서 구매·판매 결과를 확인해 주세요.'
        elif reason=='battle_continue_checkbox_unverified':
            headline='체크 상태 확인 필요';detail='오늘 하루 다시 보지 않기 체크를 확인하고 있어요.'
            next_step='체크가 확인되면 자동으로 이어집니다.'
        elif reason=='remote_command_timeout':
            headline='요청 처리 시간 초과';next_step='게임 화면 확인 후 관리 재개를 눌러 주세요.'
        elif reason=='rune_inventory_full':
            headline='룬 정리 필요';badge='룬 정리';tone='wait';detail='룬 인벤토리가 가득 차 연속 전투가 끝났어요.'
            next_step='룬 정리 후 다시하기를 누르면 자동으로 이어갑니다.'
        else:
            headline='게임 화면 확인 필요'
            remaining=s.get('recovery_in_seconds')
            next_step=f'자동 재확인: {remaining}초 후' if remaining is not None else '게임 화면 확인 후 관리 재개를 눌러 주세요.'
    elif (s.get('world_arena') or {}).get('start_requested'):
        headline='월드아레나 시작 준비';badge='시작 대기';tone='wait';bar=None
        next_step='게임 창 확인 후 자동으로 매칭합니다.'
    elif s.get('state')=='world_arena_lobby' and not (s.get('world_arena') or {}).get('enabled'):
        headline='월드아레나 시작 대기';badge='대기';tone='wait';bar=None
        next_step='월드아레나 시작 버튼을 눌러 주세요.'
        if (s.get('world_arena') or {}).get('input_fault'):
            headline='새 매칭 중지';badge='입력 확인';tone='error'
            detail='경기 중 입력을 확인하지 못해 다음 매칭을 중지했습니다.'
            next_step='로비를 확인한 뒤 날개 소진을 다시 요청할 수 있습니다.'
    elif s.get('user_wait'):
        badge='입력 대기';tone='wait';bar=None
        if reason=='windows_user_active':headline='PC 조작 대기';next_step='PC 사용이 끝나면 자동으로 이어집니다.'
        elif reason=='windows_viewport_offscreen':headline='게임 창이 화면 밖에 있습니다';next_step='게임 창 전체가 화면 안에 들어오도록 이동해 주세요.'
        elif reason=='windows_window_obscured':headline='게임 창이 가려져 있습니다';next_step='게임 위에 겹친 창이나 캡처 도구를 치워 주세요.'
        else:headline='게임 창 확인 대기';next_step='게임 창이 확인되면 자동으로 이어집니다.'
    elif tower_foreground(s):
        title=c['title'];headline=tower_progress(s);badge='시탑 진행 중';tone='good';bar=None
        detail='';next_step=''
    elif c['badge']=='갱신 지연':
        badge='갱신 지연';tone='wait';bar=None;detail='갱신 지연 · 마지막 확인 상태입니다.'
    elif (s.get('dimension') or {}).get('enabled') and (s.get('dimension') or {}).get('inspect_only'):
        badge='정보 수집';title='차원던전 룬 정보';headline=c['progress'];bar=None
    elif arena_transition_active(s,now):
        title='아레나';headline='아레나 진행 중';badge='진행 중';tone='good';bar=None
    elif s.get('state') in {'unknown','waiting','screen_stalled'}:
        headline='게임 화면 확인 중';badge='확인 중';tone='wait';bar=None
    elif reason.startswith('Missing numeric evidence:'):
        badge='확인 중';tone='wait';headline='충전 정보 확인 중';bar=None
    elif c['note'] and reason not in {'Insufficient crystals','crystal_recharge_blocked'}:detail=c['note']
    if not c['progress'] and not s.get('paused') and not s.get('user_wait'):
        if s.get('arena_phase')=='probe':title='아레나';headline='날개 확인 중'
        elif title==headline:headline='진행 준비 중'
    wb=s.get('world_boss_available')
    if wb and type(wb.get('at')) in (int,float) and not (s.get('world_boss') or {}).get('enabled'):
        # 2026-11-19: announced World Boss settling time, shown on every card/report.
        from .world_boss import unavailable_text
        note=unavailable_text(wb,now)
        next_step=(next_step+' · ' if next_step else '')+note
    p=s.get('progress') or {}
    if (s.get('paused') and not detail and type(p.get('count')) is int
            and type(p.get('total')) is int and 0<=p['count']<=p['total'] and p['total']>0):
        detail=f"마지막 진행 {p['count']}/{p['total']}회 · {age_text(p.get('updated'),now)}"
    return dict(c,title=title,headline=headline,detail=detail,next_step=next_step,badge=badge,tone=tone,bar=bar,
                refresh='' if (s.get('challenge') or {}).get('enabled') else arena_refresh_text(s,now),resources=c['resources'].replace('확인 중','미확인'))


def summary_lines(c,include_title=True):
    lines=([c['title']] if include_title else [])+[c['headline']]
    if c.get('refresh'):lines.append(c['refresh'])
    if c['detail']:lines.append(c['detail'])
    lines.append(c['resources'])
    if c['next_step']:lines.append(c['next_step'])
    return lines


def format_report(statuses, now=None):
    """Kakao 전체 현황 (2026-11-11 user: shorter, easier to scan).

    Per account: one status line (dot + work + progress) and one resource
    line. Notes appear only when the account is stopped or waiting.
    """
    when=now or datetime.now(ZoneInfo('Asia/Seoul'));stamp=when.timestamp()
    # 2026-11-30 UI 정리: 이모지는 상태 점과 ⏱만. 계정마다 '점 이름' 줄 아래에 같은 들여쓰기로
    # 작업 → 갱신 타이머 → 자원 → (정지·대기일 때) 안내 순서.
    dots={'good':'🟢','wait':'🟡','error':'🔴'}
    lines=['전체 현황 · '+when.strftime('%H:%M')]
    for s in statuses:
        c=readable_summary(s,stamp)
        name=c['name']
        title,headline=c['title'],c['headline']
        vague=headline in ('게임 화면 확인 중','진행 준비 중') or not headline or headline==title
        work=title if vague else (f'{title} {headline}' if title else headline)
        if title and headline.startswith(title+' '):work=headline
        if c['tone']!='good' and c['badge'] not in work:work+=' · '+c['badge']
        chips=[(f'{label} 미확인' if value=='확인 전' else f'{label} {value}')
               for key,label,value,stale in resource_chips(s,stamp)
               if key in {'energy','ameria'} or value!='확인 전']
        from .arena_tier import label as tier_label
        tier=tier_label(s.get('arena_tier'))
        lines+=['',f"{dots.get(c['tone'],'⚪')} {name}" + (f" · {tier}" if tier else ''),'    '+work]
        if c.get('refresh'):
            ready=(s.get('arena_refresh') or {}).get('ready_at')
            at=datetime.fromtimestamp(ready,ZoneInfo('Asia/Seoul')).strftime('%H:%M:%S')
            lines.append('    ⏱ '+c['refresh']+(f' · {at} 예정' if ready>stamp else ''))
        if chips:lines.append('    '+' · '.join(chips))
        if c['tone']!='good':
            note=' · '.join(x for x in (c['detail'],c['next_step']) if x)
            if note:lines.append('    ↳ '+note)
    return '\n'.join(lines)[:1000]


def wings_text(status):
    count=status.get('wings');updated=status.get('wings_updated')
    if count is None or not updated:return '날개 확인 중'
    age=max(0,time.time()-updated)
    if age>600:return f'날개 {count}개 · 갱신 지연 {int(age//60)}분'
    stamp=datetime.fromtimestamp(updated,ZoneInfo('Asia/Seoul')).strftime('%H:%M:%S')
    return f'날개 {count}개 · {stamp} 확인값'

REASONS.update({'battle_continue_unverified':'전투 시작 확인 결과를 기다리고 있습니다. 중복 입력을 차단했습니다.','battle_continue_controls_missing':'전투 시작 확인창의 버튼 등록을 확인해 주세요.'})
ACTION_NAMES.update({'cancel_battle_continue':'전투 시작 확인 취소'})

REASONS.update({'battle_continue_checkbox_unverified':'오늘 하루 다시 보지 않기 체크 상태를 확인하지 못해 입력을 멈췄습니다.'})
REASONS.update({'arena_notice_close_unverified':'아레나 안내창 닫기 결과 확인이 필요합니다. 같은 입력을 중단했습니다.'})
REASONS.update({'exploration_funds_wait':'탐색 충전 상품 가격 부족',
                'exploration_sale_unverified':'탐색 룬 판매 결과 확인 필요 · 재판매 차단',
                'exploration_sale_incomplete':'탐색 판매 대상이 남아 있어 확인이 필요합니다.',
                'exploration_purchase_unverified':'탐색 충전 결과 확인 필요 · 재구매 차단',
                'exploration_start_unverified':'8시간 탐색 시작 결과 확인 필요 · 중복 시작 차단',
                'exploration_screen_unverified':'탐색전투 화면 확인 필요',
                'exploration_transition_unverified':'탐색 화면 전환 미확인 · 반복 입력 차단',
                'exploration_product_unverified':'탐색 충전 IV · 번개500 · 크리스탈150 상품 확인 필요',
                'exploration_scroll_unavailable':'탐색 충전 상품 스크롤 입력 확인 필요',
                'exploration_resources_unverified':'탐색 충전 잔액·번개를 읽지 못했어요. 구매는 실행하지 않았어요.'})
ACTION_NAMES.update({'check_battle_continue_today':'오늘 하루 다시 보지 않기 체크'})

STATE_NAMES.update({'arena_match':'아레나 대전 목록','arena_refresh_wait':'대전 목록 갱신 대기','arena_no_wings':'아레나 출전권 부족 안내'})
ACTION_NAMES.update({'arena_match_tab':'대전 목록 열기','arena_match_open':'대전하기','arena_match_view':'상대 방어 확인','arena_match_skip':'방어 4마리 · 건너뜀','arena_match_refresh':'대전 목록 갱신','arena_refresh_close':'갱신 대기 창 닫기','arena_nowings_close':'출전권 부족 창 닫기','arena_dialog_close':'안내 창 닫기'})

STATE_NAMES.update({'arena_refresh_streak':'연승 버프 갱신 확인'})
ACTION_NAMES.update({'arena_refresh_streak_free':'리스트 갱신(무료)'})
REASONS['crystal_drop_unexplained']='구매 화면 뒤 크리스탈 감소 감지 · 자동 정지(크리스탈 사용 안 함 설정)'
