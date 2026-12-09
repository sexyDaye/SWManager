"""Ordinary Arena context survives transitions; a fight has no list countdown."""
import copy
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from swmanager.reports import (account_summary,arena_refresh_text,
                               readable_summary,format_report)


NOW=2000000000


class ArenaProgressLabel(unittest.TestCase):
    def status(self,account='account1',**extra):
        return dict(dict(id=account,summoner_name={'account1':'다에','account2':'옥절','account3':'희옥'}[account],
            state='unknown',arena_phase='drain',arena_inflight=True,arena_opponent_pending=False,
            paused=False,reason='',last_seen=NOW,dungeon='dragon',
            progress={'count':23,'total':30,'updated':NOW-30,'source':'frame'},
            arena_refresh={'ready_at':NOW+34,'count':0,'max':3,'source':'screen'}),**extra)

    def test_all_accounts_keep_arena_progress_during_unknown_waiting_and_loading(self):
        for account in ('account1','account2','account3'):
            for state in ('unknown','waiting','loading'):
                for phase in ('probe','drain'):
                    s=self.status(account,state=state,arena_phase=phase)
                    with self.subTest(account=account,state=state,phase=phase):
                        c=readable_summary(s,NOW)
                        self.assertEqual(c['headline'],'아레나 진행 중')
                        self.assertEqual(c['badge'],'진행 중');self.assertEqual(c['tone'],'good')
                        self.assertEqual(c['refresh'],'');self.assertIsNone(c['bar'])
                        self.assertNotIn('23',c['headline'])
                        self.assertNotIn('화면을 다시',c['note'])

    def test_saved_inflight_context_also_works_without_a_phase_label(self):
        s=self.status(arena_phase='')
        self.assertEqual(account_summary(s,NOW)['progress'],'아레나 진행 중')
        self.assertEqual(readable_summary(s,NOW)['headline'],'아레나 진행 중')

    def test_unknown_without_arena_context_keeps_generic_screen_check(self):
        s=self.status(arena_phase='',arena_inflight=False)
        self.assertEqual(readable_summary(s,NOW)['headline'],'게임 화면 확인 중')

    def test_other_active_content_is_not_relabelled_as_ordinary_arena(self):
        for key in ('activity','exploration','dimension_arena','tower'):
            s=self.status(**{key:{'enabled':True}})
            self.assertNotEqual(readable_summary(s,NOW)['headline'],'아레나 진행 중',key)
        s=self.status(state='world_arena_turn',world_arena={'enabled':True,'phase':'turn'})
        self.assertNotEqual(readable_summary(s,NOW)['headline'],'아레나 진행 중')
        s=self.status(observed_activity={'facts':{'battle_name':'용던 · 심연 하드'}})
        self.assertNotEqual(readable_summary(s,NOW)['headline'],'아레나 진행 중')
        s=self.status(dimension={'enabled':True},arena_inflight=False)
        self.assertNotEqual(readable_summary(s,NOW)['headline'],'아레나 진행 중')

    def test_energy_hold_from_low_crystals_does_not_hide_an_active_arena_fight(self):
        s=self.status(reason='energy_hold',energy=32,crystal_balance=100,
                      energy_hold={'reason':'low_energy_without_recharge'},
                      progress={'count':30,'total':30,'updated':NOW})
        c=readable_summary(s,NOW)
        self.assertEqual(c['headline'],'아레나 진행 중')
        self.assertEqual(c['tone'],'good');self.assertEqual(c['refresh'],'')
        self.assertEqual(account_summary(s,NOW)['progress'],'아레나 진행 중')

    def test_proven_arena_fight_owns_transient_label_while_inferas_runs_behind_it(self):
        s=self.status(dimension={'enabled':True,'regions':['inferath'],'phase':'running','count':22})
        self.assertEqual(account_summary(s,NOW)['title'],'아레나')
        self.assertEqual(readable_summary(s,NOW)['headline'],'아레나 진행 중')
        for extra in ({'arena_inflight':False},{'arena_phase':'probe'},{'paused':True,'reason':'user_pause'},
                      {'unresolved':['purchase']},{'state':'startup_loading'}):
            changed=dict(s,**extra)
            self.assertNotEqual(readable_summary(changed,NOW)['headline'],'아레나 진행 중')

    def test_actual_worker_status_preserves_energy_hold_and_exposes_arena_context(self):
        from tests import test_safety
        fixture=test_safety.SafetyTests();fixture.setUp();self.addCleanup(fixture.doCleanups)
        for account in ('account1','account2','account3'):
            w,adb,rec=fixture.worker(account)
            w.state='unknown';w.reason='energy_hold';w.last_seen=NOW;w.last_energy=32
            w.arena_cycle.set_phase('drain');w.arena_cycle.pending_start=True
            w.arena_cycle.energy_hold={'reason':'low_energy_without_recharge'}
            w.arena_cycle.match_scan={'refreshes':0,'refresh_ready_wall':NOW+34,'refresh_source':'screen'}
            w.crystal_snapshot={'count':100,'updated':NOW}
            status=w.status()
            self.assertTrue(status['arena_inflight']);self.assertEqual(status['reason'],'energy_hold')
            c=readable_summary(status,NOW)
            self.assertEqual(c['headline'],'아레나 진행 중',account)
            self.assertEqual(c['refresh'],'');self.assertEqual(adb.taps,[])

    def test_returning_request_is_not_reported_as_an_active_fight(self):
        for extra in ({'arena_phase':'return'},{'arena_returning':True}):
            s=self.status(**extra)
            self.assertNotEqual(readable_summary(s,NOW)['headline'],'아레나 진행 중')
            self.assertEqual(arena_refresh_text(s,NOW),'')

    def test_manual_pause_emergency_and_recognition_errors_stay_visible(self):
        for reason,expected in (('user_pause','일시정지'),('global_emergency_stop','긴급정지'),
                                ('unknown_screen_persisted','게임 화면 확인 필요')):
            c=readable_summary(self.status(paused=True,reason=reason),NOW)
            self.assertNotEqual(c['headline'],'아레나 진행 중')
            if reason!='unknown_screen_persisted':self.assertEqual(c['headline'],expected)
            self.assertNotEqual(c['tone'],'good')

    def test_financial_uncertainty_is_never_hidden(self):
        for account in ('account1','account2','account3'):
            c=readable_summary(self.status(account,unresolved=['purchase']),NOW)
            self.assertEqual(c['headline'],'거래 결과 확인 필요');self.assertEqual(c['tone'],'error')

    def test_user_input_wait_remains_an_input_wait(self):
        c=readable_summary(self.status(user_wait=True,reason='windows_user_active'),NOW)
        self.assertEqual(c['headline'],'PC 조작 대기');self.assertEqual(c['tone'],'wait')

    def test_stale_or_stalled_frame_does_not_claim_live_arena_progress(self):
        for extra in ({'last_seen':NOW-91},{'frame_stalled':True},{'state':'screen_stalled'}):
            c=readable_summary(self.status(**extra),NOW)
            self.assertNotEqual(c['headline'],'아레나 진행 중')
            self.assertEqual(c['tone'],'wait')

    def test_nonpaused_fault_reason_does_not_get_a_progress_override(self):
        c=readable_summary(self.status(reason='adb_disconnected'),NOW)
        self.assertNotEqual(c['headline'],'아레나 진행 중')

    def test_cooldown_is_hidden_for_known_preparation_battle_and_reward_screens(self):
        states=('arena_preparation','arena_notice','arena_battle','arena_battle_off',
                'arena_battle_paused','arena_victory','arena_match_result',
                'arena_draw_offer','arena_draw_confirm')
        for account in ('account1','account2','account3'):
            for state in states:
                s=self.status(account,state=state,arena_inflight=False)
                before=copy.deepcopy(s)
                self.assertEqual(arena_refresh_text(s,NOW),'',(account,state))
                self.assertEqual(readable_summary(s,NOW)['refresh'],'')
                self.assertEqual(s,before)

    def test_selected_opponent_hides_clock_before_battle_start(self):
        for state in ('arena_match','unknown','loading'):
            s=self.status(state=state,arena_inflight=False,arena_opponent_pending=True)
            self.assertEqual(arena_refresh_text(s,NOW),'')

    def test_inflight_clock_hidden_even_if_the_recognized_state_is_a_lingering_list(self):
        self.assertEqual(arena_refresh_text(self.status(state='arena_match'),NOW),'')

    def test_clock_returns_when_waiting_for_list_again_without_resetting_deadline(self):
        s=self.status(state='arena_match');saved=copy.deepcopy(s['arena_refresh'])
        self.assertEqual(arena_refresh_text(s,NOW),'')
        s['arena_inflight']=False
        self.assertIn('00:24 남음',arena_refresh_text(s,NOW+10))
        self.assertIn('갱신 가능',arena_refresh_text(s,NOW+34))
        self.assertEqual(s['arena_refresh'],saved)

    def test_background_list_wait_preserves_the_accurate_countdown(self):
        for state in ('running','exploration_running'):
            s=self.status(state=state,arena_phase='',arena_inflight=False)
            self.assertIn('00:34 남음',arena_refresh_text(s,NOW))
            self.assertIn('00:04 남음',arena_refresh_text(s,NOW+30))

    def test_kakao_has_same_progress_and_no_fight_refresh_or_duplicate_title(self):
        statuses=[self.status(account) for account in ('account1','account2','account3')]
        text=format_report(statuses,datetime.fromtimestamp(NOW,ZoneInfo('Asia/Seoul')))
        self.assertEqual(text.count('아레나 진행 중'),3)
        self.assertNotIn('아레나 아레나',text)
        self.assertNotIn('게임 화면 확인 중',text)
        self.assertNotIn('리스트 갱신',text)
        for name in ('다에','옥절','희옥'):self.assertIn(name,text)


if __name__=='__main__':unittest.main()
