import time,unittest
from swmanager.reports import account_summary,readable_summary,format_report

class CompletedStatus(unittest.TestCase):
    def status(self,account,target):
        now=time.time()
        return {'id':account,'name':account,'last_seen':now,'state':'dungeon_home','paused':False,
                'dungeon':target,'blessing_mode':{'enabled':True,'phase':'completed','target':target},
                'observed_activity':{'state':'dungeon_home','facts':{'menu':'repeat'}},
                'progress':{},'exploration_timer':{'running':True,'remaining':25200,'repeat':False,'read_at':now}}
    def test_completed_mode_reports_ordinary_management_and_current_navigation(self):
        for account in ('account1','account2','account3'):
            for target in ('death','dragon','giant'):
                s=self.status(account,target)
                c=account_summary(s);r=readable_summary(s);text=format_report([s])
                self.assertEqual(c['progress'],'던전 30회 입장 준비')
                self.assertEqual(r['headline'],'던전 30회 입장 준비')
                self.assertIn('일반 던전·아레나·탐색 관리',c['note'])
                self.assertNotIn('아레나/탐색만',text)
    def test_actual_activity_and_stops_keep_priority(self):
        for account in ('account1','account2','account3'):
            s=self.status(account,'death')
            s.update(state='exploration_running',exploration={'enabled':True,'running':True})
            self.assertIn('탐색전투',account_summary(s)['title'])
            s.update(state='darena_prep',exploration={},dimension_arena={'enabled':True})
            self.assertIn('차원 아레나',account_summary(s)['title'])
            s.update(state='dungeon_home',dimension_arena={},arena_phase='drain')
            self.assertIn('아레나',account_summary(s)['title'])
            s.update(arena_phase='',paused=True,reason='global_emergency_stop')
            self.assertIn('긴급정지',readable_summary(s)['headline'])
    def test_ordinary_farming_preparation_unchanged(self):
        s=self.status('account1','death');s['blessing_mode']={}
        self.assertEqual(account_summary(s)['progress'],'던전 30회 입장 준비')
