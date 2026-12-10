"""On the WA monster screen: find <master> in the favorites grid (scrolling), select it, open 룬 관리."""
import io, subprocess, sys, time
from pathlib import Path
import numpy as np
from PIL import Image
from rta_local.portrait import DenseCatalogPortraits
ADB = r'C:/Program Files/Netease/MuMuPlayer/nx_device/12.0/shell/adb.exe'; SER = '127.0.0.1:16544'
def adb(*a): return subprocess.run([ADB, '-s', SER, *a], capture_output=True, timeout=20)
def tap(x, y, w=1.2): adb('shell', 'input', 'tap', str(round(x * 1.92)), str(round(y * 1.92))); time.sleep(w)
def cap(): return np.asarray(Image.open(io.BytesIO(adb('exec-out', 'screencap', '-p').stdout)).convert('RGB'))
want = sys.argv[1]
dense = DenseCatalogPortraits(Path('data-reference/swarfarm'))
alias = {'30612': '30614'}
for attempt, swipe in enumerate([None, 'up', 'down', 'down']):
    if swipe == 'up':
        for _ in range(2): adb('shell', 'input', 'swipe', '900', '400', '900', '1000', '300')
        time.sleep(1.2)
    elif swipe == 'down':
        adb('shell', 'input', 'swipe', '900', '900', '900', '400', '1500'); time.sleep(1.5)
    im = cap()
    for y in (92, 170, 249, 327, 405, 483):
        for x in (50, 127, 205, 284, 362, 440):
            cx, cy = round(x * 1.92), round(y * 1.92)
            tile = np.ascontiguousarray(im[cy - 64:cy + 64, cx - 64:cx + 64])
            if tile.std() < 25: continue
            mid = dense.identify(tile); mid = alias.get(mid, mid)
            if mid == want:
                tap(x, y, 1.5); tap(557, 280, 2.0); tap(647, 330, 3.0)
                print('selected', want, 'at', x, y); sys.exit(0)
print('NOT FOUND', want); sys.exit(1)
