from pathlib import Path
from PIL import Image
import cv2,numpy as np
from swmanager.dungeons import Navigation
root=Path(__file__).resolve().parents[1]
files=list((root/'data-windows/screens').rglob('*.png'))
source=max(files,key=lambda p:p.stat().st_mtime)
im=Image.open(source).convert('RGB').resize((1000,562),Image.Resampling.LANCZOS)
nav=Navigation(root/'profiles')
print('facts',nav.facts(im))
for key,spec in nav.specs.items():
    if not key.startswith(('restart_','title_hard_death','boss_death','repeat_30')):continue
    x1,y1,x2,y2=spec['roi'];a=np.asarray(im.crop((x1-6,y1-6,x2+6,y2+6)),dtype=np.float32);t=nav.templates[key]
    _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(a,t,cv2.TM_SQDIFF));h,w=t.shape[:2]
    print(key,round(1-float(np.mean(np.abs(a[y:y+h,x:x+w]-t)))/255,4))
    if key.startswith('title_'):
        print('title correlation',cv2.minMaxLoc(cv2.matchTemplate(cv2.cvtColor(a,cv2.COLOR_RGB2GRAY),cv2.cvtColor(t,cv2.COLOR_RGB2GRAY),cv2.TM_CCOEFF_NORMED))[1])
