"""Offline Windows Korean OCR for optional equipment notices; no UI inputs."""
import hashlib
import json
import subprocess
import tempfile
import threading
from pathlib import Path
import numpy as np
from PIL import Image

def classify(image,lines):
    text=''.join(line['text'] for line in lines).replace(' ','')
    # Never dismiss an arbitrary confirmation, store, authentication or challenge.
    if not any(word in text for word in ('룬','아티팩트','아티펙트')):return {}
    if not any(word in text for word in ('미착용','장착하지','장착되지','착용하지','비어','미장착','설정되지','완료되지','각인하지','각인되지')):return {}
    if any(word in text for word in ('구매','크리스탈','결제','매크로','인증')):return {}
    today=[line for line in lines if '오늘' in line['text'].replace(' ','') and any(word in line['text'].replace(' ','') for word in ('보지않','다시보지','그만보기'))]
    if len(today)!=1:return {}
    words=today[0]['words']
    # Windows OCR sometimes reads the empty square itself as a leading '口'.
    # Anchor the search to the actual label, so that square remains on its left.
    first=next((i for i,w in enumerate(words) if '오늘' in w['text']),None)
    if first is None:return {}
    words=words[first:];x=min(w['x'] for w in words);y=min(w['y'] for w in words)
    h=max(w['y']+w['height'] for w in words)-y
    # Locate the independent square checkbox immediately left of its label.
    import cv2
    a=np.asarray(image.convert('RGB'))
    region=a[max(0,int(y-h)):int(y+2*h),max(0,int(x-4*h)):int(x)]
    gray=cv2.cvtColor(region,cv2.COLOR_RGB2GRAY)
    contours,_=cv2.findContours(cv2.Canny(gray,60,150),cv2.RETR_LIST,cv2.CHAIN_APPROX_SIMPLE)
    boxes=[]
    for c in contours:
        polygon=cv2.approxPolyDP(c,.04*cv2.arcLength(c,True),True)
        if len(polygon)!=4:continue
        xx,yy,ww,hh=cv2.boundingRect(c)
        if .65<=ww/max(1,hh)<=1.4 and h*.65<=hh<=h*2.1:
            box=(xx+max(0,int(x-4*h)),yy+max(0,int(y-h)),ww,hh)
            if not any(abs(box[0]-b[0])<4 and abs(box[1]-b[1])<4 for b in boxes):boxes.append(box)
    checked=None
    if len(boxes)!=1:
        # 2026-12-11 09:20 account3 (칸다소바): after our 'today' tap the yellow check mark reaches over the square's
        # border, the square merges with it (one 6-point contour) and the notice read 'unknown' again. A solid
        # yellow check left of the label (checked 176 px, unchecked 0) is the checked square.
        ry0,rx0=max(0,int(y-h)),max(0,int(x-4*h))
        r=a[ry0:int(y+2*h),rx0:int(x)].astype(int)
        yellow=(r[...,0]>200)&(r[...,1]>170)&(r[...,2]<110)
        if np.count_nonzero(yellow)<max(40,h*h*.2):return {}
        ys,xs=np.nonzero(yellow)
        boxes=[(int(xs.mean())+rx0-int(h*.35),int(ys.mean())+ry0-int(h*.35),int(h*.7),int(h*.7))];checked=True
    xx,yy,ww,hh=boxes[0]
    if checked is None:
        interior=a[yy+hh//4:yy+3*hh//4,xx+ww//4:xx+3*ww//4]
        bright=(interior.min(2)>130)|((interior[...,0]>160)&(interior[...,1]>120)&(interior[...,2]<130))
        checked=np.count_nonzero(bright)>max(4,bright.size*.12)
    candidates=[]
    for line in lines:
        label=line['text'].replace(' ','')
        if label not in {'확인','예','계속','전투진행','전투시작'}:continue
        ws=line['words'];left=min(w['x'] for w in ws);top=min(w['y'] for w in ws)
        right=max(w['x']+w['width'] for w in ws);bottom=max(w['y']+w['height'] for w in ws)
        if 200<left<800 and 200<top<530:candidates.append([(left+right)/2,(top+bottom)/2])
    if not candidates:
        # 2026-12-11 09:13 account3 (칸다소바): Windows OCR read '아니오', the checkbox label and the question but not
        # the single-character '예' button, so the notice was unknown and Arena paused after 3 minutes. The dialog
        # is centred: '예' is the mirror of '아니오' about x=500. Both must show the same gold button (gold edge
        # strips, dark dialog above it, dark gap between them) before that point is used.
        no=[line for line in lines if line['text'].replace(' ','')=='아니오']
        if len(no)==1:
            ws=no[0]['words'];cx=(min(w['x'] for w in ws)+max(w['x']+w['width'] for w in ws))/2
            cy=(min(w['y'] for w in ws)+max(w['y']+w['height'] for w in ws))/2
            yes=[1000-cx,cy]
            def gold(px,py,dx=6,dy=10):
                px,py=int(px),int(py)
                p=a[max(0,py-dy):py+dy,max(0,px-dx):px+dx].reshape(-1,3).astype(int)
                return p.size and ((p[:,0]>170)&(p[:,1]>120)&(p[:,2]<110)).mean()
            def button(px,py):
                return all(gold(px+d,py)>=.8 for d in (-55,-45,45,55)) and gold(px,py-40,30,6)<.1
            if 250<yes[0]<480 and button(*yes) and button(cx,cy) and gold(500,cy,10,8)<.1:candidates=[yes]
    if len(candidates)!=1:return {}
    return {'state':'arena_notice','today_checked':bool(checked),'today_xy':[xx+ww//2,yy+hh//2],'close_xy':candidates[0]}

class EquipmentNotice:
    """Equipment notice by Windows OCR, read beside the account's loop (2026-12-15).

    2026-12-15 21:4x (user "아니 0.5초맞아요? 아직도 왜이렇게 느려요"): while a Trial batch or an Arena start
    was in flight this ran PowerShell OCR synchronously on EVERY new frame (~1.5 s), so each account's
    recognition took 1.6 s (tick log p50 1656 ms) and every tap waited for it. The notice is a still
    dialog: OCR now starts only when two consecutive frames are alike, one job at a time, in the
    background, and its text is used only for frames that still look like the frame it read. The
    checkbox and the buttons are always classified from the CURRENT frame's pixels (checked/unchecked
    frames look alike; an old answer must never untick 'today').
    """
    SAME=3.0      # mean abs difference of the 96x54 gray thumbnails (0-255) for "the same still screen"

    def __init__(self):
        self.signature=None;self.cached={}
        self.lock=threading.Lock();self.job=None;self.previous=None
        self.results=[]   # [(thumbnail, OCR lines or None)] newest last, a few still screens

    @staticmethod
    def thumbnail(image):
        return np.asarray(image.convert('L').resize((96,54),Image.Resampling.BOX),dtype=np.float32)

    @classmethod
    def alike(cls,a,b):
        return a is not None and b is not None and a.shape==b.shape and float(np.abs(a-b).mean())<=cls.SAME

    def facts(self,image):
        thumb=self.thumbnail(image)
        with self.lock:
            hit=next(((True,lines) for seen,lines in reversed(self.results) if self.alike(seen,thumb)),(False,None))
            if hit[0]:
                self.previous=thumb
        if hit[0]:
            if not hit[1]:return {}
            return classify(image.resize((1000,562),Image.Resampling.LANCZOS),hit[1])
        with self.lock:
            still=self.alike(self.previous,thumb);self.previous=thumb
            if still and (self.job is None or not self.job.is_alive()):
                self.job=threading.Thread(target=self.read,args=(image.copy(),thumb),name='equipment-notice-ocr',daemon=True)
                self.job.start()
        return {}

    def read(self,image,thumb):
        lines=self.ocr(image)
        with self.lock:
            self.results=(self.results+[(thumb,lines)])[-4:]

    def ocr(self,image):
        im=image.resize((1000,562),Image.Resampling.LANCZOS)
        try:
            with tempfile.TemporaryDirectory(prefix='summoners-notice-') as directory:
                path=Path(directory)/'notice.png';im.save(path)
                # Use PowerShell's command API; do not change machine policy.
                source=Path(__file__).with_name('windows_ocr.ps1').read_text(encoding='utf-8')
                command=source.replace('param([Parameter(Mandatory=$true)][string]$ImagePath)',"$ImagePath='"+str(path).replace("'","''")+"'",1)
                result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',command],capture_output=True,timeout=8,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                if result.returncode==0:
                    lines=json.loads(result.stdout.decode('utf-8-sig'))
                    # Keep the text only when it can be a notice (classify's own first word rules).
                    return lines if classify(im,lines) else None
        except (OSError,ValueError,subprocess.TimeoutExpired):pass
        return None
