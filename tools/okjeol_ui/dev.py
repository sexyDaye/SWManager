"""Scratch helper: capture / tap account2 (MuMu adb). Usage: dev.py cap [name] | tap x y | swipe x1 y1 x2 y2 ms"""
import subprocess, sys, io
from PIL import Image
ADB = r'C:/Program Files/Netease/MuMuPlayer/nx_device/12.0/shell/adb.exe'
SER = '127.0.0.1:16544'
OUT = str(__import__('pathlib').Path(__file__).resolve().parent / 'shots') + '/'
def adb(*a, **k): return subprocess.run([ADB, '-s', SER, *a], capture_output=True, timeout=20, **k)
cmd = sys.argv[1]
if cmd == 'cap':
    raw = adb('exec-out', 'screencap', '-p').stdout
    im = Image.open(io.BytesIO(raw)); im.save(OUT + 'full.png')
    w = 1000; im.convert('RGB').resize((w, round(im.height * w / im.width))).save(OUT + (sys.argv[2] if len(sys.argv) > 2 else 'cap') + '.jpg', quality=80)
    print(im.size)
elif cmd == 'tap':
    print(adb('shell', 'input', 'tap', sys.argv[2], sys.argv[3]).returncode)
elif cmd == 'swipe':
    print(adb('shell', 'input', 'swipe', *sys.argv[2:7]).returncode)
elif cmd == 'back':
    print(adb('shell', 'input', 'keyevent', '4').returncode)
