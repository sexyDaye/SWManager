"""Offline UI preview. No game control, manager workers or remote server."""
import argparse,time,collections
from types import SimpleNamespace
from pathlib import Path
from PIL import Image
from swmanager.dashboard import Dashboard

def preview_manager(count=2):
    root=Path(__file__).resolve().parents[1];now=time.time()
    samples=[]
    for i in range(count):
        status=dict(id=f'account{i+1}',name=f'{i+1}번 계정',state='running',paused=False,
            dungeon='dragon',last_seen=now,progress={'count':18,'total':30,'updated':now},
            energy=305,energy_updated=now,wings=3,wings_updated=now,restarts=2,last_action='open_repeat',reason='',user_wait=False)
        if i==0:status.update(paused=True,reason='Insufficient crystals',state='dungeon_home',energy=6,wings=0)
        if i==2:status.update(state='dimension_running',dimension={'enabled':True,'regions':['inferath'],'index':0,'red_energy':505,'energy_updated':now,'count':26})
        image=root/'qa-native/channel-context'/('account1-home.png' if i==0 else 'account2-return.png')
        worker=SimpleNamespace(id=status['id'],name=status['name'],cfg={'data_dir':str(root/'data-windows')},
            status=lambda s=status:s,last_image=Image.open(image).convert('RGB'),history=collections.deque([(now,'open_repeat')]),start_remote=lambda *a:None)
        samples.append(worker)
    return SimpleNamespace(workers=samples,cfg={'mode':'preview','input_backend':'windows'},report_interval=15,
        next_report=time.monotonic()+900,notifier=SimpleNamespace(last_delivery='현황 이미지 준비 완료'),
        connector=None,image_bridge=None,start=lambda:None,close=lambda:None,emergency_stop=lambda:None,
        resume_worker=lambda w:None,save_report_interval=lambda n:None,send_report=lambda **k:None)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--accounts',type=int,default=2);p.add_argument('--compact',action='store_true');p.add_argument('--check',action='store_true');args=p.parse_args()
    ui=Dashboard(preview_manager(args.accounts));ui.root.title('Summoners UI preview · 0.1.65')
    if args.compact:ui.root.geometry('980x720')
    ui.update();ui.root.update()
    if args.check:
        for row in ui.rows:
            for key in ('state','title','count','energy','toggle','preview'):
                w=row[key];assert w.winfo_width()>1,(key,'collapsed')
                assert w.winfo_rootx()>=ui.root.winfo_rootx(),(key,'outside left edge')
                assert w.winfo_rootx()+w.winfo_width()<=ui.root.winfo_rootx()+ui.root.winfo_width(),(key,'outside right edge')
        for page in ('settings','history','overview'):ui.show_page(page);ui.root.update_idletasks()
        print('PASS UI layout',args.accounts,ui.root.winfo_width(),ui.root.winfo_height());ui.root.destroy()
    else:ui.root.mainloop()
