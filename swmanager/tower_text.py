"""Bounded, asynchronous local OCR for previously unseen Trial fonts.

Never blocks the rapid screen loop. Two original/normalized observations must
agree; OCR can supply telemetry, never a guessed purchase or selection.
"""
from concurrent.futures import ThreadPoolExecutor
from collections import OrderedDict
from pathlib import Path
import hashlib,json,re,subprocess,tempfile,os
import threading
from PIL import Image,ImageOps
import numpy as np

POOL=ThreadPoolExecutor(max_workers=2,thread_name_prefix='tower-text')
SLOTS=threading.BoundedSemaphore(2)
# Accepted labels, never a dungeon-to-set mapping. Unknown OCR stays unverified.
SET_LABELS=set('활력 맹공 신속 칼날 격노 절망 집중 인내 수호 의지 응보 반격 폭주 흡혈 파괴 보호 투지 결의 고양 명중 근성 봉인 무형'.split())

def parse(text,kind):
    raw=text
    if kind=='tower_charge_price':
        compact=re.sub(r'\s+','',text)
        match=re.fullmatch(r'(?:크리스탈)?(\d{1,3})에구입하시겠습니까[?？]?',compact)
        return {'price':int(match[1])} if match else None
    if kind=='arena_refresh_wait':
        compact=re.sub(r'\s+','',text)
        match=re.fullmatch(r'(?:리스트갱신\()?([0-2]?\d):([0-5]\d)\)?',compact)
        if not match:return None
        seconds=int(match[1])*60+int(match[2])
        return {'refresh_wait_seconds':seconds} if 0<=seconds<=120 else None
    text=re.sub(r'\s+','',text)
    if kind == 'scout_chaos_five':
        return {'raid': 'chaos', 'difficulty': 5} if re.fullmatch(r'혼돈의마수[·:()\-]*5단계', text) else None
    if kind == 'scout_eight_cost':
        match = re.fullmatch(r'8시간\D{0,2}(\d{1,3})', text)
        return {'hours': 8, 'cost': int(match[1])} if match and 1 <= int(match[1]) <= 500 else None
    if kind=='exploration_running':
        if ('탐색전투' not in text or not any(word in text for word in ('남은','진행중','전투종료'))
                or any(word in text for word in ('전투결과','종료되었습니다','구입','구매','크리스탈'))):return None
        # 2026-11-12: search the spaced OCR text. With spaces removed the timer
        # '08:00:00' ran into the next value ('사용 에너지 0') and never matched.
        values=re.findall(r'(?<!\d)0?([0-8]):([0-5]\d):([0-5]\d)(?!\d)',raw)
        if len(values)!=1:return None
        h,m,s=map(int,values[0]);seconds=h*3600+m*60+s
        return {'remaining_seconds':seconds} if 0<seconds<=28800 else None
    if kind in {'dimension_sets','dimension_set_labels'}:
        if kind=='dimension_sets' and '5단계' not in text:return None
        text=text.replace('5단계','',1)
        items=re.findall(r'([가-힣]+)\(([246])세트\)',text)
        if not items or len(items)!=len(re.findall(r'세트',text)) or len({name for name,_ in items})!=len(items):return None
        if any(name not in SET_LABELS for name,_ in items):return None
        result={'sets':[name for name,_ in items]}
        if kind=='dimension_sets':result['stage']=5
        return result
    if kind in {'home_red_energy','home_yellow_energy'}:
        ratio=re.fullmatch(r'([\d,]{1,7})/([\d,]{1,7})',text)
        if not ratio:return None
        from .numeric import _number
        current,maximum=(_number(x) for x in ratio.groups())
        return {('red_energy' if kind=='home_red_energy' else 'energy'):current} if type(current) is int and type(maximum) is int and 0<=current<100000 and 1<=maximum<100000 else None
    if kind=='dimension_cost':
        cost=re.fullmatch(r'5[xX×](10|30)',text)
        return {'red_cost':5,'repeat':int(cost[1])} if cost else None
    if kind in {'dimension_title','dimension_region'}:
        from .dimension import REGIONS
        found=[]
        for key,(name,guardian) in REGIONS.items():
            if kind=='dimension_region':
                if text=='차원'+name:found.append({'region':key})
            elif re.fullmatch(re.escape(guardian.replace(' ',''))+r'[-:·]?5단계',text):
                found.append({'region':key,'stage':5})
        return found[0] if len(found)==1 else None
    pattern={'stage':r'Stage(\d{1,3})','preparation':r'시험의?탑[-:](\d{1,3})층','result':r'시험의?탑(\d{1,3})층\((Normal|Hard)\)'}[kind]
    matches=re.findall(pattern,text,re.I)
    if len(matches)!=1:return None
    value=matches[0]
    floor=int(value if kind!='result' else value[0])
    if not 1<=floor<=100:return None
    return {'floor':floor} if kind!='result' else {'cleared_floor':floor,'mode':value[1].lower()}

def read(crops,kind):
    results=[]
    source=Path(__file__).with_name('windows_ocr.ps1').read_text(encoding='utf-8')
    with tempfile.TemporaryDirectory(prefix='summoners-tower-') as directory:
        for i,im in enumerate(crops):
            path=Path(directory)/f'{i}.png';im.save(path)
            command=source.replace('param([Parameter(Mandatory=$true)][string]$ImagePath)',"$ImagePath='"+str(path).replace("'","''")+"'",1)
            r=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',command],capture_output=True,timeout=8,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if r.returncode:return None
            result=parse(' '.join(line['text'] for line in json.loads(r.stdout.decode('utf-8-sig'))),kind)
            if not result:return None
            results.append(result)
    return results[0] if results[0]==results[1] else None

class TowerText:
    def __init__(self):self.jobs=OrderedDict()

    def facts(self,image,normalized,box,kind):
        if os.name!='nt':return {}
        native=image.crop([round(v*image.size[i%2]/(1000,562)[i%2]) for i,v in enumerate(box)])
        crop=normalized.crop(box)
        if kind in {'dimension_sets','dimension_set_labels'}:
            # Keep the OCR job stable while the mouse glow/underlying village
            # animates. The name/description column is opaque and stationary.
            a=np.asarray(crop.crop((80,48,260,375))).astype(int)
            signature=((a.min(2)>145)&(a.max(2)-a.min(2)<85)).tobytes()
        elif kind in {'home_red_energy','home_yellow_energy'}:
            a=np.asarray(crop).astype(int)
            signature=((a.min(2)>145)&(a.max(2)-a.min(2)<85)).tobytes()
        elif kind=='stage':
            a=np.asarray(crop).astype(int)
            # Gold stage digits remain fixed while the translucent background
            # moves. Hash the digits, so animation cannot starve a finished read.
            signature=((a[...,0]>160)&(a[...,1]>90)&(a[...,2]<135)&(a[...,0]>a[...,1]*1.12)).tobytes()
        else:signature=native.tobytes()+crop.tobytes()
        key=(kind,hashlib.sha256(signature).digest())
        if key not in self.jobs:
            # Only one incomplete read per recognizer. Animated frames cannot
            # create an unbounded queue of OCR requests.
            if any(not job.done() for job in self.jobs.values()):return {}
            if not SLOTS.acquire(blocking=False):return {}
            crops=[native.resize((native.width*2,native.height*2),Image.Resampling.LANCZOS),ImageOps.grayscale(crop).resize((crop.width*3,crop.height*3),Image.Resampling.LANCZOS)]
            if kind in {'home_red_energy','home_yellow_energy'}:
                # Isolate white glyphs so the dark outline cannot join the
                # slash into a '1'. Both source ratios must still agree.
                crops=[ImageOps.grayscale(c).point(lambda p:255 if p>170 else 0).resize((c.width*4,c.height*4),Image.Resampling.BICUBIC) for c in (native,crop)]
            if kind=='dimension_set_labels':
                # Isolate all five label rows. Descriptions must not become a
                # prefix of the next set name when OCR removes line breaks.
                crops=[]
                for source,scale in ((native,2),(crop,3)):
                    atlas=Image.new('RGB',(265,245),(54,36,24))
                    for row in range(5):
                        bounds=(82,50+70*row,337,85+70*row)
                        part=source.crop([round(v*source.size[i%2]/(371,391)[i%2]) for i,v in enumerate(bounds)])
                        atlas.paste(part.resize((255,35),Image.Resampling.LANCZOS),(5,5+48*row))
                    crops.append(atlas.resize((atlas.width*scale,atlas.height*scale),Image.Resampling.LANCZOS))
            if kind=='preparation':
                # Gold fill and dark outline confuse OCR on small windows.
                # Isolate the outline before scaling; both original and
                # normalized title readings must still agree exactly.
                crops=[ImageOps.grayscale(c).point(lambda p:0 if p<150 else 255).resize((c.width*3,c.height*3),Image.Resampling.LANCZOS) for c in (native,crop)]
            self.jobs[key]=POOL.submit(read,crops,kind)
            self.jobs[key].add_done_callback(lambda future:SLOTS.release())
            while len(self.jobs)>32:self.jobs.popitem(last=False)
        job=self.jobs[key]
        if not job.done():return {}
        try:return job.result() or {}
        except (OSError,ValueError,subprocess.TimeoutExpired):return {}
