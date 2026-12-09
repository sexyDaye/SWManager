import json, random, threading, time, unittest
from pathlib import Path
from PIL import Image
import numpy as np
from swmanager.vision import Recognizer
from swmanager.numeric import read_number, read_energy
from swmanager.remote import SkillServer, skill_response
from swmanager.reports import format_report

class NumericReportTests(unittest.TestCase):
    def test_real_failure_capture_for_every_account(self):
        for n in (1,2,3):
            r=Recognizer(f'profiles/account{n}.json')
            shop=r.recognize(Image.open('tests/fixtures/shop96.png'))
            self.assertEqual(shop.state,'shop')
            self.assertEqual(shop.facts['energy'],'96')
            self.assertEqual(shop.facts['balance'],'33352')
            battle=r.recognize(Image.open('tests/fixtures/battle169.png'))
            self.assertEqual(battle.facts['energy'],'169')

    def test_all_digits_and_one_to_five_digit_layouts(self):
        r=Recognizer('profiles/account2.json')
        bank=r.energy_bank
        def draw(text):
            out=Image.new('RGB',(len(text)*25+8,40),(50,30,18))
            for i,c in enumerate(text):
                glyph=np.array(bank[c][0],dtype=np.uint8)*255
                out.paste(Image.fromarray(glyph).convert('RGB'),(4+i*25,4))
            return out
        rng=random.Random(27)
        values=[str(i) for i in range(10)]+[str(i)*5 for i in range(1,10)]
        values += [str(rng.randint(10**(length-1),10**length-1)) for length in range(2,6) for _ in range(8)]
        for value in values:
            self.assertEqual(read_number(draw(value),bank,.85),int(value),value)
            self.assertEqual(read_energy(draw(value+'/99999'),bank,.85),int(value),value)
        self.assertEqual(read_number(draw('33,226'),bank,.85),33226)
        self.assertIsNone(read_energy(draw('123456/99999'),bank,.85))

    def test_missing_energy_has_an_explicit_label(self):
        s={'name':'2番','state':'running','paused':False,'last_seen':time.time(),'energy':None,'progress':{}}
        self.assertIn('번개 미확인',format_report([s]))
        s.update(energy=2306,energy_updated=time.time()-100)
        self.assertIn('2,306 (1분 전)',format_report([s]))   # 2026-11-11 compact report uses separators

    def test_image_card_keeps_menu_and_does_not_expose_skill_secret(self):
        card={'title':'현황','thumbnail':{'imageUrl':'https://example.com/reports/random.png'}}
        response=skill_response(card)
        self.assertEqual(response['template']['outputs'][0]['basicCard'],card)
        self.assertEqual(len(response['template']['quickReplies']),2)

    def test_report_url_is_random_and_expires(self):
        from types import SimpleNamespace
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'card.png';Image.new('RGB',(10,10)).save(p)
            server=SkillServer(SimpleNamespace(),'s'*32,['owner'],'bot')
            a=server.publish_image(p,'https://example.com')
            b=server.publish_image(p,'https://example.com')
            self.assertNotEqual(a,b)
            self.assertNotIn('s'*32,a)
            self.assertNotIn(str(p),a)
            server.images={k:(0,v[1]) for k,v in server.images.items()}
            server.publish_image(p,'https://example.com')
            self.assertEqual(len(server.images),1)

    def test_welcome_does_not_execute_and_preserves_owner_checks(self):
        from types import SimpleNamespace
        called=[]
        server=SkillServer(SimpleNamespace(handle=lambda *args:called.append(args)),'s'*32,['owner'],'bot')
        body={'bot':{'id':'bot'},'userRequest':{'user':{'id':'owner'},'block':{'name':'웰컴 블록'},'utterance':'임의 발화'}}
        text,status=server.handle('/kakao/skill/'+'s'*32,body)
        self.assertEqual(status,200);self.assertEqual(called,[])
        body['userRequest']['user']['id']='stranger'
        self.assertEqual(server.handle('/kakao/skill/'+'s'*32,body)[1],403)
