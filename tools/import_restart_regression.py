from pathlib import Path
from PIL import Image

root=Path(__file__).resolve().parents[1]
source=Path(r'C:\Users\승준\AppData\Local\Temp\codex-clipboard-165b7c26-dbd7-4aab-b211-c0569ec59e81.png')
im=Image.open(source).convert('RGB')
im.crop((0,40,im.width,im.height)).save(root/'profiles/templates/dungeon/account1_dragon_restart.png')
source=Path(r'C:\Users\승준\AppData\Local\Temp\codex-clipboard-cfb7564d-a764-4c6a-bf9b-927a9f7545d7.png')
im=Image.open(source).convert('RGB')
im.crop((0,40,im.width,im.height)).save(root/'profiles/templates/dungeon/account1_death_restart.png')
