import sys, numpy as np
from pathlib import Path
from PIL import Image
from rta_local.portrait import DenseCatalogPortraits
S = Path(__file__).resolve().parent
dense = DenseCatalogPortraits(Path('data-reference/swarfarm'))
im = np.asarray(Image.open(S / 'shots' / 'full.png').convert('RGB'))
xs = [float(v) for v in sys.argv[1].split(',')]; ys = [float(v) for v in sys.argv[2].split(',')]; half = int(sys.argv[3]) if len(sys.argv) > 3 else 64
for y in ys:
    row = []
    for x in xs:
        cx, cy = round(x * 1.92), round(y * 1.92)
        tile = np.ascontiguousarray(im[cy - half:cy + half, cx - half:cx + half])
        row.append(f'{x:.0f},{y:.0f}={dense.identify(tile) if tile.std() > 20 else "-"}')
    print('  '.join(row))
