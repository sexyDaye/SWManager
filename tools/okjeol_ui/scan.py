"""Tap each rune tile, OCR the detail popup, print the text. Args: 'x,y;x,y;...' in 1000x562 coords."""
import subprocess, sys, io, time
from PIL import Image
from swmanager.daily_missions import ocr_lines
ADB = r'C:/Program Files/Netease/MuMuPlayer/nx_device/12.0/shell/adb.exe'; SER = '127.0.0.1:16544'
def adb(*a): return subprocess.run([ADB, '-s', SER, *a], capture_output=True, timeout=20)
for i, p in enumerate(sys.argv[1].split(';')):
    x, y = map(float, p.split(','))
    adb('shell', 'input', 'tap', str(round(x * 1.92)), str(round(y * 1.92))); time.sleep(1.6)
    im = Image.open(io.BytesIO(adb('exec-out', 'screencap', '-p').stdout)).convert('RGB')
    pop = im.crop((round(575 * 1.92), 0, 1920, round(275 * 1.92)))
    text = ' | '.join(l.get('text', '') for l in ocr_lines(pop.resize((pop.width // 2, pop.height // 2))))
    print(i, p, text, flush=True)
