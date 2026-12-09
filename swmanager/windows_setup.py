"""Window binding and capture-only preflight. No clicks or network changes."""
import json
from pathlib import Path
from .windows_input import WindowsDesktop, WindowsMouse, MouseCoordinator, resolve_window, viewport


def inventory(cfg):
    desktop = WindowsDesktop()
    windows = desktop.windows()
    accounts = []
    for account in cfg['accounts']:
        result = {'id': account['id'], 'enabled': account.get('enabled', False)}
        try:
            window = resolve_window(windows, account['window'])
            rect = viewport(window, account['window'], cfg['windows']['minimum_viewport'])
            result.update(title=window.title, pid=window.pid, handle=window.handle,
                          client=list(window.client), viewport=list(rect), dpi=window.dpi,
                          viewport_verified=account['window'].get('viewport_verified', False))
        except ValueError as exc:
            result['error'] = str(exc)
        accounts.append(result)
    return {'backend': 'windows', 'mode': cfg['mode'], 'accounts': accounts,
            'note': '창 목록과 좌표만 확인합니다. 화면 전환·마우스 입력·카카오 전송 없음.'}


def setup(config_path):
    import tkinter as tk
    from tkinter import ttk, messagebox
    from .engine import validate_config
    path = Path(config_path).resolve()
    cfg = json.loads(path.read_text(encoding='utf-8'))
    root = tk.Tk()
    root.title('Windows 마우스 버전 · 계정별 창 연결')
    fields = []
    ttk.Label(root, text='각 계정의 MuMu 창을 고유한 제목으로 연결합니다.\n'
              '캡처 검수 전에는 dry_run을 유지하세요. F8: 입력 긴급정지.', padding=15).pack()
    mode = tk.StringVar(value=cfg['mode'])
    ttk.Combobox(root, textvariable=mode, values=['observe', 'dry_run', 'live'], state='readonly').pack()
    for a in cfg['accounts']:
        box = ttk.LabelFrame(root, text=a['name'], padding=10)
        box.pack(fill='x', padx=15, pady=5)
        enabled = tk.BooleanVar(value=a['enabled'])
        title = tk.StringVar(value=a['window']['title_regex'])
        process = tk.StringVar(value=a['window']['process_name'])
        insets = tk.StringVar(value=','.join(map(str, a['window']['client_insets'])))
        verified = tk.BooleanVar(value=a['window'].get('viewport_verified', False))
        ttk.Checkbutton(box, text='활성', variable=enabled).grid(row=0, column=0)
        for row, (label, variable) in enumerate([('창 제목 정규식', title), ('프로세스 파일명', process),
                                                ('게임 여백 L,T,R,B (물리 px)', insets)]):
            ttk.Label(box, text=label).grid(row=row, column=1)
            ttk.Entry(box, textvariable=variable, width=58).grid(row=row, column=2)
        ttk.Checkbutton(box, text='Windows 캡처와 좌표 검수 완료', variable=verified).grid(row=3, column=2)
        fields.append((a, enabled, title, process, insets, verified))
    status = tk.StringVar(value='목록 확인은 창을 활성화하거나 클릭하지 않습니다.')
    ttk.Label(root, textvariable=status, wraplength=760, padding=12).pack()

    def detect():
        try:
            windows = WindowsDesktop().windows()
            status.set('\n'.join(f'{Path(w.process).name}: {w.title}' for w in windows
                                 if 'mumu' in w.process.lower()) or '열린 MuMu 창이 없습니다.')
        except ValueError as exc:
            status.set(str(exc))

    def save():
        try:
            cfg['mode'] = mode.get()
            for a, enabled, title, process, insets, verified in fields:
                a['enabled'] = enabled.get()
                a['window'].update(title_regex=title.get().strip(), process_name=process.get().strip(),
                                   client_insets=[int(v.strip()) for v in insets.get().split(',')],
                                   viewport_verified=verified.get())
            validate_config(cfg)
            tmp = path.with_suffix('.json.tmp')
            tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding='utf-8')
            tmp.replace(path)
            status.set('저장 완료 · 관리자 재시작 후 적용됩니다.')
        except (ValueError, OSError) as exc:
            messagebox.showerror('설정 확인', str(exc))
    controls = ttk.Frame(root, padding=10)
    controls.pack()
    ttk.Button(controls, text='MuMu 창 목록 확인', command=detect).pack(side='left', padx=8)
    ttk.Button(controls, text='설정 저장', command=save).pack(side='left', padx=8)
    root.mainloop()


def enroll(config_path, account_id, title_regex, confirmed):
    from .app import load_config
    from .vision import Recognizer
    from .engine import validate_config
    from .lock import ProcessLock
    cfg = load_config(config_path)
    account = next(a for a in cfg['accounts'] if a['id'] == account_id)
    if not confirmed:
        raise ValueError('게임 선택판매 조건 확인이 필요합니다')
    account['window']['title_regex'] = title_regex
    device = WindowsMouse(account, {**cfg['windows'], 'mode': 'observe'})
    rec = Recognizer(account['profile'], cfg.get('tesseract_path'))
    data = Path(cfg['data_dir'])
    data.mkdir(parents=True, exist_ok=True)
    with ProcessLock(data / 'manager.lock'), device.transaction():
        images = [device.capture(), device.capture()]
        states = [rec.recognize(im).state for im in images]
        if states[0] != states[1] or states[0] not in {'running', 'finished', 'sold', 'restart', 'shop'}:
            raise ValueError('Windows 캡처가 정상 던전 화면과 일치하지 않습니다. 여백·창 연결을 확인해 주세요.')
        for i, image in enumerate(images):
            image.save(data / f'enroll-{account_id}-{i}.png')
        rec.profile['live_verified'] = True
        rec.validate_live(True, account.get('recharge', {}).get('enabled', False))
        Path(account['profile']).write_text(json.dumps(rec.profile, ensure_ascii=False, indent=2), encoding='utf-8')
        raw_path = Path(config_path).resolve()
        raw = json.loads(raw_path.read_text(encoding='utf-8'))
        a = next(a for a in raw['accounts'] if a['id'] == account_id)
        a.update(enabled=True, sale_conditions_confirmed=True, observation_only=False)
        a['window'].update(title_regex=title_regex, viewport_verified=True)
        validate_config(raw)
        tmp = raw_path.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding='utf-8')
        tmp.replace(raw_path)
    return states[0]
