import json
import re
from pathlib import Path
from PIL import Image, ImageTk


def calibrate(image_path, profile_path):
    """Local screenshot-only tool: never connects or clicks an emulator."""
    import tkinter as tk
    from tkinter import ttk, messagebox
    from .vision import STATES, resolution_scale
    path = Path(profile_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.open(image_path).convert('RGB')
    profile = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {
        'size': list(image.size), 'live_verified': False, 'signals': {}, 'states': {}, 'actions': {}}
    if profile['size'] != list(image.size):
        if not profile.get('signals') and not profile.get('actions'):
            profile['size'] = list(image.size)
        else:
            resolution_scale(profile, image.size)
            image = image.resize(tuple(profile['size']), Image.Resampling.LANCZOS)
    scale = min(1, 1100 / image.width, 650 / image.height)
    root = tk.Tk()
    root.title('화면 등록 — 드래그: 영역 / 클릭: 버튼 위치')
    photo = ImageTk.PhotoImage(image.resize((int(image.width * scale), int(image.height * scale))))
    canvas = tk.Canvas(root, width=photo.width(), height=photo.height())
    canvas.pack()
    canvas.create_image(0, 0, anchor='nw', image=photo)
    selection = {'start': None, 'roi': None, 'xy': None, 'rect': None}
    coordinates = tk.StringVar(value='판정 영역을 드래그하거나 동작 위치를 클릭하세요.')

    def down(event):
        selection['start'] = (event.x, event.y)
        selection['xy'] = [int(event.x / scale), int(event.y / scale)]

    def up(event):
        x, y = selection['start']
        if abs(x - event.x) + abs(y - event.y) > 8:
            roi = [int(min(x, event.x) / scale), int(min(y, event.y) / scale),
                   int(max(x, event.x) / scale), int(max(y, event.y) / scale)]
            selection['roi'] = roi
            if selection['rect']:
                canvas.delete(selection['rect'])
            selection['rect'] = canvas.create_rectangle(x, y, event.x, event.y, outline='red', width=2)
            coordinates.set(f'영역: {roi}')
        else:
            coordinates.set(f"동작 위치: {selection['xy']}")

    canvas.bind('<ButtonPress-1>', down)
    canvas.bind('<ButtonRelease-1>', up)
    ttk.Label(root, textvariable=coordinates).pack()
    form = ttk.Frame(root, padding=8)
    form.pack(fill='x')
    fields = {}
    for row, (key, label, default) in enumerate([
            ('state', '화면 상태 (running, finished 등)', 'running'),
            ('name', '신호명 또는 action명 (영문)', ''),
            ('kind', '종류: template / ocr / action', 'template'),
            ('fact', 'fact 이름 (없으면 필수 화면신호)', ''),
            ('value', 'template fact 값 / OCR regex', ''),
            ('lang', 'OCR 언어', 'eng')]):
        ttk.Label(form, text=label).grid(row=row, column=0, sticky='w')
        v = tk.StringVar(value=default)
        ttk.Entry(form, textvariable=v, width=55).grid(row=row, column=1, sticky='ew')
        fields[key] = v

    def save():
        try:
            v = {k: x.get().strip() for k, x in fields.items()}
            name, state, kind = v['name'], v['state'], v['kind']
            if not re.fullmatch(r'[a-zA-Z0-9_]+', name):
                raise ValueError('Use an English signal/action name')
            if kind == 'action':
                if not selection['xy']:
                    raise ValueError('Click the intended button first')
                profile['actions'][name] = selection['xy']
            else:
                if state not in STATES or kind not in {'template', 'ocr'} or not selection['roi']:
                    raise ValueError('Choose a valid state, kind and ROI')
                spec = {'roi': selection['roi']}
                if kind == 'template':
                    filename = 'templates/' + name + '.png'
                    (path.parent / 'templates').mkdir(exist_ok=True)
                    image.crop(selection['roi']).save(path.parent / filename)
                    spec.update(template=filename, threshold=0.98)
                    if v['fact']:
                        if not v['value']:
                            raise ValueError('A template fact requires its verified value')
                        spec['value'] = v['value']
                else:
                    re.compile(v['value'])
                    spec.update(regex=v['value'], lang=v['lang'], confidence=80)
                profile['signals'][name] = spec
                rule = profile['states'].setdefault(state, {'all': [], 'none': [], 'facts': {}})
                if v['fact']:
                    existing = rule['facts'].get(v['fact'], [])
                    existing = existing if isinstance(existing, list) else [existing]
                    rule['facts'][v['fact']] = list(dict.fromkeys(existing + [name]))
                elif name not in rule['all']:
                    rule['all'].append(name)
            profile['live_verified'] = False
            path.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding='utf-8')
            messagebox.showinfo('저장 완료', '실화면으로 inspect·dry_run 검증 후 live_verified를 설정하세요.')
        except Exception as exc:
            messagebox.showerror('등록 실패', str(exc))

    ttk.Button(root, text='프로필에 등록', command=save).pack(pady=6)
    ttk.Label(root, text='자동차단 테스트는 상태 이름 macro_test로 등록. 정답 선택 동작은 제공하지 않습니다.').pack()
    root.mainloop()
