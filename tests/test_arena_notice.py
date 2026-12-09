import unittest
import json
from pathlib import Path
from PIL import Image,ImageDraw
from swmanager.arena_notice import classify

def line(text,x,y,w=200,h=18):
    return {'text':text,'words':[{'text':text,'x':x,'y':y,'width':w,'height':h}]}

class ArenaNoticeTests(unittest.TestCase):
    def test_real_normal_arena_warning_ocr_square_and_checked_state(self):
        root=Path(__file__).resolve().parents[1]/'qa-native/world-arena-20261031'
        lines=json.loads((root/'normal-warning-ocr.json').read_text(encoding='utf-8'))
        for name,checked in (('account3-warning-current.jpg',False),('account3-warning-checked.jpg',True)):
            f=classify(Image.open(root/name).resize((1000,562)),lines)
            self.assertEqual(f['today_checked'],checked)
            self.assertTrue(390<f['close_xy'][0]<430)
    def fixture(self,checked=False):
        im=Image.new('RGB',(1000,562),(30,20,15));d=ImageDraw.Draw(im)
        d.rectangle((301,318,322,339),outline=(220,210,180),width=2)
        if checked:d.line((306,329,311,334,318,323),fill=(230,210,50),width=3)
        lines=[line('룬 또는 아티팩트를 장착하지 않은 몬스터가 있습니다',260,180,450),
               line('오늘 하루동안 보지 않기',332,320),line('확인',480,420,40)]
        return im,lines

    def test_checkbox_off_and_on_separately(self):
        for checked in (False,True):
            im,lines=self.fixture(checked);f=classify(im,lines)
            self.assertEqual(f.get('today_checked'),checked)
            self.assertEqual(f['close_xy'],[500,429])
    def test_incomplete_engraving_checks_today_before_yes(self):
        for checked in (False,True):
            im,lines=self.fixture(checked)
            lines[0]=line('룬/아티팩트를 전부 각인하지 않은 몬스터가 있습니다',260,180,450)
            lines[-1]=line('예',410,420,30)
            lines.append(line('아니요',590,420,60))
            f=classify(im,lines)
            self.assertEqual(f['today_checked'],checked)
            self.assertEqual(f['close_xy'],[425,429])
    def test_absent_incomplete_and_purchase_never_dismissed(self):
        im,lines=self.fixture()
        for altered in ([],lines[:1],lines[1:],lines+[line('90 크리스탈 구매',250,230)],lines+[line('매크로 인증',250,230)],lines+[line('예',600,420,30)]):
            self.assertEqual(classify(im,altered),{})
        im=Image.new('RGB',im.size,(30,20,15));self.assertEqual(classify(im,lines),{})

if __name__=='__main__':unittest.main()
