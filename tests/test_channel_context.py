import json,time,unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image,ImageOps
import test_remote_and_images as fixture
from swmanager.reports import account_summary
from swmanager.vision import Recognizer,Observation
from swmanager.dimension_drops import Catalog,KINDS
from swmanager.dimension import REGIONS

class ChannelContextTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.RemoteTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.c=self.f.commands;self.w=self.f.w

    def test_full_read_only_menu_journey_and_legacy_refresh_never_queue_or_touch_game(self):
        texts=['1번 현황','1번 전투 메뉴','1번 차원 메뉴','1번 차원 정보 메뉴','1번 차원 정보 메뉴 2','1번 차원 전투 메뉴','1번 차원 전투 메뉴 2','1번 차원 재수집 메뉴','1번 차원 드롭 갱신']
        texts += ['1번 차원 '+v[0]+' 드롭' for v in REGIONS.values()]
        for text in texts:
            reply=self.c.handle('owner',text)
            self.assertLessEqual(len(reply['template']['quickReplies']),6,text)
        self.assertEqual(self.c.db.execute('SELECT count(*) FROM commands').fetchone()[0],0)
        self.assertEqual(self.f.f.adb.taps,[])
        lookup=str(self.c.handle('owner','1번 차원 인페라스 드롭'))
        self.assertIn('다른 지역 룬 보기',lookup);self.assertIn('이 지역 30회 시작',lookup);self.assertNotIn('재수집 메뉴',lookup)
        self.assertNotIn('화면 수집 시작',lookup)
        start=str(self.c.handle('owner','1번 차원 재수집 메뉴'))
        self.assertIn('사냥이 중단',start);self.assertIn('화면 수집 시작',start)

    def test_callback_request_returns_honest_receipt_with_result_button(self):
        reply=self.c.handle('owner','1번 차원 화면 수집 시작','https://bot-api.kakao.com/callback')
        self.assertNotIn('useCallback',reply);self.assertFalse(self.c.callbacks)
        self.assertIn('아직 실행 완료가 아닙니다',str(reply));self.assertIn('결과 조회',str(reply))
        self.assertNotIn('보내드립니다',str(reply));self.assertEqual(self.f.f.adb.taps,[])
        result=self.c.handle('owner','결과 조회')
        self.assertIn('실행 대기',str(result));self.assertNotIn('dimension:scanall',str(result))

    def test_scan_result_is_completed_only_after_exit_and_catalog_verification(self):
        cycle=self.w.dimension_cycle;cycle.start('all');cycle.task.update(inspect_only=True,phase='exit_route',sale_verified=True)
        calls=[];cycle.track_scan('scan',lambda *a:calls.append(a))
        self.assertFalse(calls)
        for k in REGIONS:
            for kind in KINDS:Catalog(self.w.cfg['data_dir']).record(k,kind,['격노'],'test-consensus')
        cycle.decide(Observation('dimension_world',{},{}));self.assertFalse(calls)
        cycle.decide(Observation('dungeon_world',{},{}))
        self.assertEqual(calls[0][1],'succeeded');self.assertIn('6/6',calls[0][2])
        self.assertFalse(cycle.active);self.assertEqual(self.f.f.adb.taps,[])

    def test_selected_region_thirty_runs_uses_sale_and_return_instead_of_leaving_result_unowned(self):
        c=self.w.dimension_cycle;c.start('karzhan')
        c.decide(Observation('dimension_finished',{'region':'karzhan','stage':5,'count':30,'complete_verified':True,'red_energy':100},{}))
        self.assertTrue(c.active);self.assertTrue(c.exiting)
        self.assertEqual(c.task['completed'],{'karzhan':30})
        self.assertEqual(c.task['exit_reason'],'selected_batch_complete')

    def test_native_return_to_cairos_classifies_before_any_action(self):
        root=Path(__file__).resolve().parents[1]
        raw=Image.open(root/'qa-native/channel-context/account2-return.png').convert('RGB')
        r=Recognizer(root/'profiles/account2.json')
        for size in (raw.size,(1280,720),(1920,1080)):
            o=r.recognize(raw.resize(size,Image.Resampling.LANCZOS))
            self.assertEqual(o.state,'dungeon_list');self.assertEqual(o.facts['dungeon'],'giant')
        self.assertEqual(self.f.f.adb.taps,[])

    def test_resource_wait_requires_actual_usable_energy_or_five_wings_and_respects_manual_pause(self):
        self.w.cfg['auto_initial_dragon']=True
        for energy,wings,manual,eligible in [(3,4,False,False),(8,4,False,False),(9,4,False,True),(3,5,False,True),(3,10,True,False)]:
            self.w.reason='Insufficient crystals';self.w.paused.set();self.w.next_recovery_check=0
            self.w.recovery_signature=None;self.w.recovery_streak=0
            self.w.store.flag(self.w.id,'manual_pause',manual)
            self.f.f.rec.observation=Observation('dungeon_home',{'menu':'repeat','energy':energy,'wings':wings},{})
            self.w.check_recovery(100);self.w.check_recovery(101)
            self.assertEqual(not self.w.paused.is_set(),eligible,(energy,wings,manual))
        self.assertEqual(self.f.f.adb.taps,[])

    def test_report_separates_collection_from_battle_and_resource_wait(self):
        now=time.time();base={'id':'account1','name':'1번 계정','state':'dimension_drop_sets','last_seen':now,'dimension':{'enabled':True,'inspect_only':True,'regions':list(REGIONS),'index':2,'red_energy':70}}
        s=account_summary(base,now)
        self.assertEqual(s['badge'],'정보 수집 중');self.assertIn('전투 없음',s['title']);self.assertIn('3 / 6개 지역',s['progress']);self.assertIsNone(s['bar'])
        s=account_summary({'id':'account1','state':'dungeon_home','last_seen':now,'paused':True,'reason':'Insufficient crystals'},now)
        self.assertEqual(s['badge'],'자원 회복 대기');self.assertIn('날개 5개',s['progress'])

    def test_native_home_yellow_energy_is_read_separately_from_red(self):
        from swmanager.tower_text import read
        root=Path(__file__).resolve().parents[1]
        raw=Image.open(root/'qa-native/channel-context/account1-home.png').convert('RGB')
        norm=raw.resize((1000,562),Image.Resampling.LANCZOS);box=(874,9,989,32)
        native=raw.crop([round(v*raw.size[i%2]/(1000,562)[i%2]) for i,v in enumerate(box)])
        normal=norm.crop(box)
        self.assertEqual(read([*[ImageOps.grayscale(c).point(lambda p:255 if p>170 else 0).resize((c.width*4,c.height*4),Image.Resampling.BICUBIC) for c in (native,normal)]],'home_yellow_energy'),{'energy':6})
        r=Recognizer(root/'profiles/account1.json')
        for _ in range(100):
            facts=r.dimension.home_resources(raw,norm,{})
            if 'energy' in facts and 'red_energy' in facts:break
            time.sleep(.1)
        self.assertEqual(facts,{'energy':6,'red_energy':71})

    def test_arena_task_does_not_look_blocked_by_unrelated_crystal_flag(self):
        s=account_summary({'id':'account1','state':'unknown','last_seen':time.time(),'arena_phase':'drain','reason':'crystal_recharge_blocked'})
        self.assertEqual(s['title'],'아레나 날개 소모 중')
        self.assertNotIn('크리스탈',s['note'])

    def test_arena_victory_requires_three_text_anchors_across_scene_and_resize(self):
        root=Path(__file__).resolve().parents[1]
        raw=Image.open(root/'qa-native/channel-context/account1-arena-last.png').convert('RGB')
        r=Recognizer(root/'profiles/account1.json')
        for size in (raw.size,(1280,720),(1920,1080)):
            result=r.recognize(raw.resize(size,Image.Resampling.LANCZOS))
            self.assertEqual(result.state,'arena_victory')
        for bounds in ((347,64,652,117),(461,123,539,151),(470,187,530,217)):
            im=raw.resize((1000,562),Image.Resampling.LANCZOS);im.paste((0,0,0),bounds)
            self.assertNotEqual(r.recognize(im).state,'arena_victory')

    def test_native_timer_facility_requires_body_and_event_rim(self):
        root=Path(__file__).resolve().parents[1]
        raw=Image.open(root/'qa-native/channel-context/account1-return-home.png').convert('RGB')
        r=Recognizer(root/'profiles/account1.json')
        for size in (raw.size,(1280,720),(1920,1080)):
            im=raw.resize(size,Image.Resampling.LANCZOS).resize((1000,562),Image.Resampling.LANCZOS)
            self.assertTrue(r.arena.locate_facility(im))
        for box in ((600,305,700,370),(630,225,678,270)):
            im=raw.resize((1000,562),Image.Resampling.LANCZOS);im.paste((0,0,0),box)
            self.assertIsNone(r.arena.locate_facility(im))
