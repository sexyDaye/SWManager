"""Offline portrait calibration only; never opens a match or dispatches input."""
import json
from pathlib import Path
import cv2
import numpy as np
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]

def feature(image):
    # Top stars, bottom level/element, and upper-left selection tick are excluded.
    im=np.asarray(image.resize((100,100),Image.Resampling.LANCZOS),dtype=np.float32)
    im=cv2.resize(im[28:72,40:89],(20,20))
    return ((im-im.mean())/(im.std()+12)).reshape(-1)

def main():
    catalog=json.loads((ROOT/'data-reference/swarfarm/catalog.json').read_text(encoding='utf-8'))
    directory=ROOT/'data-reference/swarfarm/icons/monsters';names={}
    for key,m in catalog['monsters'].items():names.setdefault(m['image_filename'],[]).append((key,m['name']))
    items=[];rows=[]
    for file,monsters in names.items():
        path=directory/file
        if path.exists():items.append(monsters);rows.append(feature(Image.open(path).convert('RGB')))
    atlas=np.asarray(rows)
    np.save(ROOT/'data-reference/swarfarm/portrait-features.npy',atlas)
    (ROOT/'data-reference/swarfarm/portrait-feature-labels.json').write_text(json.dumps(items),encoding='utf-8')
    im=Image.open(ROOT/'qa-native/account3-20261030/favorites-ten.png').convert('RGB')
    output=[]
    for row,col in [(0,1),(0,2),(0,3),(0,4),(1,4),(1,6),(1,7),(2,2)]:
        x=222+col*83;y=166+row*83
        candidates=[]
        for inset in (0,2,3,4,5,6):
            crop=im.crop((x+inset,y+inset,x+74-inset,y+74-inset));v=feature(crop)
            error=np.square(atlas-v).mean(1);i=np.argmin(error)
            candidates.append({'inset':inset,'monsters':items[i],'error':round(float(error[i]),4)})
        output.append({'row':row,'col':col,'best':candidates})
    print(json.dumps(output,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
