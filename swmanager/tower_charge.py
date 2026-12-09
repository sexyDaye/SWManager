"""Trial-only II/200/60 recognition; existing ledger owns the purchase."""
from pathlib import Path
import cv2
import numpy as np
from PIL import Image

class TowerChargeVision:
    def __init__(self,directory,text):
        self.enabled=False;self.text=text
        root=Path(directory)/'templates/tower'
        actual=root/'charge_shop_20261115.png'
        source=Image.open(actual if actual.exists() else Path(directory)/'templates/exploration/shop.png').convert('RGB')
        boxes=((541,137,656,160),(569,317,631,333),(596,380,634,404)) if actual.exists() else ((344,137,459,160),(372,317,426,333),(399,380,436,404))
        self.button=(598,390) if actual.exists() else (418,390)
        self.labels=[(box,np.asarray(source.crop(box),dtype=np.float32)) for box in
                     boxes]
        prompt=root/'charge_confirm60_20261115.png'
        self.prompt=np.asarray(Image.open(prompt).convert('RGB').crop((356,205,645,234)),dtype=np.float32) if prompt.exists() else None
        self.price_digits=np.asarray(Image.open(prompt).convert('RGB').crop((375,207,407,230)),dtype=np.float32) if prompt.exists() else None

    @staticmethod
    def digits_match(actual,reference,white=False):
        def mask(a):
            return ((a[...,0]>(210 if white else 180))&(a[...,1]>(180 if white else 155))
                    &(a[...,2]>(150 if white else 90))&((a[...,0]-a[...,1])<(45 if white else 65)))
        a,b=mask(actual),mask(reference);union=np.logical_or(a,b).sum()
        return union>=20 and np.logical_and(a,b).sum()/union>=.9

    def facts(self,raw,im,*,shop=False,confirm=False,balance=None,energy=None):
        if not self.enabled:return {}
        numbers={k:v for k,v in (('balance',balance),('energy',energy))
                 if type(v) is int and v>=0 or isinstance(v,str) and v.isdecimal()}
        if confirm:
            exact=(self.prompt is not None and
                   self.digits_match(np.asarray(im.crop((375,207,407,230)),dtype=np.float32),self.price_digits) and
                   1-float(np.mean(np.abs(np.asarray(im.crop((356,205,645,234)),dtype=np.float32)-self.prompt)))/255>=.985)
            price={'price':60} if exact else self.text.facts(raw,im,(360,185,685,235),'tower_charge_price')
            if price.get('price')==60:
                return dict(state='purchase_confirm',product='II',gain=200,price=60,**numbers)
            return {} # Never reinterpret a 90/150/unknown prompt as a 60 purchase.
        if not shop:return {}
        box,needle=self.labels[0];region=np.asarray(im.crop((60,100,950,180)),dtype=np.float32)
        h,w=needle.shape[:2]
        _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(region,needle,cv2.TM_SQDIFF))
        dx,dy=60+x-box[0],100+y-box[1]
        for index,(bounds,ref) in enumerate(self.labels):
            moved=(bounds[0]+dx,bounds[1]+dy,bounds[2]+dx,bounds[3]+dy)
            if moved[0]<0 or moved[2]>1000:return {}
            actual=np.asarray(im.crop(moved),dtype=np.float32)
            if 1-float(np.mean(np.abs(actual-ref)))/255<.97:return {}
            if index and not self.digits_match(actual,ref,white=index==1):return {}
        return dict(state='shop',product='II',gain=200,price=60,
                    product_xy=[self.button[0]+dx,self.button[1]+dy],**numbers)
