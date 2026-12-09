"""Displayed defeat rewards are included once, and unread losses stay pending."""
import json
import tempfile
import unittest
import zipfile
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch

from PIL import Image
import test_honor_medals_20261113 as fixture
from swmanager.honor import combined
from swmanager.honor_rewards import result_evidence,reward_crops,verified_zero

ROOT=Path(__file__).resolve().parents[1]


class DefeatRewards(unittest.TestCase):
    def setUp(self):
        self.f=fixture.LedgerTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.h=self.f.h

    def reward(self,mid,account,value):
        with self.h.connect() as db:
            db.execute('INSERT OR REPLACE INTO honor_rewards VALUES (?,?,?,1,0,?,?)',
                       (mid,account,value,'result.jpg','fixture'))

    def report(self):return self.h.report(datetime(2026,11,12,12))

    def test_last_defeat_reward_is_in_all_periods_for_each_account(self):
        for n in (1,2,3):
            a=f'account{n}';mid=f'loss-{n}'
            self.f.add(mid,a,0,'defeat',n*1000);self.reward(mid,a,n)
        r=self.report()
        for n in (1,2,3):
            s=r['summary'][f'account{n}']
            self.assertEqual([s[k] for k in ('today','month','year','total','loss_gain','today_loss_gain')],[n]*6)
            self.assertEqual(s['pending'],0);self.assertEqual(s['balance'],n*1000+n)
        for period in ('daily','monthly','yearly'):
            self.assertEqual(combined(r[period][0][1])['gain'],6)
            self.assertEqual(combined(r[period][0][1])['loss_gain'],6)

    def test_result_is_authoritative_not_added_to_or_replaced_by_balance_delta(self):
        self.f.add('a','account1',0,'defeat',1000);self.reward('a','account1',2)
        self.f.add('b','account1',5,'defeat',1003);self.reward('b','account1',0)
        r=self.report()
        self.assertEqual([(m['gain'],m['method']) for m in r['matches']],[(2,'결과 화면'),(0,'결과 화면')])
        self.assertEqual(r['summary']['account1']['total'],2)

    def test_balance_delta_remains_a_fallback_for_missing_result(self):
        self.f.add('a','account2',0,'defeat',2000)
        self.f.add('b','account2',5,'defeat',2003);self.reward('b','account2',0)
        a=self.h.matches()[0]
        self.assertEqual((a['gain'],a['source'],a['method']),(3,'실측','보유량 차이'))
        self.assertEqual(self.report()['summary']['account2']['today_loss_gain'],3)

    def test_unread_defeat_is_pending_and_does_not_claim_zero_or_current_balance(self):
        self.f.add('a','account3',0,'defeat',3000)
        r=self.report();m=r['matches'][0];s=r['summary']['account3']
        self.assertEqual(m['source'],'확인 대기');self.assertEqual(s['pending'],1)
        self.assertEqual(s['balance_pending'],1);self.assertIsNone(s['balance'])
        with patch.object(self.h,'report',return_value=r):
            self.assertIn('보상 확인 대기 1경기',self.h.text())
        self.reward('a','account3',3)
        self.assertEqual(self.report()['summary']['account3']['pending'],0)
        self.assertEqual(self.report()['summary']['account3']['total'],3)

    def test_cached_reward_cannot_cross_accounts_or_exceed_valid_range(self):
        self.f.add('a','account1',0,'defeat',1000)
        self.reward('a','account2',3)
        self.assertEqual(self.report()['summary']['account1']['pending'],1)
        for value in (-1,61):
            self.reward('a','account1',value)
            self.assertEqual(self.report()['summary']['account1']['total'],0)
            self.assertEqual(self.report()['summary']['account1']['pending'],1)

    def test_workbook_has_loss_subtotals_pending_and_per_match_basis(self):
        self.f.add('a','account1',0,'defeat',1000);self.reward('a','account1',2)
        self.f.add('b','account2',0,'defeat',2000)
        path=self.h.export_xlsx(self.f.dir/'loss.xlsx')
        with zipfile.ZipFile(path) as z:
            summary=z.read('xl/worksheets/sheet1.xml').decode('utf-8')
            detail=z.read('xl/worksheets/sheet5.xml').decode('utf-8')
        self.assertIn('오늘 패배 보상(합계 포함)',summary)
        self.assertIn('보상 확인 대기 경기',summary)
        self.assertIn('결과 화면',detail);self.assertIn('확인 대기',detail)

    def test_kakao_and_manager_stats_share_inclusive_total_and_pending_note(self):
        from swmanager.stats import today_rows
        self.f.add('a','account1',0,'defeat',1000);self.reward('a','account1',2)
        self.f.add('b','account2',0,'defeat',2000)
        r=self.report()
        log=SimpleNamespace(report=lambda:{},arena_medal_gains=lambda:{})
        manager=SimpleNamespace(honor=SimpleNamespace(report=lambda:r),cfg={'data_dir':str(self.f.dir)},workers=[])
        with patch('swmanager.battle_log.shared',return_value=log):rows,total,_=today_rows(manager)
        self.assertEqual(total,2)
        world={a:dict(values)['월드아레나'] for a,values in rows}
        self.assertIn('훈장 +2',world['account1']);self.assertIn('패배 보상 +2 포함',world['account1'])
        self.assertIn('보상 확인 대기 1경기',world['account2'])

    def test_result_sync_is_idempotent_and_replaces_pending_without_duplication(self):
        self.f.add('a','account1',0,'defeat',1000)
        crops=[Image.new('L',(280,198))]*2
        evidence=Mock(return_value=('0002.json','version1',crops))
        with patch('swmanager.honor_rewards.result_evidence',evidence),patch.object(self.h,'ocr',return_value=[2,2]) as ocr:
            self.assertEqual(self.h.sync_rewards(),1);self.assertEqual(self.h.sync_rewards(),0)
            ocr.assert_called_once()
        self.assertEqual(self.report()['summary']['account1']['total'],2)
        self.f.add('b','account1',5,'defeat',1002);self.reward('b','account1',0)
        self.assertEqual(self.report()['summary']['account1']['total'],2)

    def test_disagreeing_ocr_stays_pending_and_new_evidence_retries(self):
        self.f.add('a','account1',0,'defeat',1000)
        crops=[Image.new('L',(280,198))]*2
        evidence=Mock(return_value=('0002.json','version1',crops))
        with patch('swmanager.honor_rewards.result_evidence',evidence),patch.object(self.h,'ocr',return_value=[2,3]) as ocr:
            self.h.sync_rewards();self.h.sync_rewards();self.h.sync_rewards()
            self.assertEqual(ocr.call_count,2)
            self.assertEqual(self.report()['summary']['account1']['pending'],1)
            evidence.return_value=('0003.json','version2',crops);ocr.return_value=[3,3]
            self.h.sync_rewards()
        self.assertEqual(self.report()['summary']['account1']['total'],3)
        self.assertEqual(self.report()['summary']['account1']['pending'],0)

    def test_archived_or_failed_new_evidence_does_not_erase_verified_reward(self):
        self.f.add('a','account1',0,'defeat',1000);self.reward('a','account1',2)
        with patch('swmanager.honor_rewards.result_evidence',return_value=(None,'missing',None)):
            self.h.sync_rewards()
        crops=[Image.new('L',(280,198))]*2
        with patch('swmanager.honor_rewards.result_evidence',return_value=('0003.json','new',crops)),patch.object(self.h,'ocr',return_value=[None,None]):
            self.h.sync_rewards()
        self.assertEqual(self.report()['summary']['account1']['total'],2)

    def test_zero_needs_both_a_valid_zero_glyph_and_one_zero_ocr_read(self):
        root=ROOT/'data-runtime/world-arena-evidence'
        zero=root/'b9e92939ed274327a18b99f68e0e99ac/0088.jpg'
        positive=root/'08b4705341164a38a788db83b8e7d0c5/0078.jpg'
        if not zero.exists() or not positive.exists():self.skipTest('result evidence required')
        self.f.add('a','account1',0,'defeat',1000)
        self.f.add('b','account2',0,'defeat',2000)
        def evidence(folder,account,result,known=None):
            return 'result.json','version1',reward_crops(zero if account=='account1' else positive)
        with patch('swmanager.honor_rewards.result_evidence',side_effect=evidence),patch.object(self.h,'ocr',return_value=[None,0,None,0]):
            self.h.sync_rewards()
        by={m['account']:m for m in self.h.matches()}
        self.assertEqual(by['account1']['source'],'실측')
        self.assertEqual(by['account1']['gain'],0)
        self.assertEqual(by['account2']['source'],'확인 대기')


class EvidenceChecks(unittest.TestCase):
    def test_actual_positive_and_zero_panels_are_separate_from_points(self):
        root=ROOT/'data-runtime/world-arena-evidence'
        positive=root/'08b4705341164a38a788db83b8e7d0c5/0078.jpg'
        zero=root/'b9e92939ed274327a18b99f68e0e99ac/0088.jpg'
        if not positive.exists() or not zero.exists():self.skipTest('captured result evidence required')
        pc=reward_crops(positive);zc=reward_crops(zero)
        self.assertIsNotNone(pc);self.assertIsNotNone(zc)
        self.assertFalse(verified_zero(pc[1]));self.assertTrue(verified_zero(zc[1]))

    def test_unknown_or_incomplete_panel_is_never_a_zero_reward(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'unknown.jpg';Image.new('RGB',(1920,1080),'black').save(p)
            self.assertIsNone(reward_crops(p))
            Image.new('RGB',(1920,1080),'white').save(p)
            self.assertIsNone(reward_crops(p))

    def test_metadata_account_result_and_match_must_match(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)/'match';folder.mkdir()
            image=folder/'0002.jpg';Image.new('RGB',(1000,562),'black').save(image)
            meta=folder/'0002.json'
            cases=[{'account':'account2','stage':'result'},
                   {'account':'account1','stage':'result','frame':{'match_id':'other'}},
                   {'account':'account1','stage':'result','frame':{'match_id':'match','result':'victory'}}]
            for value in cases:
                meta.write_text(json.dumps(value),encoding='utf-8')
                with patch('swmanager.honor_rewards.reward_crops') as crop:
                    self.assertIsNone(result_evidence(folder,'account1','defeat')[2]);crop.assert_not_called()

    def test_unchanged_fingerprint_does_not_decode_or_ocr_again(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)/'match';folder.mkdir()
            (folder/'0002.json').write_text(json.dumps({'account':'account1','stage':'result'}),encoding='utf-8')
            Image.new('RGB',(1000,562)).save(folder/'0002.jpg')
            with patch('swmanager.honor_rewards.reward_crops',return_value=[object(),object()]) as crop:
                _,fingerprint,_=result_evidence(folder,'account1','defeat')
                crop.reset_mock();result_evidence(folder,'account1','defeat',fingerprint)
                crop.assert_not_called()
