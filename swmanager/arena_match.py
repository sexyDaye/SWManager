"""Arena '대전' list reader (user rule 2026-11-10).

After the crystal rivals, the remaining wings go to real users whose defence
has three or fewer monsters. Screens captured on account1, 1920x1080:
evidence/arena-match-20261110/. The '즉시 갱신 (크리스탈 10)' button of the
refresh dialog is never a control here: only its X is exposed.
"""
import json
import time
from pathlib import Path
import cv2
import numpy as np
from PIL import Image

SIZE=(1000,562)


class MatchVision:
    def __init__(self,directory):
        self.root=Path(directory)/'templates/arena/match'
        path=self.root/'match.json'
        self.spec=json.loads(path.read_text(encoding='utf8')) if path.exists() else {}
        self.templates={k:np.asarray(Image.open(self.root/(k+'.png')).convert('RGB'),dtype=np.float32)
                        for k in self.spec.get('anchors',{})}

    def score(self,im,key,roi=None,margin=5):
        a=self.spec['anchors'][key];x1,y1,x2,y2=roi or a['roi']
        region=np.asarray(im.crop((x1-margin,y1-margin,x2+margin,y2+margin)),dtype=np.float32)
        needle=self.templates[key];h,w=needle.shape[:2]
        _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(region,needle,cv2.TM_SQDIFF))
        actual=region[y:y+h,x:x+w]
        score=1-float(np.mean(np.abs(actual-needle)))/255
        return max(score,1-float(np.mean(np.abs(cv2.GaussianBlur(actual,(3,3),0)-cv2.GaussianBlur(needle,(3,3),0))))/255)

    def hit(self,im,key,roi=None):
        return self.score(im,key,roi)>=self.spec['anchors'][key]['threshold']

    def refresh_clock(self,im,raw=None):
        """Read one captured countdown asynchronously; preserve its capture time.

        The changing digits must not replace a running OCR job on every frame.
        The frozen reading also keeps fresh-frame input guards deterministic.
        """
        from .tower_text import POOL,SLOTS,read
        if getattr(self,'refresh_reading',None):return self.refresh_reading
        job=getattr(self,'refresh_job',None)
        if job is not None and job.done():
            try:data=job.result() or {}
            except Exception:data={}
            self.refresh_job=None
            if data:
                self.refresh_reading={**data,'refresh_read_at':self.refresh_captured_at}
                return self.refresh_reading
        if getattr(self,'refresh_attempts',0)>=2:return {}
        if getattr(self,'refresh_job',None) is None and SLOTS.acquire(blocking=False):
            box=(528,290,581,318)
            raw=raw or im
            native=raw.crop([round(v*raw.size[i%2]/SIZE[i%2]) for i,v in enumerate(box)])
            crops=[]
            for crop in (native,im.crop(box)):
                a=np.asarray(crop).astype(int)
                mask=(a.min(2)>85)&(a.max(2)-a.min(2)<85)
                clean=Image.fromarray(np.uint8(~mask)*255)
                crops.append(clean.resize((crop.width*4,crop.height*4),Image.Resampling.NEAREST))
            self.refresh_captured_at=time.time()
            self.refresh_attempts=getattr(self,'refresh_attempts',0)+1
            self.refresh_job=POOL.submit(read,crops,'arena_refresh_wait')
            self.refresh_job.add_done_callback(lambda future:SLOTS.release())
        return {'refresh_reading_pending':True}

    def state(self,im,raw=None):
        """One of the three list screens, or None. Dialogs first: they cover the list."""
        if not self.spec:return None
        s=self.spec
        if ('streak_free_label' in s['anchors'] and self.hit(im,'streak_free_label')
                and self.hit(im,'streak_keep_label')):
            # 2026-11-11: with a 2-10 win streak, '리스트 갱신' asks first. Only the
            # free '리스트 갱신' is exposed; '버프유지 갱신 (크리스탈 10)' never is.
            return {'state':'arena_refresh_streak','arena_action':'arena_refresh_streak_free',
                    'arena_xy':s['streak_free_xy']}
        if self.hit(im,'refresh_title') and self.hit(im,'refresh_instant'):
            return {'state':'arena_refresh_wait','close_xy':s['refresh_close_xy'],'arena_action':None,'arena_xy':None,
                    **self.refresh_clock(im,raw)}
        self.refresh_reading={};self.refresh_job=None;self.refresh_attempts=0
        if self.hit(im,'nowings_text') and self.hit(im,'nowings_shop'):
            return {'state':'arena_no_wings','close_xy':s['nowings_close_xy'],'arena_action':None,'arena_xy':None}
        if 'result_vs' in s['anchors'] and all(self.hit(im,k) for k in ('result_vs','result_score','result_arena')):
            # Score summary after a '대전' battle (VICTORY or DEFEATED share this frame); any tap closes it.
            return {'state':'arena_match_result','arena_action':'arena_result_close','arena_xy':s['result_xy']}
        if self.hit(im,'match_tab') and self.hit(im,'match_refresh'):
            return {'state':'arena_match','refresh_xy':s['refresh_xy'],'arena_action':None,'arena_xy':None}
        return None

    def confirm_buttons(self,im):
        """'예' and '아니오' of a game confirm dialog anywhere in the centre band.

        2026-11-10 user: with a 2-10 win-streak buff, '리스트 갱신' asks first
        whether to refresh. The dialog was never captured; it uses the shared
        confirm style (same buttons as the sale confirm). Returns the '예' centre
        only when a '아니오' sits on the same row to its right.
        """
        yes=self.find(im,'dialog_yes',(250,250,750,480));no=self.find(im,'dialog_no',(400,250,850,480))
        if yes and no and abs(yes[1]-no[1])<=8 and 80<=no[0]-yes[0]<=260:return yes
        return None

    def find(self,im,key,box,threshold=.93):
        path=self.root/(key+'.png')
        if not path.exists():return None
        if key not in self.templates:
            self.templates[key]=np.asarray(Image.open(path).convert('RGB'),dtype=np.float32)
        needle=self.templates[key];h,w=needle.shape[:2]
        region=np.asarray(im.crop(box),dtype=np.float32)
        _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(region,needle,cv2.TM_SQDIFF))
        actual=region[y:y+h,x:x+w]
        score=1-float(np.mean(np.abs(actual-needle)))/255
        return [box[0]+x+w//2,box[1]+y+h//2] if score>=threshold else None

    def defenders(self,im):
        """Occupied defence slots (0-4) on the preparation screen."""
        if not self.spec:return None
        a=self.spec['anchors']['empty_slot']['roi'];base=self.spec['slots'][0]
        dx1,dy1,dx2,dy2=a[0]-base[0],a[1]-base[1],a[2]-base[0],a[3]-base[1]
        empty=sum(self.hit(im,'empty_slot',[x+dx1,y+dy1,x+dx2,y+dy2]) for x,y in self.spec['slots'])
        return 4-empty

    @staticmethod
    def row_key(im,cy):
        """Light-text mask of a row's name line, to remember checked users.

        Captured lists: the same user scores IoU >= .62 (>= .84 when fully
        visible), different users <= .48.
        """
        a=np.asarray(im.crop((335,cy-8,560,cy+22)),dtype=np.float32)
        return (a.min(2)>165)&(a.max(2)-a.min(2)<70)


ROW_KEY_MAX_Y=452   # lower rows are clipped by the list edge; read them after a scroll


def encode_key(key):
    """JSON-safe form of a row_key mask (persisted across restarts)."""
    import base64
    return {'shape':list(key.shape),'bits':base64.b64encode(np.packbits(key.astype(bool)).tobytes()).decode()}


def decode_key(data):
    import base64
    h,w=data['shape']
    bits=np.unpackbits(np.frombuffer(base64.b64decode(data['bits']),dtype=np.uint8))[:h*w]
    return bits.reshape(h,w).astype(bool)


def same_user(key,keys,minimum=.55):
    for other in keys:
        for dy in range(-3,4):
            for dx in (-2,-1,0,1,2):
                c=np.roll(np.roll(other,dy,0),dx,1)
                if (key&c).sum()/max(1,(key|c).sum())>=minimum:return True
    return False


# 2026-11-30: the list row key above missed the same user after a scroll
# (account1 drew twice and lost once against one defence). The preparation
# screen shows the opponent's defence portraits at fixed slots: that is the
# safety net checked right before a wing is spent.
DEFENCE_HALF=20     # slot crop half-size on the 1000x562 frame (portrait ~44 px)
DEFENCE_GRID=8
DEFENCE_SLOT_LIMIT=15.0   # mean |diff| per slot; different defences measured 28-100


def defence_key(im,slots):
    """(4, 8, 8, 3) uint8 thumbnails of the four defence slots, empty slots included."""
    out=[]
    for x,y in slots:
        box=(round(x-DEFENCE_HALF),round(y-DEFENCE_HALF),round(x+DEFENCE_HALF),round(y+DEFENCE_HALF))
        out.append(np.asarray(im.crop(box).convert('RGB').resize((DEFENCE_GRID,DEFENCE_GRID),Image.Resampling.BOX),
                              dtype=np.uint8))
    return np.stack(out)


def encode_defence(key):
    import base64
    return {'shape':list(key.shape),'bytes':base64.b64encode(np.ascontiguousarray(key,dtype=np.uint8).tobytes()).decode()}


def decode_defence(data):
    import base64
    return np.frombuffer(base64.b64decode(data['bytes']),dtype=np.uint8).reshape(data['shape'])


def same_defence(key,keys,limit=DEFENCE_SLOT_LIMIT):
    """True when every slot of `key` matches one of `keys` (same monsters in the same places)."""
    a=np.asarray(key,dtype=np.int16)
    for other in keys:
        b=np.asarray(other,dtype=np.int16)
        if a.shape!=b.shape:continue
        if max(float(np.abs(a[i]-b[i]).mean()) for i in range(a.shape[0]))<limit:return True
    return False
