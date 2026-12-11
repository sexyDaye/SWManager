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
    def test_unread_yes_is_the_mirror_of_no(self):
        """2026-12-11 09:13 account3 (칸다소바): OCR read '아니오' but not the one-character '예' (Arena paused)."""
        im,lines=self.fixture()
        d=ImageDraw.Draw(im)
        for x0 in (344,521):d.rectangle((x0,417,x0+135,474),fill=(225,175,70))     # the two gold buttons
        lines[0]=line('룬/아티팩트를 전부 각인하지 않은 몬스터가 있습니다',260,180,450)
        lines[-1]=line('아니오',560,437,57)
        f=classify(im,lines)
        self.assertEqual(f['close_xy'],[411.5,446.0])
        plain=Image.new('RGB',im.size,(30,20,15));ImageDraw.Draw(plain).rectangle((301,318,322,339),outline=(220,210,180),width=2)
        ImageDraw.Draw(plain).rectangle((521,417,656,474),fill=(225,175,70))      # no button on the left: no tap
        self.assertEqual(classify(plain,lines),{})
    def test_real_engraving_notice_without_yes_ocr(self):
        root=Path(__file__).resolve().parents[1]/'evidence/arena-notice-20261211'
        if not (root/'unchecked.png').is_file():self.skipTest('local pause screenshots')
        for name,checked in (('unchecked.png',False),('checked.png',True)):
            self.real_notice(root/name,checked)
    def real_notice(self,shot,checked):
        from swmanager.daily_missions import ocr_lines
        im=Image.open(shot).convert('RGB').resize((1000,562),Image.Resampling.LANCZOS)
        lines=ocr_lines(im)                                   # the real Windows OCR (no '예' line)
        self.assertNotIn('예',[l['text'].replace(' ','') for l in lines])
        f=classify(im,lines)
        # 09:20: the checked state (check mark over the square's border) was unknown again
        self.assertEqual((f.get('state'),f.get('today_checked')),('arena_notice',checked),shot.name)
        self.assertTrue(395<f['close_xy'][0]<430)
    def test_absent_incomplete_and_purchase_never_dismissed(self):
        im,lines=self.fixture()
        for altered in ([],lines[:1],lines[1:],lines+[line('90 크리스탈 구매',250,230)],lines+[line('매크로 인증',250,230)],lines+[line('예',600,420,30)]):
            self.assertEqual(classify(im,altered),{})
        im=Image.new('RGB',im.size,(30,20,15));self.assertEqual(classify(im,lines),{})

if __name__=='__main__':unittest.main()
