"""Challenge end/quota dialogs: OCR words bind their own confirm control."""
from concurrent.futures import ThreadPoolExecutor
import time
import numpy as np
from PIL import Image
from swmanager.daily_missions import ocr_lines

def bounds(line):
    words=line.get('words',[])
    if not words:return None
    return [min(w['x'] for w in words),min(w['y'] for w in words),
            max(w['x']+w['width'] for w in words),max(w['y']+w['height'] for w in words)]

def classify(lines):
    titles=[];buttons=[];alltext=''.join(l.get('text','').replace(' ','') for l in lines)
    for line in lines:
        text=line.get('text','').replace(' ','');box=bounds(line)
        if not box:continue
        x,y,x2,y2=box;cx=(x+x2)/2;cy=(y+y2)/2
        if 280<cx<720 and 90<cy<360 and '챌린지' in text and '종료' in text:titles.append(box)
        if 280<cx<720 and 290<cy<520 and text in ('확인','닫기'):buttons.append(box)
    # 2026-11-19 account1: the real dialog ('오늘 도전 가능 횟수를 모두 사용하였습니다.')
    # has no '챌린지' word; it is only checked while a challenge owns the screen.
    # 2026-11-20 21:25 account2: SWC Special Battle after 20 matches says
    # 'SWC 스페셜 배틀 출전권이 부족합니다.' -> same exhausted path (confirm, close, normal management).
    if ((any(w in alltext for w in ('도전횟수','도전가능횟수','10회'))
            and any(w in alltext for w in ('모두사용','모두소진','더이상','남아있지않','없습니다','부족합니다')))
            or ('출전권' in alltext and any(w in alltext for w in ('부족','없습니다','모두사용')))):
        controls={}
        if len(buttons)==1:
            b=buttons[0];controls={'confirm_quota':[(b[0]+b[2])/2,(b[1]+b[3])/2]}
        return {'stage':'challenge_exhausted','verified':True,'text':alltext,'controls':controls}
    if len(titles)==1 and len(buttons)==1:
        b=buttons[0]
        return {'stage':'challenge_end_notice','stage_id':'challenge_end_notice','verified':True,
                'text':alltext,'proof_boxes':[titles[0],b],
                'controls':{'confirm_end_notice':[(b[0]+b[2])/2,(b[1]+b[3])/2]}}
    return None

class NoticeReader:
    def __init__(self):
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='challenge-notice')
        self.job=None;self.started=0;self.source=None;self.facts=None
    def check(self,image):
        im=image.convert('RGB').resize((1000,562));now=time.monotonic()
        if self.job and self.job.done():
            try:self.facts=classify(self.job.result())
            except Exception:self.facts=None
            self.job=None
        if self.facts:
            if self.facts['stage']=='challenge_exhausted':
                if np.abs(np.asarray(im,float)-np.asarray(self.source,float)).mean()<8:
                    f=dict(self.facts);f['controls']={k:[round(p[0]*image.width/1000),round(p[1]*image.height/562)] for k,p in f['controls'].items()};return f
                self.facts=None
        if self.facts:
            for box in self.facts['proof_boxes']:
                box=tuple(map(round,box))
                if np.abs(np.asarray(im.crop(box),float)-np.asarray(self.source.crop(box),float)).mean()>7:
                    self.facts=None;break
            else:
                f=dict(self.facts);x,y=f['controls']['confirm_end_notice']
                f['controls']={'confirm_end_notice':[round(x*image.width/1000),round(y*image.height/562)]}
                return f
        if self.job is None and now-self.started>3:
            self.source=im.copy();self.job=self.pool.submit(ocr_lines,im);self.started=now
        return None
