"""User-run, Windows capture helper. Does not tap or purchase."""
import tkinter as tk
from tkinter import messagebox, ttk
from pathlib import Path
from swmanager.app import load_config
from rta_local.backend import ManagerDevice
import threading


def main():
    base = Path(__file__).resolve().parent
    cfg = load_config(base / 'manager-config.json')
    accounts = {a['name']: a for a in cfg['accounts'] if a.get('enabled')}
    root = tk.Tk(); root.title('충전 화면 등록 · 화면 저장 전용'); root.geometry('680x440')
    selected = tk.StringVar(value=next((n for n in accounts if n.startswith('2')), next(iter(accounts))))
    ttk.Combobox(root, textvariable=selected, values=list(accounts), state='readonly').pack(pady=12)
    tk.Label(root, text='게임에서 해당 화면을 직접 열고 아래 버튼을 누르세요.\nMuMu 기기 화면만 저장합니다. PC 마우스 이동·클릭·구매는 하지 않습니다.').pack(pady=10)
    status = tk.StringVar(value='2번 계정을 일시정지한 상태에서 화면을 저장하세요.')
    def capture(stage):
        account = accounts[selected.get()]
        try:
            image = ManagerDevice(account, {**cfg,'mode':'observe'},threading.Event()).observe_passive()
            directory = base / 'captures' / 'recharge' / account['id']
            directory.mkdir(parents=True, exist_ok=True)
            image.save(directory / (stage + '.png'))
            status.set(f"{account['name']} · {stage} 저장 완료 ({image.width}×{image.height})")
        except Exception:
            messagebox.showerror('화면 저장 실패', 'MuMu 창 이름·게임 영역·가림 여부를 확인해 주세요.')
    for label, stage in [('1. 현재 에너지 부족 결과 화면 저장', 'finished_energy'),
                         ('2. 번개 충전 방식 선택 화면 저장', 'charge_method'),
                         ('3. 번개 300개 / 90크리스탈 상품 화면 저장', 'shop'),
                         ('4. 해당 상품 구매 확인 화면 저장', 'purchase_confirm'),
                         ('5. 구매 완료 화면 저장', 'purchase_done'),
                         ('6. 구매 후 잔액과 번개가 보이는 화면 저장', 'after_purchase')]:
        tk.Button(root, text=label, width=60, command=lambda s=stage: capture(s)).pack(pady=4)
    tk.Label(root, textvariable=status, wraplength=640).pack(pady=12)
    root.mainloop()


if __name__ == '__main__':
    main()
