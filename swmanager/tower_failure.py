"""Recognize a verified Trial defeat and its actual retry control, asynchronously."""
import json,re,time,tempfile,subprocess
from pathlib import Path
import numpy as np
import cv2
from PIL import Image,ImageOps
from .tower_text import POOL,SLOTS

def parse_failure(lines,size,*,dimension=False):
    rows=[]
    for line in lines:
        text=re.sub(r'\s+','',line.get('text',''))
        words=line.get('words',[])
        if not text or not words:continue
        x=min(w['x'] for w in words);y=min(w['y'] for w in words)
        r=max(w['x']+w['width'] for w in words);b=max(w['y']+w['height'] for w in words)
        box=[round(v*(1000,562)[i%2]/size[i%2]) for i,v in enumerate((x,y,r,b))]
        rows.append((text,box))
    def one(pattern):
        matches=[row for row in rows if re.search(pattern,row[0],re.I)]
        return matches[0] if len(matches)==1 else None
    if dimension:
        from .dimension import REGIONS
        pattern='|'.join(re.escape(name.replace(' ',''))+r'[-:]?5단계' for _,name in REGIONS.values())
        trial=one(pattern)
    else:trial=one(r'시험의?탑')
    defeat=one(r'DEFEAT|패배|전투실패')
    retry=one(r'(?:다시하기|재도전|다시도전|전투준비)');leave=one(r'^(?:그만하기|나가기|돌아가기|던전선택)$')
    if not all((trial,defeat,retry,leave)):return None
    if retry[1][1]<180 or leave[1][1]<180:return None
    x,y,r,b=retry[1]
    if dimension:
        regions=[key for key,(_,name) in REGIONS.items() if re.search(re.escape(name.replace(' ',''))+r'[-:]?5단계',trial[0])]
        if len(regions)!=1:return None
        return {'state':'dimension_defeat','region':regions[0],'stage':5,'failure_verified':True,
                'retry_xy':[(x+r)//2,(y+b)//2]},[row[1] for row in (trial,defeat,retry,leave)]
    result={'state':'tower_defeat','failure_verified':True,'retry_xy':[(x+r)//2,(y+b)//2]}
    floor=re.search(r'시험의?탑[-:]?(\d{1,3})층',trial[0])
    if floor and 1<=int(floor[1])<=100:result['failed_floor']=int(floor[1])
    mode=re.search(r'\((Normal|Hard)\)',trial[0],re.I)
    if mode:result['mode']=mode[1].lower()
    return result,[row[1] for row in (trial,defeat,retry,leave)]

def read_failure(images,*,dimension=False):
    source=Path(__file__).with_name('windows_ocr.ps1').read_text(encoding='utf8');results=[]
    with tempfile.TemporaryDirectory(prefix='sw-trial-defeat-') as directory:
        for i,im in enumerate(images):
            path=Path(directory)/f'{i}.png';im.save(path)
            cmd=source.replace('param([Parameter(Mandatory=$true)][string]$ImagePath)',"$ImagePath='"+str(path).replace("'","''")+"'",1)
            run=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',cmd],capture_output=True,timeout=8,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if run.returncode:return None
            result=parse_failure(json.loads(run.stdout.decode('utf-8-sig')),im.size,dimension=dimension)
            if not result:return None
            results.append(result)
    a,b=results[0][0],results[1][0]
    if dimension and (a.get('region'),a.get('stage'))!=(b.get('region'),b.get('stage')):return None
    if max(abs(x-y) for x,y in zip(a['retry_xy'],b['retry_xy']))>8:return None
    for key in ('failed_floor','mode'):
        if a.get(key)!=b.get(key):a.pop(key,None)
    if any(max(abs(a-b) for a,b in zip(left,right))>8 for left,right in zip(results[0][1],results[1][1])):return None
    return results[0]

class FailureVision:
    def __init__(self,dimension=False):self.job=None;self.frame=None;self.result=None;self.next_probe=0;self.dimension=dimension

    def facts(self,image,normalized):
        if self.job is not None:
            if not self.job.done():return {}
            try:self.result=self.job.result()
            except (OSError,ValueError,subprocess.TimeoutExpired):self.result=None
            self.job=None
        if self.result:
            facts,boxes=self.result
            # Recheck the four actual text areas on every fresh frame; OCR of
            # an earlier screen cannot authorize an input on a later screen.
            for box in boxes:
                box=[max(0,box[0]-2),max(0,box[1]-2),min(1000,box[2]+2),min(562,box[3]+2)]
                a=np.asarray(normalized.crop(box).convert('L'),dtype=float)
                b=np.asarray(self.frame.crop(box).convert('L'),dtype=float)
                if not a.size or np.mean(np.abs(a-b))>12:break
            else:return dict(facts)
            self.result=None
        if time.monotonic()<self.next_probe:return {}
        a=np.asarray(normalized.crop((200,45,800,210))).astype(int)
        red=(a[...,0]>140)&(a[...,0]>a[...,1]*1.35)
        pale=(a.min(axis=2)>160)&(a.max(axis=2)-a.min(axis=2)<85)
        edges=cv2.Canny(np.asarray(normalized.crop((200,45,800,210)).convert('L')),60,140)
        if red.sum()<500 and pale.sum()<700 and np.count_nonzero(edges)<1200:return {}
        if not SLOTS.acquire(blocking=False):return {}
        self.next_probe=time.monotonic()+5;self.frame=normalized.copy()
        scale=min(2,3800/max(image.size))
        self.job=POOL.submit(read_failure,[image.resize((round(image.width*scale),round(image.height*scale)),Image.Resampling.LANCZOS),ImageOps.grayscale(normalized).resize((3000,1686),Image.Resampling.LANCZOS)],dimension=self.dimension)
        self.job.add_done_callback(lambda future:SLOTS.release())
        return {}
