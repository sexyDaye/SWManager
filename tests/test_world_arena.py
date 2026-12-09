import unittest
from swmanager.world_arena import *

class WorldArenaTests(unittest.TestCase):
    def test_opponent_takes_two_three(self):self.assertEqual(picks(list('1234567890'),[],list('23'),list('14567890'),2),list('14'))
    def test_all_draft_orders_finish_five(self):
        for order in DRAFT_ORDERS.values():
            own=[]
            for count in order:own+=picks(list('1234567890'),own,list('23'),list('14567890'),count)
            self.assertEqual(own,list('14567'))
    def test_no_nonfavorite_fallback(self):
        with self.assertRaises(ValueError):picks(list('12345'),list('145'),list('23'),list('678'),2)
    def test_ban_five_only(self):
        self.assertEqual(ban(list('12345'),list('73')),'3')
        with self.assertRaises(ValueError):ban(list('1234'))
    def test_three_two_one(self):self.assertEqual(skill_choice([Skill(1),Skill(2),Skill(3)]).slot,3)
    def test_passive_three(self):self.assertEqual(skill_choice([Skill(1),Skill(2),Skill(3,passive=True)]).slot,2)
    def test_two_skill_monster(self):self.assertEqual(skill_choice([Skill(1),Skill(2)]).slot,2)
    def test_cooldown_fallback(self):self.assertEqual(skill_choice([Skill(1),Skill(2,cooldown=2),Skill(3,cooldown=1)]).slot,1)
    def test_unknown_skills(self):self.assertIsNone(skill_choice([Skill(3,verified=False),Skill(2,cooldown=-1),Skill(1,cooldown=True)]))
    def test_affinity_before_hp(self):self.assertEqual(target_choice(Skill(1),[Target('red',.01,'red'),Target('green',.9,'green')],[]).id,'green')
    def test_same_affinity_low_hp(self):self.assertEqual(target_choice(Skill(1),[Target('a',.9,'yellow'),Target('b',.2,'yellow')],[]).id,'b')
    def test_dead_and_unknown_target_excluded(self):self.assertEqual(target_choice(Skill(1),[Target('a',.1,'green',alive=False),Target('b',.1)],[]).id,'b')
    def test_heal_ally(self):self.assertEqual(target_choice(Skill(2,target='ally'),[],[Target('a',.9),Target('b',.2)]).id,'a')
    def test_budget_accounts(self):self.assertFalse(WingBudget().can_queue('account2',30))
    def test_budget_pending_blocks_duplicate(self):
        b=WingBudget();b.reserve('m',30);self.assertFalse(b.can_queue('account1',30))
    def test_budget_result_idempotent(self):
        b=WingBudget();b.reserve('m',30);self.assertTrue(b.settle('m',29,'defeat'));self.assertFalse(b.settle('m',29,'defeat'))
    def test_budget_unverified_not_counted(self):
        b=WingBudget();b.reserve('m',30)
        with self.assertRaises(ValueError):b.settle('m',30,'defeat')
        self.assertEqual(b.data['completed'],0)
    def test_thirty_limit(self):
        b=WingBudget()
        for i in range(30):b.reserve(str(i),30-i);b.settle(str(i),29-i,'victory')
        self.assertFalse(b.can_queue('account1',30))
    def test_restore_pending(self):
        b=WingBudget();b.reserve('m',30);self.assertFalse(WingBudget(b.data).can_queue('account1',30))

class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.c=Controller('account1',list('1234567890'))
        self.f={'account':'account1','verified':True,'captured_at':10,'stage':'lobby','mode':'ranking','wings':30,'match_id':'m'}
    def reserve(self):
        a=self.c.plan(self.f,10);self.c.acknowledge(a.token,True)
    def test_reject_other_account(self):
        with self.assertRaises(ValueError):Controller('account2',list('1234567890'),allowed_account='account1')
    def test_same_controller_supports_all_three_account_bindings(self):
        for n in (1,2,3):
            account='account'+str(n);controller=Controller(account,list('1234567890'))
            frame={**self.f,'account':account,'match_id':'m'+str(n)}
            self.assertEqual(controller.plan(frame,10).kind,'queue')
            self.assertEqual(controller.budget.account,account)
            other='account'+str(n%3+1)
            with self.assertRaisesRegex(ValueError,'account_mismatch'):
                Controller(other,list('1234567890'),data=controller.data)
    def test_insufficient_pool(self):
        with self.assertRaises(ValueError):Controller('account1',list('12345'))
    def test_fresh_safety(self):
        for key,value in [('paused',True),('emergency',True),('unresolved_transaction',True),('verified',False),('account','account2'),('captured_at',8),('mode','challenge')]:
            with self.subTest(key=key):self.assertIsNone(self.c.plan({**self.f,key:value},10))
    def test_queue_once_and_restore(self):
        self.assertEqual(self.c.plan(self.f,10).kind,'queue');self.assertIsNone(Controller('account1',list('1234567890'),data=self.c.data).plan(self.f,10))
    def test_unverified_ack_holds(self):
        a=self.c.plan(self.f,10);self.assertFalse(self.c.acknowledge(a.token,False));self.assertIsNone(self.c.plan(self.f,10))
    def test_opponent_no_click(self):
        self.reserve();self.assertIsNone(self.c.plan({**self.f,'stage':'opponent_pick','stage_id':'s'},10))
    def test_pick_then_confirm_with_ack(self):
        self.reserve();f={**self.f,'stage':'pick','stage_id':'s','own_turn':True,'own':[],'opponent':list('23'),'available':list('14567890'),'pick_count':2}
        a=self.c.plan(f,10);self.assertEqual(a.value,'1');self.c.acknowledge(a.token,True)
        a=self.c.plan({**f,'tentative':['1']},10);self.assertEqual(a.value,'4');self.c.acknowledge(a.token,True)
        a=self.c.plan({**f,'tentative':['1','4']},10);self.assertEqual(a.kind,'confirm_pick')
    def test_ban_requires_selection_before_confirm(self):
        self.reserve();f={**self.f,'stage':'ban','stage_id':'b','own_turn':True,'opponent':list('56789')}
        a=self.c.plan(f,10);self.assertEqual(a.kind,'ban');self.c.acknowledge(a.token,True)
        self.assertEqual(self.c.plan({**f,'selected_ban':'5'},10).kind,'confirm_ban')
    def test_pick_uses_fresh_left_to_right_available_order(self):
        self.reserve();f={**self.f,'stage':'pick','stage_id':'s','own_turn':True,'own':[],
            'opponent':list('23'),'available':list('56789014'),'available_ordered':True,'pick_count':2}
        a=self.c.plan(f,10);self.assertEqual(a.value,'5');self.c.acknowledge(a.token,True)
        a=self.c.plan({**f,'tentative':['5']},10);self.assertEqual(a.value,'6');self.c.acknowledge(a.token,True)
        self.assertEqual(self.c.plan({**f,'tentative':['5','6']},10).kind,'confirm_pick')
    def test_leader_requires_selection_before_confirm(self):
        self.reserve();f={**self.f,'stage':'leader','stage_id':'l','own_turn':True,'remaining':list('1234'),'leader_eligible':list('24')}
        a=self.c.plan(f,10);self.assertEqual(a.value,'2');self.c.acknowledge(a.token,True)
        self.assertEqual(self.c.plan({**f,'selected_leader':'2'},10).kind,'confirm_leader')
    def test_target_requires_selected_skill(self):
        self.reserve();f={**self.f,'stage':'turn','stage_id':'turn1','own_turn':True,'actor_id':'actor','skills':[{'slot':1}],'enemies':[{'id':'e','hp':.5,'affinity':'green'}]}
        a=self.c.plan(f,10);self.assertEqual(a.kind,'skill');self.c.acknowledge(a.token,True)
        self.assertIsNone(self.c.plan(f,10));self.assertEqual(self.c.plan({**f,'selected_skill':1},10).kind,'target')
    def test_result_then_no_double_queue(self):
        self.reserve();a=self.c.plan({**self.f,'stage':'result','stage_id':'r','wings':29,'result':'defeat'},10)
        self.assertEqual(a.kind,'close_result');self.assertIsNone(self.c.plan(self.f,10));self.assertEqual(self.c.budget.data['completed'],1)

if __name__=='__main__':unittest.main()

class ExceptionPolicyTests(unittest.TestCase):
    def test_provoke_overrides_unselectable_green(self):
        self.assertEqual(target_choice(Skill(1),[Target('green',.1,'green',selectable=False),Target('taunter',.9,'red')],[]).id,'taunter')
    def test_care_any_selectable_ally(self):
        self.assertEqual(target_choice(Skill(2,target='ally'),[],[Target('a',.9,selectable=False),Target('b',.8)]).id,'b')
    def test_journal_persists_and_deduplicates(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'matches.sqlite3';j=MatchJournal(path)
            self.assertTrue(j.record('m','account1','2026-10-30','defeat',30,29));self.assertFalse(j.record('m','account1','2026-10-30','defeat',30,29))
            with self.assertRaises(ValueError):j.record('m','account1','2026-10-30','victory',30,29)
            j.db.close();j=MatchJournal(path);self.assertEqual(j.summary('2026-10-30'),{'played':1,'wins':0,'losses':1,'draws':0});j.db.close()
