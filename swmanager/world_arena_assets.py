"""Offline, evidence-returning portrait matcher. Unknowns never authorize input."""
import json
from pathlib import Path
import cv2
import numpy as np


class LazyIcons:
    """Read-only, list-like icon access with a small decode cache."""
    def __init__(self,index,limit=128):
        from collections import OrderedDict
        self.index=index;self.limit=limit;self.cache=OrderedDict()

    def __len__(self):return len(self.index.names)

    def __getitem__(self,owner):
        if owner in self.cache:
            self.cache.move_to_end(owner);return self.cache[owner]
        image=self.index.read_icon(self.index.names[owner])
        self.cache[owner]=image
        if len(self.cache)>self.limit:self.cache.popitem(last=False)
        return image


class PortraitIndex:
    def __init__(self, root, *, allow_build=True):
        self.root=Path(root)
        catalog=json.loads((self.root/'catalog.json').read_text(encoding='utf-8'))
        self.labels={}
        for identity,monster in catalog['monsters'].items():
            self.labels.setdefault(monster['image_filename'],[]).append(identity)
        self.sift=cv2.SIFT_create(nfeatures=100,contrastThreshold=.02)
        self.images=[];self.names=[];self.points=[];self.descriptors=[]
        cache=self.root/'portrait-sift.npz'
        if cache.exists():
            with np.load(cache,allow_pickle=False) as saved:
                self.names=list(saved['names']);self.bank=saved['bank'];self.owners=saved['owners'];self.coordinates=saved['coordinates']
            # 2026-11-11 memory: 2,197 icons (64 MB) were decoded up front; only
            # the top candidates of a match are ever read. Decode on demand.
            self.images=LazyIcons(self)
        else:
            if not allow_build:raise FileNotFoundError(cache)
            bank=[];owners=[];coordinates=[]
            for name in sorted(self.labels):
                im=self.read_icon(name)
                if im is None:continue
                points,desc=self.sift.detectAndCompute(cv2.cvtColor(im,cv2.COLOR_BGR2GRAY),None)
                if desc is None:continue
                owners.extend([len(self.names)]*len(desc));coordinates.extend(p.pt for p in points);bank.extend(desc)
                self.names.append(name);self.images.append(im)
            self.bank=np.asarray(bank,dtype=np.float32);self.owners=np.asarray(owners,dtype=np.int32);self.coordinates=np.asarray(coordinates,dtype=np.float32)
            np.savez_compressed(cache,names=np.asarray(self.names),bank=self.bank,owners=self.owners,coordinates=self.coordinates)
        self.matcher=cv2.FlannBasedMatcher(dict(algorithm=1,trees=5),dict(checks=96))
        self.matcher.add([self.bank]);self.matcher.train()

    def read_icon(self, name):
        # cv2.imread on Windows cannot open some non-ASCII workspace paths.
        path=self.root/'icons/monsters'/name
        if not path.is_file():return None
        data=np.frombuffer(path.read_bytes(),dtype=np.uint8)
        return cv2.imdecode(data,cv2.IMREAD_COLOR) if data.size else None

    def match(self, image):
        im=cv2.cvtColor(np.asarray(image.convert('RGB')),cv2.COLOR_RGB2BGR)
        im=cv2.resize(im,(148,148),interpolation=cv2.INTER_CUBIC)
        mask=np.zeros((148,148),np.uint8);mask[30:116,12:137]=255
        hsv=cv2.cvtColor(im,cv2.COLOR_BGR2HSV)
        yellow=cv2.inRange(hsv,(20,130,170),(40,255,255))
        mask[cv2.dilate(yellow,np.ones((5,5),np.uint8))>0]=0
        points,desc=self.sift.detectAndCompute(cv2.cvtColor(im,cv2.COLOR_BGR2GRAY),mask)
        if desc is None:return {'verified':False,'reason':'no_portrait_features'}
        votes={}
        for pair in self.matcher.knnMatch(desc,k=2):
            if len(pair)!=2:continue
            a,b=pair
            if a.distance<.75*b.distance:votes.setdefault(int(self.owners[a.trainIdx]),[]).append(a)
        candidates=[]
        for owner,matches in sorted(votes.items(),key=lambda item:len(item[1]),reverse=True)[:8]:
            if len(matches)<4 or self.images[owner] is None:continue
            source=np.float32([self.coordinates[m.trainIdx] for m in matches]);dest=np.float32([points[m.queryIdx].pt for m in matches])
            affine,inliers=cv2.estimateAffinePartial2D(source,dest,method=cv2.RANSAC,ransacReprojThreshold=3)
            count=int(inliers.sum()) if inliers is not None else 0
            if affine is None or count<4:continue
            scale=float(np.hypot(affine[0,0],affine[1,0]));angle=float(abs(np.arctan2(affine[1,0],affine[0,0])))
            if not .7<scale<2 or angle>.10:continue
            warped=cv2.warpAffine(self.images[owner],affine,(148,148))
            coverage=cv2.warpAffine(np.ones(self.images[owner].shape[:2],np.uint8),affine,(148,148))>0
            use=coverage&(mask>0)
            if use.sum()<3000:continue
            actual=im[use].astype(float);reference=warped[use].astype(float)
            gain=np.clip((actual*reference).sum()/max(1,(reference*reference).sum()),.35,1.5)
            error=float(np.abs(actual-reference*gain).mean())
            candidates.append({'filename':self.names[owner],'identities':self.labels[self.names[owner]],
                               'inliers':count,'error':round(error,3),'scale':round(scale,3)})
        candidates.sort(key=lambda c:(-c['inliers'],c['error']))
        if not candidates:return {'verified':False,'reason':'portrait_not_matched'}
        best=candidates[0]
        confident=best['inliers']>=5 and best['error']<35
        if len(candidates)>1 and candidates[1]['inliers']>=best['inliers']-1 and candidates[1]['error']<best['error']+8:confident=False
        return {'verified':confident,**best,'alternatives':candidates[1:3]}

    def match_aligned(self,image):
        """Dense alignment experiment; returns scores without certifying identities."""
        def feature(image):
            a=np.asarray(image.resize((100,100)),dtype=np.float32)
            a=cv2.resize(a[28:72,40:89],(20,20))
            return ((a-a.mean())/(a.std()+12)).reshape(-1)
        atlas=np.load(self.root/'portrait-features.npy',mmap_mode='r')
        labels=json.loads((self.root/'portrait-feature-labels.json').read_text(encoding='utf-8'))
        owner_by_identity={ident:i for i,name in enumerate(self.names) for ident in self.labels[name]}
        scores={}
        for inset in (4,6):
            crop=image.crop((inset,inset,image.width-inset,image.height-inset)).resize((100,100))
            v=feature(crop);dist=np.square(atlas-v).mean(1);indices=np.argsort(dist)[:60]
            scene=cv2.cvtColor(np.asarray(crop.convert('RGB')),cv2.COLOR_RGB2BGR).astype(np.float32)
            scene=cv2.GaussianBlur(scene,(3,3),0)
            for index in indices:
                identity=labels[index][0][0];owner=owner_by_identity.get(identity)
                if owner is None:continue
                ref=cv2.resize(self.images[owner],(100,100)).astype(np.float32)
                ref=cv2.GaussianBlur(ref,(3,3),0)
                for scale in (.95,1,1.05):
                    template=cv2.resize(ref[30:72,40:88],None,fx=scale,fy=scale)
                    result=cv2.matchTemplate(scene[17:86,27:99],template,cv2.TM_CCOEFF_NORMED)
                    _,score,_,_=cv2.minMaxLoc(result)
                    scores[owner]=max(scores.get(owner,-1),float(score))
        winners=sorted(scores,key=scores.get,reverse=True)[:3]
        return {'verified':False,'candidates':[{'identities':self.labels[self.names[i]],'score':round(scores[i],4)} for i in winners]}
