import os
import threading
import uuid
import time
import tkinter as tk
from tkinter import ttk
from PIL import Image, ImageTk
from .reports import STATE_NAMES, ACTION_NAMES, REASONS, ameria_balance_text, progress_text, status_text, resource_chips
from . import ui_scroll

# 2026-11-30 UI 정리: 한 팔레트로 통일 (배경 < 사이드바 < 카드 < 보조 버튼 순으로 밝아짐).
BG, CARD, TEXT, MUTED = '#0d131c', '#151e2b', '#e9eef6', '#8e9db3'
BLUE, GREEN, RED, AMBER = '#7aa2ff', '#5fd6a8', '#ff8a9a', '#f2c46d'
SIDE, LINE, SURFACE = '#111a27', '#243246', '#202c3e'
PRIMARY = '#3d66d1'                      # 시작·확정 같은 주 동작 버튼
WARN_BG, DANGER_BG = '#3b3020', '#5a2633' # 상태 리셋 / 긴급정지
CHIP_BG = '#1c2738'
CHIP_COLORS = {'energy':'#ffd17a','red':'#ff8f8f','wings':'#9fd0ff','ameria':'#6fe3dc',
               'crystal':'#e3a6ff','exploration':'#ffb27a','rta':'#9fd0ff','score':'#65dfb5'}
FONT = '맑은 고딕'
THUMB = (176, 99)

class ProgressTrack(tk.Canvas):
    def __init__(self,parent):
        super().__init__(parent,height=6,bg=CARD,highlightthickness=0)
        self.fraction=None;self.bind('<Configure>',lambda e:self.redraw())
    def set_progress(self,value):
        self.fraction=None if value is None else max(0,min(1,value));self.redraw()
    def redraw(self):
        self.delete('all')
        if self.fraction is None:return
        width=max(1,self.winfo_width());self.create_rectangle(0,0,width,6,fill=LINE,outline='')
        if self.fraction>0:self.create_rectangle(0,0,max(3,width*self.fraction),6,fill=BLUE,outline='')


class Dashboard:
    def account_name(self,account):
        """Manager-only labels; account IDs and remote command aliases stay stable."""
        worker=account if not isinstance(account,str) else next((w for w in self.manager.workers if w.id==account),None)
        account_id=getattr(worker,'id',account)
        config=getattr(worker,'account',None) or next((a for a in self.manager.cfg.get('accounts',[]) if a['id']==account_id),{})
        nickname=str(config.get('summoner_name') or '').strip()
        return nickname or getattr(worker,'name',None) or config.get('name') or account_id

    def __init__(self, manager):
        self.manager=manager;self.rows=[];self.busy=set();self.errors=[]
        self.arena_batch_message='';self.local_arena_pending=set()
        self.root=r=tk.Tk()
        r.title('Summoners · 로컬 관리자 1.12.11 — '+manager.cfg['mode'])
        r.geometry('1140x880');r.minsize(980,720);r.configure(bg=BG)
        style=ttk.Style(r);style.theme_use('clam')
        style.configure('Battle.Horizontal.TProgressbar',background=BLUE,troughcolor=LINE,borderwidth=0,lightcolor=BLUE,darkcolor=BLUE,thickness=6)
        style.configure('TCombobox',padding=7,fieldbackground=CARD,background=SURFACE,foreground=TEXT,arrowcolor=TEXT)
        style.map('TCombobox',fieldbackground=[('readonly',CARD)],foreground=[('readonly',TEXT)])
        style.configure('Vertical.TScrollbar',background=SURFACE,troughcolor=BG,bordercolor=BG,arrowcolor=MUTED)
        side=tk.Frame(r,bg=SIDE,width=190);side.pack(side='left',fill='y');side.pack_propagate(False)
        self.label(side,'SUMMONERS',15,'#ffffff',True).pack(anchor='w',padx=22,pady=(28,0))
        self.label(side,'게임 관리',10,MUTED).pack(anchor='w',padx=22,pady=(0,28))
        self.pages={};self.nav={}
        main=tk.Frame(r,bg=BG);main.pack(side='left',fill='both',expand=True)
        self.notice=self.label(main,'',10,RED)
        self.notice.configure(justify='left',wraplength=760)
        self.main=tk.Frame(main,bg=BG);self.main.pack(fill='both',expand=True)
        self.inline_panel=None
        # 2026-12-02 user: '학습 · 승률' 탭 — 머신러닝 지표·실전 승률 그래프 (swmanager/ml_page.py, 설계 34 §7.10).
        for key,title in [('overview','계정 현황'),('honor','통계'),('ml','학습 · 승률'),('history','최근 동작'),('settings','설정 · 카카오')]:
            page=tk.Frame(self.main,bg=BG);self.pages[key]=page
            b=self.button(side,title,lambda k=key:self.show_page(k),SIDE,MUTED)
            b.configure(anchor='w',padx=14,pady=9,font=(FONT,10,'bold'))
            b.pack(fill='x',padx=10,pady=2);self.nav[key]=b
        bottom=tk.Frame(side,bg=SIDE);bottom.pack(side='bottom',fill='x',padx=14,pady=18)
        self.label(bottom,'F8  긴급정지',9,MUTED).pack(anchor='w',pady=(0,6))
        self.button(bottom,'전체 긴급정지',lambda:self.async_call(manager.emergency_stop),DANGER_BG,'#ffd5dc').pack(fill='x')
        # 2026-11-24 user item 5: emergency state reset (all accounts).
        self.button(bottom,'전체 상태 리셋',self.reset_all_ui,WARN_BG,AMBER).pack(fill='x',pady=(6,0))
        self.label(bottom,'1.12.11  ·  '+manager.cfg['mode'].upper(),8,'#5f6f86').pack(anchor='w',pady=(14,0))
        overview=self.pages['overview']
        header=tk.Frame(overview,bg=BG);header.pack(fill='x',padx=26,pady=(22,2))
        self.label(header,'계정 현황',20,bold=True).pack(side='left')
        self.summary=tk.Label(header,text='',font=(FONT,10,'bold'),bg=CARD,fg=GREEN,padx=12,pady=4)
        self.summary.pack(side='right')
        self.label(overview,'계정별 진행 상태를 확인하고, 카드의 버튼으로 다음 전투를 선택하세요.',9,MUTED).pack(anchor='w',padx=28,pady=(0,12))
        # 2026-11-30 UI 정리: 흩어져 있던 일괄 버튼 다섯 줄을 한 카드에 모은다.
        # 왼쪽 고정폭 구분 · 시작=PRIMARY, 중지/조회=보조 버튼 · 결과는 카드 아래 결과 상자(상태 줄).
        panel=tk.Frame(overview,bg=CARD,padx=16,pady=10,highlightthickness=1,highlightbackground=LINE)
        panel.pack(fill='x',padx=(26,28),pady=(0,12))
        self.label(panel,'전체 계정 일괄 작업',11,TEXT,True).grid(row=0,column=0,columnspan=3,sticky='w',pady=(0,6))
        panel.grid_columnconfigure(2,weight=1)
        def batch_row(row,title,items,hint=''):
            self.label(panel,title,9,MUTED,True).grid(row=row,column=0,sticky='w',padx=(0,14),pady=3)
            line=tk.Frame(panel,bg=CARD);line.grid(row=row,column=1,columnspan=2,sticky='w',pady=3)
            made=[]
            for item in items:
                if item=='|':
                    tk.Frame(line,bg=LINE,width=1,height=22).pack(side='left',padx=(6,14));continue
                if isinstance(item,str):
                    self.label(line,item,9,MUTED,True).pack(side='left',padx=(0,10));continue
                text,command,primary=item
                b=self.button(line,text,command,*((PRIMARY,'#ffffff') if primary else ()))
                b.configure(pady=5,padx=11);b.pack(side='left',padx=(0,6));made.append(b)
            if hint:self.label(line,hint,8,MUTED).pack(side='left',padx=(6,0))
            return made
        self.arena_batch_buttons={}
        arena=[('arena','일반아레나'),('dimension_arena','차원아레나'),('world_arena','월드아레나'),('world_boss','월드보스')]
        made=batch_row(1,'아레나 · 보스',[(t+' 시작',lambda a=a:self.start_all_arena(a),True) for a,t in arena])
        self.arena_batch_buttons=dict(zip([a for a,_ in arena],made))
        # 2026-11-28 user: "전체 8시간 탐색전투 시작 카톡 관리자 둘다 버튼" (design 06): same request as Kakao.
        batch_row(2,'탐색전투',[('8시간 탐색 시작',self.start_all_exploration,True)],'번개 부족 시 계정마다 크리스탈 150 · 이 요청 1회만')
        # 2026-11-29 22:50 user: 리플레이 수집 카톡·관리자 (swmanager/replay_study.py, design 09).
        batch_row(3,'리플레이',[('수집 시작',lambda:self.replay_study('전체 리플레이 수집'),True),
                                ('수집 중지',lambda:self.replay_study('전체 리플레이 중지'),False),
                                ('수집 현황',lambda:self.replay_study('전체 리플레이 현황'),False)],'관전 녹화 · 100경기마다 자동 분석')
        # 2026-12-15 user: "일괄 시탑노말 시탑하드도 기능만들어줘요" (design 08): 계정별 시험의탑 버튼과 같은 요청을 모든 계정에.
        batch_row(4,'시험의탑',[('노말 시작',lambda:self.start_all_tower('normal'),True),
                                ('하드 시작',lambda:self.start_all_tower('hard'),True),
                                ('중지',lambda:self.start_all_tower('stop'),False)],'기존 5마리 · 10층씩 100층까지 · 크리스탈 구매 없음')
        result=tk.Frame(panel,bg='#0f1620',padx=12,pady=7);result.grid(row=5,column=0,columnspan=3,sticky='ew',pady=(8,0))
        self.label(result,'요청 결과',8,MUTED,True).pack(anchor='w')
        self.arena_batch_result=self.label(result,'버튼을 누르면 계정별 접수 결과가 여기에 표시됩니다. 현재 전투·보상 정리 후 진행합니다.',9,MUTED)
        self.arena_batch_result.configure(justify='left',wraplength=820)
        self.arena_batch_result.pack(fill='x',pady=(2,0))
        result.bind('<Configure>',lambda e:self.arena_batch_result.configure(wraplength=max(300,e.width-28)))
        host=tk.Frame(overview,bg=BG);host.pack(fill='both',expand=True)
        canvas=tk.Canvas(host,bg=BG,highlightthickness=0)
        scrollbar=ttk.Scrollbar(host,orient='vertical')
        scrollbar.pack(side='right',fill='y');canvas.pack(side='left',fill='both',expand=True)
        cards_parent=tk.Frame(canvas,bg=BG);item=canvas.create_window((0,0),window=cards_parent,anchor='nw')
        canvas.bind('<Configure>',lambda e:canvas.itemconfigure(item,width=e.width))
        # 2026-12-03 스크롤 버벅임(설계 12): 휠·스크롤 영역·스크롤바를 Tcl에서만(작은 휠 값도 쌓아서 이동, 파이썬 콜백 없음)
        ui_scroll.attach(r,canvas,self.pages['overview'],cards_parent,scrollbar)
        for w in manager.workers:
            # 2026-11-11 user: the cards were long and cluttered. One compact
            # card per account: name/badge, headline, resource chips, one note.
            card=tk.Frame(cards_parent,bg=CARD,padx=18,pady=14,highlightthickness=1,highlightbackground=LINE)
            card.pack(fill='x',padx=(26,14),pady=(0,12))
            middle=tk.Frame(card,bg=CARD);middle.pack(fill='x')
            visual=tk.Frame(middle,bg=CARD);visual.pack(side='right',padx=(16,0),anchor='n')
            blank=ImageTk.PhotoImage(Image.new('RGB',THUMB,'#0f1620'))
            preview=tk.Label(visual,bg='#0f1620',image=blank,width=THUMB[0],height=THUMB[1],cursor='hand2');preview.image=blank
            preview.pack();preview.bind('<Button-1>',lambda e,worker=w:self.preview(worker))
            info=self.label(visual,'화면 확인 대기',8,MUTED);info.pack(anchor='e',pady=(3,0))
            body=tk.Frame(middle,bg=CARD);body.pack(side='left',fill='both',expand=True)
            top=tk.Frame(body,bg=CARD);top.pack(fill='x')
            self.label(top,self.account_name(w),13,bold=True).pack(side='left')
            tier=tk.Label(top,text='',font=(FONT,8,'bold'),bg=CARD,fg=MUTED,padx=8,pady=1)
            tier.pack(side='left',padx=(8,0))
            title=self.label(top,'현재 작업 확인 중',10,MUTED);title.pack(side='left',padx=(10,0))
            state=self.label(top,'연결 대기',10,BLUE,True);state.pack(side='right')
            count=self.label(body,'연결 대기',14,bold=True);count.configure(justify='left');count.pack(anchor='w',pady=(6,8))
            refresh=self.label(body,'',10,AMBER,True)
            chips=tk.Frame(body,bg=CARD);chips.pack(fill='x')
            bar=ProgressTrack(body);bar.pack(fill='x',pady=(8,0))
            reason=self.label(body,'',9,MUTED);reason.configure(justify='left');reason.pack(anchor='w',pady=(6,0))
            body.bind('<Configure>',lambda e,labels=(count,reason):[label.configure(wraplength=max(160,e.width-4)) for label in labels])
            tk.Frame(card,bg=LINE,height=1).pack(fill='x',pady=(12,10))
            actions=tk.Frame(card,bg=CARD);actions.pack(fill='x')
            self.button(actions,'월드아레나 검증' if w.account.get('observation_only') else '전투 선택',lambda worker=w:self.activity_dialog(worker),PRIMARY,'#ffffff').pack(side='left',padx=(0,6))
            toggle=self.button(actions,'일시정지',lambda worker=w:self.pause_worker(worker));toggle.pack(side='left',padx=(0,6))
            self.button(actions,'화면 보기',lambda worker=w:self.preview(worker)).pack(side='left')
            self.button(actions,'상세 보기',lambda worker=w:self.detail_dialog(worker)).pack(side='right')
            self.button(actions,'상태 리셋',lambda worker=w:self.reset_worker_ui(worker),WARN_BG,AMBER).pack(side='right',padx=(0,6))
            self.rows.append(dict(worker=w,state=state,title=title,count=count,bar=bar,info=info,chips=chips,chip_signature=None,tier=tier,card=card,
                                  reason=reason,preview=preview,toggle=toggle,seen=None,photo=None,refresh=refresh))
        lower=tk.Frame(overview,bg=BG);lower.pack(fill='x',padx=28,pady=(8,18))
        self.label(lower,'전투 선택 시 진행 중인 작업과 보상을 먼저 정리합니다.',9,MUTED).pack(side='left')
        self.button(lower,'모두 재개',self.resume_all).pack(side='right')
        self.build_honor_page(self.pages['honor'])
        self.ml_page=None
        try:
            from .ml_page import MlPage
            self.ml_page=MlPage(self,self.pages['ml'])
        except Exception as exc:  # 그래프 탭 오류가 관리자 시작을 막지 않게
            self.label(self.pages['ml'],'학습 · 승률 화면을 만들지 못했습니다: '+str(exc),10,RED).pack(anchor='w',padx=28,pady=28)
        history=self.pages['history']
        self.label(history,'최근 동작',20,bold=True).pack(anchor='w',padx=28,pady=(26,6))
        self.label(history,'계정별 최근 작업 20건을 시간순으로 표시합니다.',10,MUTED).pack(anchor='w',padx=28,pady=(0,20))
        self.log=tk.Text(history,bg=CARD,fg=TEXT,relief='flat',padx=18,pady=18,font=('맑은 고딕',10),state='disabled',wrap='word')
        self.log.pack(fill='both',expand=True,padx=28,pady=(0,28));self.log_signature=None
        settings=self.pages['settings']
        self.label(settings,'설정 · 카카오',20,bold=True).pack(anchor='w',padx=28,pady=(26,6))
        self.label(settings,'현황 이미지 갱신과 연결 상태를 관리합니다.',10,MUTED).pack(anchor='w',padx=28,pady=(0,22))
        panel=tk.Frame(settings,bg=CARD,padx=22,pady=22);panel.pack(fill='x',padx=28,pady=(0,16))
        self.label(panel,'현황 이미지 갱신',14,bold=True).pack(anchor='w')
        self.label(panel,'카톡에서 조회할 현황을 준비하는 주기입니다. 자동 메시지 발송 간격이 아닙니다.',10,MUTED).pack(anchor='w',pady=(6,16))
        controls=tk.Frame(panel,bg=CARD);controls.pack(fill='x')
        self.minutes=tk.StringVar(value=str(manager.report_interval))
        tk.Spinbox(controls,from_=1,to=1440,textvariable=self.minutes,width=5,bg=BG,fg=TEXT,relief='flat',font=('맑은 고딕',12)).pack(side='left')
        self.label(controls,'분마다',11,MUTED).pack(side='left',padx=8)
        self.button(controls,'저장',self.save_settings,PRIMARY,'#ffffff').pack(side='left',padx=(8,16))
        self.button(controls,'현황 이미지 갱신',self.send_report).pack(side='left')
        self.delivery=self.label(panel,'',10,MUTED);self.delivery.configure(wraplength=690,justify='left');self.delivery.pack(anchor='w',pady=(16,0))
        morning=tk.Frame(settings,bg=CARD,padx=22,pady=16);morning.pack(fill='x',padx=28,pady=(0,12))
        self.label(morning,'아침 자동 시작',14,bold=True).pack(anchor='w')
        self.morning_status=self.label(morning,'',10,MUTED);self.morning_status.configure(wraplength=690,justify='left');self.morning_status.pack(anchor='w',pady=(8,12))
        self.morning_enabled=tk.BooleanVar(value=manager.daily_startup.settings.get('enabled',False))
        tk.Checkbutton(morning,text='매일 오전 8시 자동 시작',variable=self.morning_enabled,
                       command=lambda:manager.daily_startup.set_enabled(self.morning_enabled.get()),
                       bg=CARD,fg=TEXT,selectcolor=BG,activebackground=CARD).pack(anchor='w')
        self.button(morning,'지금 시작 준비 · 정지 유지',lambda:self.display_notice(manager.daily_startup.request())).pack(anchor='w',pady=(8,0))
        connect=tk.Frame(settings,bg=CARD,padx=22,pady=22);connect.pack(fill='x',padx=28)
        self.label(connect,'카카오 연결',14,bold=True).pack(anchor='w')
        self.connection=self.label(connect,'',10,MUTED);self.connection.configure(wraplength=690,justify='left');self.connection.pack(anchor='w',pady=(8,18))
        buttons=tk.Frame(connect,bg=CARD);buttons.pack(fill='x')
        if manager.image_bridge:self.button(buttons,'현황 이미지 열기',self.open_image_bridge).pack(side='left',padx=(0,8))
        if manager.connector:
            from .connector import setup_dialog
            self.button(buttons,'연결 설정',lambda:setup_dialog(self.open_panel('카카오 채널 연결 설정'),manager)).pack(side='left')
        self.label(settings,'크리스탈 사용 안 함 (2026-11-18): 번개·탐색·월드보스·시험의탑 충전 구매 없음\n번개 부족 시 자연 회복 대기 · 50 이상이면 던전 자동 재개\n아레나: 날개 5개 이상 · 차원던전: 마을 대기 중 붉은번개 100 이상이면 인페라스',9,MUTED,justify='left').pack(anchor='w',padx=28,pady=20)
        self.show_page('overview');r.protocol('WM_DELETE_WINDOW',r.destroy)

    def build_honor_page(self,page):
        """User 2026-11-13: World Arena honor medals per account, spreadsheet-like."""
        header=tk.Frame(page,bg=BG);header.pack(fill='x',padx=26,pady=(24,4))
        self.label(header,'통계',20,bold=True).pack(side='left')
        self.button(header,'엑셀로 열기',self.open_honor_excel,PRIMARY,'#ffffff').pack(side='right')
        self.button(header,'새로고침',lambda:self.refresh_honor(sync=True)).pack(side='right',padx=(0,8))
        self.honor_note=self.label(page,'월드아레나 로비의 훈장 수를 매 경기 시작 때 읽어 계정별로 기록합니다.',10,MUTED)
        self.honor_note.pack(anchor='w',padx=28,pady=(0,12))
        self.honor_cards=tk.Frame(page,bg=BG);self.honor_cards.pack(fill='x',padx=26)
        tabs=tk.Frame(page,bg=BG);tabs.pack(fill='x',padx=26,pady=(14,6))
        # 2026-11-13 user: 명예훈장 is one tab with its own 일별/월별/연별 switch.
        self.honor_view='battles';self.honor_period='daily';self.honor_tabs={};self.honor_periods={}
        for key,title in [('battles','날짜별 기록'),('honor','월드아레나 훈장'),('matches','월드아레나 경기별')]:
            b=self.button(tabs,title,lambda k=key:self.show_honor_table(k));b.pack(side='left',padx=(0,6));self.honor_tabs[key]=b
        self.honor_sub=tk.Frame(page,bg=BG)
        for key,title in [('daily','일별'),('monthly','월별'),('yearly','연별')]:
            b=self.button(self.honor_sub,title,lambda k=key:self.show_honor_period(k));b.pack(side='left',padx=(0,4));self.honor_periods[key]=b
        self.honor_tabs_frame=tabs
        style=ttk.Style(self.root)
        style.configure('Honor.Treeview',background=CARD,fieldbackground=CARD,foreground=TEXT,rowheight=26,font=('맑은 고딕',10),borderwidth=0)
        style.configure('Honor.Treeview.Heading',background=SURFACE,foreground=TEXT,font=('맑은 고딕',10,'bold'),relief='flat')
        style.map('Honor.Treeview',background=[('selected','#2b4a73')])
        style.map('Honor.Treeview.Heading',background=[('active','#2f4562')])
        holder=tk.Frame(page,bg=BG);holder.pack(fill='both',expand=True,padx=26,pady=(0,22))
        self.honor_tree=ttk.Treeview(holder,style='Honor.Treeview',show='headings')
        scroll=ttk.Scrollbar(holder,orient='vertical',command=self.honor_tree.yview)
        self.honor_tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y');self.honor_tree.pack(side='left',fill='both',expand=True)
        self.honor_report=None

    def refresh_honor(self,sync=False):
        ledger=self.manager.honor
        def work():
            try:
                if sync:ledger.sync()
                report=ledger.report()
                from .stats import today_rows
                rows=today_rows(self.manager)[0]
            except Exception as exc:
                self.root.after(0,lambda:self.display_notice('통계 읽기 실패: '+str(exc)));return
            self.root.after(0,lambda:self.render_honor(report,rows))
        threading.Thread(target=work,daemon=True,name='honor-view').start()

    def render_honor(self,report,rows=None):
        """2026-11-13 user: '통계' cards — one aligned 'label : value' row each."""
        self.honor_report=report
        for child in self.honor_cards.winfo_children():child.destroy()
        count=max(1,len(rows or []))
        width=max(self.honor_cards.winfo_width(),self.root.winfo_width()-242)
        wrap=max(90,min(230,(width-10*count)//count-130))
        for column,(account,items) in enumerate(rows or []):
            card=tk.Frame(self.honor_cards,bg=CARD,padx=18,pady=14,highlightthickness=1,highlightbackground=LINE)
            card.grid(row=0,column=column,sticky='nsew',padx=(0,10))
            self.honor_cards.grid_columnconfigure(column,weight=1,uniform='stats')
            self.label(card,self.account_name(account),13,bold=True).grid(row=0,column=0,columnspan=2,sticky='w',pady=(0,8))
            for r,(label,value) in enumerate(items,1):
                self.label(card,label,10,MUTED).grid(row=r,column=0,sticky='nw',pady=3,padx=(0,14))
                cell=tk.Frame(card,bg=CARD);cell.grid(row=r,column=1,sticky='w',pady=3)
                record,_,medal=value.partition('  |  ')
                value=self.label(cell,record,11);value.configure(wraplength=wrap,justify='left');value.pack(anchor='w')
                if medal:
                    if medal.startswith('훈장'):
                        value=self.label(cell,medal,10,'#ffd17a',True)
                        value.configure(wraplength=wrap,justify='left');value.pack(anchor='w')
                    else:
                        value=self.label(cell,medal,11);value.configure(wraplength=wrap,justify='left');value.pack(anchor='w')
        self.honor_note.configure(text=f"{report['generated']:%m.%d %H:%M} 기준 · 오늘 통계 (아래 표: 날짜별 기록)")
        self.show_honor_table(self.honor_view)

    def show_honor_period(self,period):
        self.honor_period=period;self.show_honor_table('honor')

    def show_honor_table(self,key):
        from .honor import number
        if key in ('daily','monthly','yearly'):self.honor_period,key=key,'honor'
        self.honor_view=key
        for k,b in self.honor_tabs.items():self.paint(b,PRIMARY if k==key else SURFACE,'#ffffff' if k==key else TEXT)
        if key=='honor':
            self.honor_sub.pack(fill='x',padx=26,pady=(0,6),after=self.honor_tabs_frame)
            for k,b in self.honor_periods.items():
                self.paint(b,'#34507c' if k==self.honor_period else CHIP_BG,TEXT)
            key=self.honor_period
        else:self.honor_sub.pack_forget()
        report=self.honor_report;tree=self.honor_tree
        if report is None:return
        accounts=report['accounts']
        if key=='battles':
            # 2026-11-13: Arena / Dimension Arena W-L and energy spent per day.
            from .battle_log import shared
            log=shared(self.manager.cfg['data_dir'])
            # One row per day and account: every result and resource in one line.
            columns=['날짜','계정','월드아레나','월드아레나 훈장','아레나','아레나 훈장','차원 아레나','번개','붉은 번개']
            battles=log.report();medals={k:v for k,v in report['daily']}
            rows=[]
            for period in sorted({k for k in battles if len(k)==10}|set(medals),reverse=True):
                for account in sorted(set(battles.get(period,{}))|set(medals.get(period,{}))):
                    c=battles.get(period,{}).get(account,{});m=medals.get(period,{}).get(account,{})
                    if not (c or m.get('matches')):continue
                    wa=f"{m['wins']}승 {m['matches']-m['wins']}패" if m.get('matches') else '-'
                    rows.append([period[5:].replace('-','.'),self.account_name(account),
                                 f"+{m.get('gain',0):,}" if m.get('matches') else '-',wa,
                                 f"+{c['arena_medals']:,}" if c.get('arena_medals') else '-',
                                 log.record_text(c,'arena').replace('승','승 ').replace('패','패 ').strip(),
                                 log.record_text(c,'dimension_arena').replace('승','승 ').replace('패','패 ').strip(),
                                 (f"{c.get('energy_used',0):,}"+(f" (+{c['energy_bought']:,})" if c.get('energy_bought') else '')) if c else '-',
                                 f"{c.get('red_used',0):,}" if c else '-'])
            tree.delete(*tree.get_children());tree.configure(columns=columns)
            # Each content's record next to its own medals (user 2026-11-13).
            rows=[[r[0],r[1],r[3],r[2],r[5],r[4],r[6],r[7],r[8]] for r in rows]
            for c in columns:tree.heading(c,text=c);tree.column(c,width=60 if c in ('날짜','계정') else 108,anchor='center')
            for row in rows:tree.insert('','end',values=row)
            return
        if key=='matches':
            columns=['일시','계정','결과','시작 시 보유','획득','확인','비고']
            rows=[]
            for m in sorted(report['matches'],key=lambda m:m['at'],reverse=True)[:300]:
                rows.append([m['at'].astimezone().strftime('%m.%d %H:%M'),self.account_name(m['account']),
                             '승' if m['win'] else '패',number(m['balance']),
                             '확인 대기' if m['source']=='확인 대기' else '+'+str(m['gain']),m['source'],
                             ('부전승 · ' if m['forfeit'] else '')+m.get('method','')])
        else:
            label={'daily':'날짜','monthly':'월','yearly':'연도'}[key]
            from .honor import record,combined,forfeit_note
            # User 2026-11-13: win/loss and win rate per day, month and year.
            columns=[label]+[self.account_name(a)+' '+part for a in accounts for part in ('획득','전적')]+['합계 획득','합계 전적']
            rows=[]
            for period,cells in report[key]:
                line=[period]
                for c in [cells[a] for a in accounts]+[combined(cells)]:
                    gain=('+'+number(c['gain'])) if c['matches'] else '-'
                    if c.get('pending'):gain+=f" (대기 {c['pending']}경기)"
                    line+=[gain,record(c,True)+forfeit_note(c,True)]
                rows.append(line)
        tree.delete(*tree.get_children())
        tree.configure(columns=columns)
        for c in columns:
            tree.heading(c,text=c);tree.column(c,width=90 if c in ('일시','날짜','월','연도') else 165 if c.endswith('전적') else 78,anchor='center')
        for row in rows:tree.insert('','end',values=row)

    def open_honor_excel(self):
        def work():
            try:
                path=self.manager.honor.export_xlsx()
                os.startfile(str(path))
            except Exception as exc:
                self.root.after(0,lambda:self.display_notice('명예훈장 엑셀 열기 실패: '+str(exc)))
        threading.Thread(target=work,daemon=True,name='honor-excel').start()

    def show_page(self,key):
        if self.inline_panel:
            self.inline_panel.destroy();self.inline_panel=None
        for name,page in self.pages.items():
            page.pack_forget();self.paint(self.nav[name],'#22324a' if key==name else SIDE,'#ffffff' if key==name else MUTED)
        self.pages[key].pack(fill='both',expand=True)
        if key=='honor':self.refresh_honor()
        if key=='ml' and self.ml_page:self.ml_page.refresh()
        # 2026-12-03: 카드는 개요가 보일 때만 갱신하므로 돌아오면 바로 한 번 그림(0.75 s 기다리지 않게)
        if key=='overview':self.root.after_idle(lambda:[self.render_row(row,row['worker'],row['worker'].status()) for row in self.rows])

    def open_panel(self,title):
        if self.inline_panel:self.inline_panel.destroy()
        for page in self.pages.values():page.pack_forget()
        panel=tk.Frame(self.main,bg=BG);panel.pack(fill='both',expand=True)
        self.inline_panel=panel
        header=tk.Frame(panel,bg=BG);header.pack(fill='x',padx=22,pady=(18,0))
        self.label(header,title,15,MUTED,True).pack(side='left')
        self.button(header,'계정 현황',self.close_panel).pack(side='right')
        content=tk.Frame(panel,bg=BG);content.pack(fill='both',expand=True)
        return content

    def close_panel(self):
        self.show_page('overview')

    def display_notice(self,text):
        self.notice.configure(text=text)
        if not self.notice.winfo_ismapped():
            self.notice.pack(side='bottom',before=self.main,fill='x',padx=26,pady=(4,12))

    RESET_TEXT=('진행 중 상태(월드아레나·아레나·전환 요청·일시정지)를 초기화하고 '
                '현재 화면부터 일반 관리로 다시 시작합니다.'+chr(10)+'구매/판매 기록과 전적은 유지됩니다.')

    def reset_worker_ui(self,worker):
        from tkinter import messagebox
        if not messagebox.askyesno('상태 리셋',self.account_name(worker)+chr(10)*2+self.RESET_TEXT,parent=self.root):return
        from .state_reset import reset_worker
        self.async_call(lambda:self.errors.append(reset_worker(worker)))

    def reset_all_ui(self):
        from tkinter import messagebox
        if not messagebox.askyesno('전체 상태 리셋','모든 계정'+chr(10)*2+self.RESET_TEXT,parent=self.root):return
        from .state_reset import reset_all
        self.async_call(lambda:self.errors.extend(reset_all(self.manager)))

    def pause_worker(self,worker):
        self.async_call(lambda:worker.start_remote(uuid.uuid4().hex,'pause',lambda *args:None))

    def activity_dialog(self,worker):
        if worker.account.get('activity_mode')=='world_arena_only':
            return self.world_arena_dialog(worker)
        if worker.account.get('observation_only'):
            win=self.open_panel(self.account_name(worker)+' · 월드아레나 검증')
            self.label(win,self.account_name(worker)+' 전용 검증',20,bold=True).pack(anchor='w',padx=24,pady=(22,12))
            cycle=worker.world_cycle;task=cycle.task if cycle else {}
            self.label(win,'월드아레나 날개: '+str(task.get('remaining','미확인'))+' / 30',12).pack(anchor='w',padx=24,pady=6)
            self.label(win,'밴픽·스킬 화면 어댑터 검증 대기\n자동 매칭 차단 · 계정별 검증 허용 설정 필요',11,MUTED).pack(anchor='w',padx=24,pady=12)
            self.button(win,'닫기',self.close_panel).pack(anchor='e',padx=24,pady=18)
            return
        win=self.open_panel(self.account_name(worker)+' · 전투 선택')
        self.label(win,'다음 전투 선택',20,bold=True).pack(anchor='w',padx=24,pady=(22,6))
        self.label(win,'현재 작업과 보상 정리 후 이동합니다. 기존 편성을 사용합니다.',10,MUTED).pack(anchor='w',padx=24,pady=(0,20))
        for name,detail,callback in [
            ('아메리아 축복 모드','죽던·용던·거던 / 소진 후 일반 관리',lambda:self.blessing_dialog(worker)),
            ('던전 · 레이드','거던 · 용던 · 죽던 · 레이드 5단계 / 30회',lambda:self.dungeon_dialog(worker)),
            ('시험의탑','노말 · 하드 / 10층씩 자동 진행',lambda:self.tower_dialog(worker)),
            ('차원던전','6개 지역 · 5단계 / 획득 룬 확인',lambda:self.dimension_dialog(worker)),
            ('아레나','날개 소모 후 하던 던전 이어서 진행',lambda:self.select_activity(worker,'arena')),
            ('차원 아레나','맨 왼쪽 상대 · 날개 0개까지 전투',lambda:self.select_activity(worker,'dimension_arena')),
            ('월드보스','몬스터 자동배치 · 오늘 최대 3회',lambda:self.world_boss_dialog(worker)),
            ('탐색 8시간 시작','진행 중이면 시간 확인 · 번개 부족 시 크리스탈 150 1회',lambda:self.select_activity(worker,'exploration:start')),
            ('월드아레나','랭킹전 · 로컬 엔진 / 요청당 총 30판',lambda:self.world_arena_dialog(worker)),
            ('리플레이 수집','관리 정지 → 관전 리플레이 녹화 / 중지하면 관리 재개',lambda:self.replay_study(worker.id.removeprefix('account')+'번 리플레이 수집')),
            ('리플레이 수집 중지','현재 경기 정리 후 마을 복귀 · 관리 재개',lambda:self.replay_study(worker.id.removeprefix('account')+'번 리플레이 중지'))]:
            def choose(cb=callback):self.close_panel();cb()
            b=self.button(win,name+'   →   '+detail,choose);b.configure(anchor='w',padx=18,pady=9,font=(FONT,10,'bold'))
            b.pack(fill='x',padx=24,pady=3)
        self.button(win,'닫기',self.close_panel).pack(anchor='e',padx=24,pady=18)

    def world_boss_dialog(self,worker):
        win=self.open_panel(self.account_name(worker)+' · 월드보스')
        daily=worker.world_boss.daily();auto=bool(worker.store.flag(worker.id,'world_boss_auto'))
        self.label(win,f"월드보스 · 오늘 {daily['played']}/3회",20,bold=True).pack(anchor='w',padx=24,pady=(22,10))
        from .world_boss import unavailable_text
        info=worker.world_boss.available_info()
        if info:self.label(win,unavailable_text(info)+' · 그때 자동 진행',12,bold=True).pack(anchor='w',padx=24,pady=(0,6))
        self.label(win,'매 판 몬스터 자동배치 · 크리스탈 사용 안 함\n번개 부족 시 남은 횟수 유지',10,MUTED).pack(anchor='w',padx=24,pady=10)
        self.button(win,'오늘 남은 횟수 실행',lambda:self.select_activity(worker,'world_boss')).pack(fill='x',padx=24,pady=6)
        self.button(win,'현재 판 종료 후 중지',lambda:self.select_activity(worker,'world_boss:stop')).pack(fill='x',padx=24,pady=6)
        def toggle():
            worker.store.flag(worker.id,'world_boss_auto',not auto)
            self.world_boss_dialog(worker)
        self.button(win,'매일 자동 '+('끄기' if auto else '켜기'),toggle).pack(fill='x',padx=24,pady=6)
        self.button(win,'닫기',self.close_panel).pack(anchor='e',padx=24,pady=18)

    def blessing_dialog(self,worker):
        from .blessing_mode import task
        win=self.open_panel(self.account_name(worker)+' · 아메리아 축복 모드')
        t=task(worker)
        self.label(win,'아메리아 축복 모드',20,bold=True).pack(anchor='w',padx=24,pady=20)
        phase={'running':'축복 소진 중','settling':'보상 정리·메인 복귀','completed':'축복 완료 · 일반 관리'}.get(t.get('phase'),'선택 전')
        self.label(win,phase+'\n축복 소진 중 잔액 유지 기준 없이 번개 충전\n소진 후 일반 관리 · 번개 50 이상 던전 재개 · 아레나·탐색 계속',11,MUTED).pack(anchor='w',padx=24,pady=10)
        for name,target in [('죽던','death'),('용던','dragon'),('거던','giant'),('소진 종료·메인 복귀','stop'),('모드 해제·일반 관리','off')]:
            def choose(key=target):
                self.close_panel();self.select_activity(worker,'blessing:'+key)
            self.button(win,name,choose).pack(fill='x',padx=24,pady=5)

    def world_arena_dialog(self,worker):
        win=self.open_panel(self.account_name(worker)+' · 월드아레나')
        self.label(win,'월드아레나 · 랭킹전',20,bold=True).pack(anchor='w',padx=24,pady=(22,10))
        cycle=worker.world_cycle;task=cycle.task if cycle else {}
        batch=task.get('batch_request') or {}
        from .reports import daily_rta_score
        summary=daily_rta_score(task,time.time())
        self.label(win,f"오늘 {summary.get('played',0)}/30판 · {summary.get('wins',0)}승 {summary.get('losses',0)}패",12).pack(anchor='w',padx=24,pady=5)
        text=(task.get('start_error') or task.get('start_wait_reason') or
              '마을·일반 아레나에서 월드아레나 로비로 이동합니다.\n두 계정은 독립적으로 실행하며 날개가 0개가 되면 종료합니다.')
        self.label(win,text,10,MUTED).pack(anchor='w',padx=24,pady=(4,16))
        def batch():
            self.close_panel()
            self.start_world_arena_batch(worker)
        self.button(win,'월드아레나 날개 소진 시작 / 이어하기',batch,PRIMARY,'#ffffff').pack(fill='x',padx=24,pady=5)
        # 2026-12-14 design 43 §8 (user "스페셜리그 버튼누르면 월드아레나처럼 바로 진행할수있게" / "버튼 만들어"):
        # the same World Arena run with the 20-star draft on this account; no restart, takes effect from the next match.
        from rta_local import special_league as league
        league_on=league.manual_on(worker.id)
        def special(on=True):
            self.close_panel()
            def run():
                try:text=self.special_league_switch(worker,on)
                except ValueError as exc:text=str(exc)
                self.root.after(0,lambda:self.display_notice(text))
            threading.Thread(target=run,daemon=True).start()
        colors=(PRIMARY,'#ffffff') if league_on else ()
        self.button(win,'스페셜 리그(20성) 시작 / 이어하기'+(' · 켜짐' if league_on else ''),special,
                    *colors).pack(fill='x',padx=24,pady=5)
        if league_on:
            self.button(win,'스페셜 리그 끄기 (월드아레나 드래프트로)',lambda:special(False)).pack(fill='x',padx=24,pady=5)
        def stop():
            if cycle:
                with worker.control:cycle.stop_validation()
        self.button(win,'새 매칭 중지',lambda:self.async_call(stop)).pack(fill='x',padx=24,pady=5)
        # 2026-12-10 design 42: a rotated slot (3번 희옥/훈익) switches on request, optionally then World Arena 30.
        from . import identity_rotation as rotation
        if rotation.settings(worker.account) and worker.account.get('identities'):
            current=rotation.current_key(worker.account)
            for key in rotation.order(worker.account):
                if key==current:continue
                name=rotation.target_of(worker.account,key)[0] or key
                def switch(key=key,wa=False):
                    self.close_panel()
                    def run():
                        try:text=rotation.request_user(self.manager,worker,key,world_arena=wa)
                        except ValueError as exc:text=str(exc)
                        self.root.after(0,lambda:self.display_notice(text))
                    threading.Thread(target=run,daemon=True).start()
                self.button(win,name+' 전환 후 월드아레나 30판',lambda k=key:switch(k,True)).pack(fill='x',padx=24,pady=5)
                self.button(win,name+'으로 전환만',lambda k=key:switch(k,False)).pack(fill='x',padx=24,pady=5)
        self.button(win,'닫기',self.close_panel).pack(anchor='e',padx=24,pady=16)

    def special_league_switch(self,worker,on):
        """Design 43 §8: turn the 20-star draft on/off for this account (kept across restarts) and, when on, start the
        World Arena batch exactly like '월드아레나 날개 소진 시작'. Refusals come back as the status-line text."""
        from rta_local import special_league as league
        from rta_local.policy import LocalController
        name=self.account_name(worker);cycle=worker.world_cycle
        if cycle is None:raise ValueError(name+': 월드아레나 프로필을 먼저 연결해야 합니다.')
        section=self.manager.cfg.get('special_league') or {}
        if on and section.get('enabled') is False:
            raise ValueError(name+': manager-config.json special_league.enabled=false라 켜지 않았습니다.')
        controller=cycle.runtime.controller
        if not isinstance(controller,LocalController):
            raise ValueError(name+': 월드아레나 엔진 준비 전입니다. 잠시 뒤 다시 눌러 주세요.')
        if on:
            ok,fill=league.team_possible(controller.favorites)
            if not ok:
                raise ValueError(f'{name}: 즐겨찾기 {len(set(controller.favorites))}마리로는 20성 팀을 만들 수 없습니다'
                                 f'(가장 싼 5마리 {fill}성). 게임 즐겨찾기에 태생 2~4성을 넣고 초상 등록 뒤 다시 눌러 주세요.')
        with worker.control:
            league.switch_controller(controller,on,section=section)
            worker.history.append((time.time(),'스페셜 리그 20성 '+('켬' if on else '끔')))
        if not on:return name+': 스페셜 리그 끔 · 다음 경기부터 월드아레나 드래프트'
        self.start_world_arena_batch(worker)
        return name+': 스페셜 리그(20성) 켬 · 다음 경기부터 20성 드래프트 · 날개 소진 진행 시작'

    def start_world_arena(self,worker,daily=False):
        def run():
            if worker.world_cycle is None:raise ValueError('월드아레나 프로필을 먼저 연결해야 합니다.')
            if worker.world_cycle.task.get('automation_blocked'):raise ValueError('월드아레나 자동 전투 오류 점검 중입니다. 추가 매칭은 차단했습니다.')
            self.manager.resume_worker(worker)
            with worker.control:
                message=worker.world_cycle.request_start(daily)
                worker.history.append((time.time(),message))
        self.async_call(run)

    def start_world_arena_batch(self,worker):
        def run():
            if worker.world_cycle is None:raise ValueError('월드아레나 프로필을 먼저 연결해야 합니다.')
            # Validate/save intent before releasing an account pause. Actual
            # queue admission and all game decisions belong to the worker.
            with worker.control:
                message=worker.world_cycle.request_batch_start(30,until_empty=True)
                worker.history.append((time.time(),message))
            self.manager.resume_worker(worker)
        self.async_call(run)

    def render_chips(self,row,chips):
        if chips==row['chip_signature']:return
        row['chip_signature']=chips
        for child in row['chips'].winfo_children():child.destroy()
        # 2026-11-12: two tidy rows - battle resources, then holdings/progress.
        first={'energy','red','wings','rta','score'}
        lines=[[c for c in chips if c[0] in first],[c for c in chips if c[0] not in first]]
        for line in [l for l in lines if l]:
            holder=tk.Frame(row['chips'],bg=CARD);holder.pack(anchor='w',pady=(0,4))
            for key,label,value,stale in line:
                self.chip(holder,key,label,value,stale)

    def chip(self,parent,key,label,value,stale):
        if True:
            chip=tk.Frame(parent,bg=CHIP_BG,padx=9,pady=3);chip.pack(side='left',padx=(0,6))
            tk.Label(chip,text=label,bg=CHIP_BG,fg=MUTED,font=('맑은 고딕',9)).pack(side='left')
            tk.Label(chip,text=' '+value,bg=CHIP_BG,fg=MUTED if stale else CHIP_COLORS.get(key,TEXT),
                     font=('맑은 고딕',10,'bold')).pack(side='left')

    def ameria_dialog(self, worker):
        panel=self.open_panel(self.account_name(worker)+' · 아메리아 조회')
        self.label(panel,ameria_balance_text(worker.status()),12).pack(anchor='w',padx=24,pady=22)

    def detail_dialog(self,worker):
        win=self.open_panel(self.account_name(worker)+' · 상세 상태')
        self.label(win,'상세 상태 · 최근 작업',17,bold=True).pack(anchor='w',padx=22,pady=18)
        text=tk.Text(win,width=78,height=21,bg=CARD,fg=TEXT,relief='flat',padx=16,pady=16,font=('맑은 고딕',10),wrap='word');text.pack(padx=22,pady=(0,22))
        s=worker.status()
        lines=[self.account_name(worker),'마지막 동작: '+ACTION_NAMES.get(s['last_action'],s['last_action']),
            '상태 설명: '+REASONS.get(s['reason'],s['reason'] or '정상'),'',*[
            time.strftime('%H:%M:%S',time.localtime(stamp))+'  '+ACTION_NAMES.get(action,action) for stamp,action in list(worker.history)[-15:]]]
        text.insert('end','\n'.join(lines));text.configure(state='disabled')

    def label(self, parent, text, size=10, color=TEXT, bold=False, **options):
        return tk.Label(parent, text=text, bg=parent.cget('bg'), fg=color,
                        font=(FONT, size, 'bold' if bold else 'normal'), anchor='w', **options)

    def button(self, parent, text, command, bg=SURFACE, fg=TEXT):
        b=tk.Button(parent, text=text, command=command, bg=bg, fg=fg, activebackground=self.lighten(bg,0.22),
                    activeforeground=fg, relief='flat', bd=0, padx=13, pady=7, disabledforeground='#5f6f86',
                    cursor='hand2', font=(FONT, 9, 'bold'))
        # 2026-11-30 UI 정리: 마우스를 올리면 살짝 밝아진다(동작 변화 없음).
        b._base=bg
        # 2026-12-03 스크롤 버벅임(설계 12): 밝아짐은 Tcl에서만(스크롤 중 버튼이 커서 밑을 지날 때 파이썬 콜백 없음)
        ui_scroll.hover_button(b,bg,self.lighten(bg,0.12))
        return b

    @staticmethod
    def lighten(color,amount):
        try:
            r,g,b=(int(color[i:i+2],16) for i in (1,3,5))
        except (TypeError,ValueError):return color
        return '#%02x%02x%02x'%tuple(int(c+(255-c)*amount) for c in (r,g,b))

    def paint(self,button,bg,fg):
        """Change a button's resting colors (keeps the hover base in sync)."""
        button._base=bg;button.configure(bg=bg,fg=fg,activebackground=self.lighten(bg,0.22))
        button.tk.call('set','::swBtnBase(%s)'%button,bg);button.tk.call('set','::swBtnHover(%s)'%button,self.lighten(bg,0.12))

    def async_call(self, fn):
        def job():
            try:
                fn()
            except Exception as exc:
                self.errors.append(str(exc))
        threading.Thread(target=job, daemon=True).start()

    def send_report(self):
        self.manager.notifier.last_delivery='현황 보고 요청 · 준비 중…'
        self.delivery.configure(text=self.manager.notifier.last_delivery)
        self.async_call(lambda:self.manager.send_report(manual=True))

    def resume(self, worker):
        if worker.id in self.busy:
            return
        self.busy.add(worker.id)
        def job():
            try:
                self.manager.resume_worker(worker)
            finally:
                self.busy.discard(worker.id)
        self.async_call(job)

    def resume_all(self):
        for row in self.rows:
            self.resume(row['worker'])

    def dungeon_dialog(self, worker):
        from .dungeons import NAMES,label
        import uuid
        win=self.open_panel(self.account_name(worker)+' · 던전 변경')
        self.label(win,'같은 던전은 유지 · 다른 던전은 보상 정리 후 전환',11).pack(padx=15,pady=12)
        self.label(win,'기존 편성 · 강철/심판 12층(심연 Hard) · 레이드 5단계',10).pack(padx=15,pady=5)
        def choose(target):
            self.close_panel()
            def start():
                def done(cid,status,detail):
                    worker.history.append((time.time(),detail))
                    if status!='succeeded':self.errors.append(detail)
                worker.start_remote(uuid.uuid4().hex,'dungeon:'+target,done,channel_repeat=True)
            self.async_call(start)
        for target,name in NAMES.items():
            self.button(win,label(target),lambda key=target:choose(key)).pack(fill='x',padx=15,pady=5)

    def select_activity(self,worker,action):
        if action in {'world_boss','world_boss:stop'}:
            commands=getattr(getattr(self.manager,'skill_server',None),'commands',None)
            if commands:
                number=worker.id.removeprefix('account')
                utterance=f"{number}번 월드보스 "+('중지' if action.endswith(':stop') else '시작')
                self.async_call(lambda:commands.handle('local-dashboard',utterance));return
            if action=='world_boss':
                from .world_boss_controls import start_worker
                self.async_call(lambda:start_worker(worker));return
        self.async_call(lambda:worker.start_remote(uuid.uuid4().hex,action,
            lambda cid,status,detail:worker.history.append((time.time(),detail))))

    def replay_study(self,utterance):
        """2026-11-29: the same owner command as Kakao ('N번/전체 리플레이 수집|중지|현황').
        2026-11-30 user: 버튼 누르면 알림창이 하나 더 뜨는 것 절대 하지 마 — the result goes to the status line only."""
        from .channel_tools import handle
        class _Commands:pass
        commands=_Commands();commands.manager=self.manager
        def run():
            try:
                reply=handle(commands,'local-dashboard',utterance)
                card=reply['template']['outputs'][0]
                body=(card.get('textCard') or card.get('basicCard') or {}).get('description') or str(card)[:400]
                self.arena_batch_message=utterance+'\n'+body
            except Exception as exc:
                self.arena_batch_message=utterance+' · 실패: '+str(exc)
        self.async_call(run)

    def start_all_exploration(self):
        """2026-11-28: all accounts '탐색 8시간' request (one IV purchase per account, crystal_policy grant)."""
        from tkinter import messagebox
        if not messagebox.askyesno('전체 8시간 탐색 시작',
                '모든 계정의 탐색전투(레이드 5단계 8시간)를 시작합니다.\n\n'
                '이미 진행 중이면 남은 시간만 확인합니다.\n번개가 부족한 계정은 크리스탈 150개(번개 500)를 이 요청에 한해 1회만 사용합니다.\n'
                '아레나·월드보스·차원아레나는 끝난 뒤, 월드아레나는 현재 경기 뒤 진행합니다.\n\n시작할까요?',parent=self.root):return
        key='batch:exploration'
        if key in self.busy:return
        self.busy.add(key)
        title='전체 8시간 탐색'
        self.arena_batch_message=title+' · 요청 접수 중…'
        def start():
            try:
                commands=getattr(getattr(self.manager,'skill_server',None),'commands',None)
                if commands:
                    reply=commands.handle('local-dashboard','전체 탐색 8시간 시작')
                    self.arena_batch_message=title+'\n'+reply['template']['outputs'][0]['textCard']['description'].split('\n\n',1)[0]
                    return
                results=[]
                for worker in self.manager.workers:
                    name=self.account_name(worker);request_key=(worker.id,'exploration:start')
                    if request_key in self.local_arena_pending:
                        results.append(name+' · 기존 요청 유지');continue
                    self.local_arena_pending.add(request_key)
                    def done(cid,status,detail,w=worker,rkey=request_key):
                        self.local_arena_pending.discard(rkey)
                        w.history.append((time.time(),detail))
                        if status not in ('succeeded','cancelled'):self.errors.append(detail)
                    try:
                        worker.start_remote(uuid.uuid4().hex,'exploration:start',done)
                        results.append(name+' · 접수')
                    except Exception as exc:
                        self.local_arena_pending.discard(request_key)
                        results.append(name+' · 접수 불가 · '+(str(exc) if isinstance(exc,ValueError) else '요청을 시작하지 못했습니다'))
                self.arena_batch_message=title+'\n'+('\n'.join(results) or '연결된 계정이 없습니다.')
            except Exception as exc:
                self.arena_batch_message=title+' · 요청 실패 · '+str(exc)
            finally:self.busy.discard(key)
        self.async_call(start)

    def start_all_arena(self,action):
        titles={'arena':'일반아레나','dimension_arena':'차원아레나','world_arena':'월드아레나','world_boss':'월드보스'}
        if action not in titles:raise ValueError('지원하지 않는 일괄 전투입니다')
        key='batch:'+action
        if key in self.busy:return
        self.busy.add(key)
        title='전체 '+titles[action]
        self.arena_batch_message=title+' · 요청 접수 중…'
        def start():
            try:
                if action=='world_boss':
                    commands=getattr(getattr(self.manager,'skill_server',None),'commands',None)
                    if commands:
                        reply=commands.handle('local-dashboard','전체 월드보스 시작')
                        self.arena_batch_message=reply['template']['outputs'][0]['textCard']['description']
                    else:
                        from .world_boss_controls import start_all,summary
                        self.arena_batch_message=summary(start_all(self.manager))
                    return
                if action=='world_arena':
                    from .world_arena_controls import start_all,summary
                    self.arena_batch_message=title+'\n'+summary(start_all(self.manager)).replace('\n\n','\n')
                    return
                commands=getattr(getattr(self.manager,'skill_server',None),'commands',None)
                if commands:
                    # Share admission, duplicate prevention and pending-request guards
                    # with Kakao. This only queues work; it sends no chat message.
                    reply=commands.handle('local-dashboard',title+' 시작')
                    description=reply['template']['outputs'][0]['textCard']['description']
                    summary=description.split('\n\n현재 전투와 보상 정리 후',1)[0]
                    self.arena_batch_message=title+'\n'+summary.replace('\n\n','\n')
                else:
                    # The dashboard remains usable when the Kakao server is disabled.
                    results=[]
                    for worker in self.manager.workers:
                        name=self.account_name(worker);request_key=(worker.id,action)
                        arena=getattr(worker,'arena_cycle',None)
                        dimension=getattr(worker,'dimension_arena',None)
                        activity=getattr(worker,'activity',None)
                        active=(bool(getattr(arena,'phase',None) or getattr(arena,'request',None)) if action=='arena'
                                else bool(getattr(dimension,'active',False)))
                        active=active or (getattr(activity,'active',False) and activity.task.get('goal')==action)
                        if request_key in self.local_arena_pending or active:
                            results.append(name+' · 기존 요청 유지');continue
                        self.local_arena_pending.add(request_key)
                        def done(cid,status,detail,w=worker,rkey=request_key):
                            self.local_arena_pending.discard(rkey)
                            w.history.append((time.time(),detail))
                            if status!='succeeded':self.errors.append(self.account_name(w)+' · '+detail)
                        try:
                            worker.start_remote(uuid.uuid4().hex,action,done)
                            results.append(name+' · 접수')
                        except Exception as exc:
                            self.local_arena_pending.discard(request_key)
                            detail=str(exc) if isinstance(exc,ValueError) else '요청을 시작하지 못했습니다'
                            results.append(name+' · 접수 불가 · '+detail)
                    self.arena_batch_message=title+'\n'+('\n'.join(results) or '연결된 계정이 없습니다.')
            except Exception as exc:
                self.arena_batch_message=title+' · 요청 실패 · '+str(exc)
            finally:self.busy.discard(key)
        self.async_call(start)

    def start_all_tower(self,target):
        """Batch 시험의탑 노말/하드/중지 (2026-12-15, design 08). Kakao '전체 시험의탑 …' shares the guards."""
        import uuid
        words={'normal':'노말','hard':'하드','stop':'중지'}
        if target not in words:raise ValueError('지원하지 않는 시험의탑 일괄 요청입니다')
        key='batch:tower:'+target
        if key in self.busy:return
        self.busy.add(key)
        title='전체 시험의탑 '+words[target]
        self.arena_batch_message=title+' · 요청 접수 중…'
        def start():
            try:
                commands=getattr(getattr(self.manager,'skill_server',None),'commands',None)
                if commands:
                    reply=commands.handle('local-dashboard',title+('' if target=='stop' else ' 시작'))
                    description=reply['template']['outputs'][0]['textCard']['description']
                    self.arena_batch_message=title+'\n'+description.split('\n\n접수는 완료가 아닙니다',1)[0].replace('\n\n','\n')
                    return
                results=[]
                from .channel_tools import tower_busy
                for worker in self.manager.workers:
                    name=self.account_name(worker)
                    if target=='stop' and not tower_busy(worker):
                        results.append(name+' · 시험의탑 진행 중 아님 · 그대로 둠');continue
                    def done(cid,status,detail,w=worker):
                        w.history.append((time.time(),detail))
                        if status!='succeeded':self.errors.append(self.account_name(w)+' · '+detail)
                    try:
                        worker.start_remote(uuid.uuid4().hex,'tower:'+target,done)
                        results.append(name+' · 접수')
                    except Exception as exc:
                        results.append(name+' · 접수 불가 · '+(str(exc) if isinstance(exc,ValueError) else '요청을 시작하지 못했습니다'))
                self.arena_batch_message=title+'\n'+('\n'.join(results) or '연결된 계정이 없습니다.')
            except Exception as exc:
                self.arena_batch_message=title+' · 요청 실패 · '+str(exc)
            finally:self.busy.discard(key)
        self.async_call(start)

    def dimension_dialog(self,worker):
        from .dimension import REGIONS
        from .dimension_drops import Catalog
        win=self.open_panel(self.account_name(worker)+' · 차원던전')
        self.label(win,'차원던전 · 5단계 고정 · 지역 선택',13,bold=True).pack(padx=18,pady=12)
        self.label(win,'붉은번개 100 이상(마을 대기 중): 현재 작업 정리 후 인페라스 30회',10,MUTED).pack(padx=18,pady=4)
        selected=tk.StringVar(value='인페라스')
        choice=ttk.Combobox(win,textvariable=selected,values=[v[0] for v in REGIONS.values()],state='readonly',width=28)
        choice.pack(fill='x',padx=18,pady=10)
        details=self.label(win,'',11);details.configure(justify='left',wraplength=510)
        details.pack(fill='x',padx=18,pady=10)
        def refresh():
            if not win.winfo_exists():return
            key=next(k for k,v in REGIONS.items() if v[0]==selected.get())
            details.configure(text=Catalog(worker.cfg['data_dir']).description(key))
            win.after(1500,refresh)
        def launch(key):
            self.close_panel();self.select_activity(worker,'dimension:'+key)
        self.button(win,'선택 지역 · 5단계 30회',lambda:launch(next(k for k,v in REGIONS.items() if v[0]==selected.get()))).pack(fill='x',padx=18,pady=5)
        self.button(win,'전체 지역 순환',lambda:launch('all')).pack(fill='x',padx=18,pady=5)
        advanced=tk.Frame(win,bg=BG)
        def show_advanced():
            if advanced.winfo_ismapped():advanced.pack_forget()
            else:advanced.pack(fill='x',padx=18,pady=8)
        self.button(win,'정보 관리 ▾',show_advanced).pack(anchor='w',padx=18,pady=5)
        self.label(advanced,'저장된 정보를 사용합니다. 게임 정보가 바뀐 경우에만 다시 수집하세요.',9,MUTED).pack(anchor='w')
        self.button(advanced,'게임에서 다시 수집 · 사냥 일시 중단',lambda:launch('scanall')).pack(fill='x',pady=6)
        self.button(win,'차원 모드 중지',lambda:launch('stop')).pack(fill='x',padx=18,pady=(5,15))
        refresh()

    def tower_dialog(self,worker):
        import uuid
        win=self.open_panel(self.account_name(worker)+' · 시험의탑')
        self.label(win,'기존 5마리 · 노말/하드 각각 100층 · 10층 단위 진행',11).pack(padx=15,pady=12)
        def choose(target):
            self.close_panel()
            self.async_call(lambda:worker.start_remote(uuid.uuid4().hex,'tower:'+target,
                lambda cid,status,detail:worker.history.append((time.time(),detail))))
        for target,label in [('both','노말 100층 → 하드 100층'),('normal','노말만'),('hard','하드만'),('stop','시험의탑 관리 중지')]:
            self.button(win,label,lambda key=target:choose(key)).pack(fill='x',padx=15,pady=5)

    def save_settings(self):
        try:
            self.manager.save_report_interval(self.minutes.get())
        except Exception as exc:
            self.display_notice(str(exc))

    def open_image_bridge(self):
        import webbrowser
        webbrowser.open(self.manager.image_bridge.url)

    def preview(self, worker):
        if worker.last_image is None:
            return
        win=self.open_panel(self.account_name(worker)+' · 마지막 확인 화면')
        im=worker.last_image.copy()
        im.thumbnail((max(320,self.main.winfo_width()-32),max(180,self.main.winfo_height()-90)),
                     Image.Resampling.LANCZOS)
        photo = ImageTk.PhotoImage(im)
        label = tk.Label(win, image=photo); label.image = photo; label.pack()

    def render_row(self,row,w,s):
        """계정 카드 한 장 그리기(개요가 보일 때만 — 2026-12-03 설계 12 스크롤 버벅임: 다른 탭을 볼 때 0.75 s마다 카드·썸네일을
        다시 만들던 화면 스레드 일을 뺌, 개요로 돌아오면 바로 그림)"""
        paused = s['paused']
        from .reports import readable_summary
        c=readable_summary(s)
        color={'good':GREEN,'wait':'#ffd17a','error':RED}[c['tone']]
        row['state'].configure(text='●  '+c['badge'],fg=color)
        from .arena_tier import label as tier_label,style as tier_style
        info=s.get('arena_tier') or {};st=tier_style(info)
        # 2026-11-13 user: Arena tier theme; ★1 plain, ★2 bolder, ★3/레전드 solid badge + thick frame.
        if st:
            row['tier'].configure(text='아레나 '+tier_label(info),bg=st['main'] if st['badge_solid'] else st['tint'],
                                  fg='#1a1206' if st['badge_solid'] else st['light'])
            row['card'].configure(highlightbackground=st['main'],highlightthickness=st['border']-1)
        else:
            row['tier'].configure(text='',bg=CARD);row['card'].configure(highlightbackground=LINE,highlightthickness=1)
        row['title'].configure(text=c['title'] if c['title']!=c['headline'] else '')
        row['count'].configure(text=c['headline'])
        row['refresh'].configure(text=c['refresh'])
        if c['refresh']:
            if not row['refresh'].winfo_ismapped():row['refresh'].pack(anchor='w',before=row['chips'],pady=(0,6))
        elif row['refresh'].winfo_ismapped():row['refresh'].pack_forget()
        self.render_chips(row,resource_chips(s))
        row['bar'].set_progress(c['bar'])
        row['info'].configure(text=c['seen'])
        note='  ·  '.join(x for x in (c['detail'],c['next_step']) if x)
        row['reason'].configure(text=note,fg=color if paused else MUTED)
        # An empty note line only adds height; show it when there is a note.
        if note and not row['reason'].winfo_ismapped():row['reason'].pack(anchor='w',pady=(6,0))
        elif not note and row['reason'].winfo_ismapped():row['reason'].pack_forget()
        # 2026-12-03 (설계 12 스크롤 버벅임): 버튼 글자·명령은 바뀔 때만 다시 설정(예전엔 0.75 s마다 command=lambda로
        # Tcl 명령이 새로 등록되고 지워지지 않아 쌓였음). 동작은 같음: 월드아레나 화면 대기 → 총 30판, 일시정지면 재개, 관찰 전용은 비활성.
        wa=s.get('world_arena') or {}
        wa_idle=s.get('state','').startswith('world_arena_') and not wa.get('enabled') and not wa.get('start_requested')
        if w.account.get('observation_only'):want=('관찰 전용','observe','disabled')
        elif wa_idle:want=('월드아레나 총 30판','wa_batch','normal')
        elif paused:want=('관리 재개','resume','normal')
        else:want=('일시정지','pause','normal')
        if row.get('toggle_sig')!=want:
            row['toggle_sig']=want
            cmd={'resume':lambda worker=w:self.resume(worker),'pause':lambda worker=w:self.pause_worker(worker),
                 'wa_batch':lambda worker=w:self.start_world_arena_batch(worker)}.get(want[1])
            row['toggle'].configure(text=want[0],state=want[2],**({'command':cmd} if cmd else {}))
        if w.last_image is not None and row['seen'] != s['last_seen']:
            im = w.last_image.copy(); im.thumbnail(THUMB, Image.Resampling.LANCZOS)
            row['photo'] = ImageTk.PhotoImage(im)
            row['preview'].configure(image=row['photo'], width=THUMB[0], height=THUMB[1])
            row['seen'] = s['last_seen']

    def update(self):
        active = 0;observing=0
        show_cards=self.pages['overview'].winfo_ismapped()
        history = []
        for row in self.rows:
            w = row['worker']; s = w.status()
            paused = s['paused']
            observer=s.get('observation_only') and not (s.get('world_arena') or {}).get('enabled')
            observing+=bool(observer)
            active += not observer and not paused and not s.get('user_wait') and not (s.get('world_arena') or {}).get('start_requested')
            if show_cards:self.render_row(row,w,s)
            history.extend((stamp, self.account_name(w), action) for stamp, action in list(w.history))
        summary=f'{active}개 진행 · '+(f'{observing}개 관찰 · ' if observing else '')+f'{len(self.rows)-active-observing}개 대기'
        self.summary.configure(text=summary, fg=GREEN if active or observing else RED)
        remaining = max(0, int(self.manager.next_report - time.monotonic()))
        self.delivery.configure(text=f"다음 현황 갱신 {remaining//60:02d}:{remaining%60:02d}  ·  {self.manager.notifier.last_delivery}")
        self.morning_status.configure(text=self.manager.daily_startup.summary())
        connector = self.manager.connector
        self.connection.configure(text=(connector.status + (' · 채널 요청 수신 확인' if self.manager.skill_server.last_request else ' · 채널 설정 확인 필요')) if connector else '원격 제어 미설정')
        history = sorted(history)[-20:]
        if history != self.log_signature:
            self.log_signature = history
            self.log.configure(state='normal'); self.log.delete('1.0', 'end')
            self.log.insert('end', '\n'.join(time.strftime('%H:%M:%S', time.localtime(t)) + '  ' + n + '  ' + ACTION_NAMES.get(a, a) for t, n, a in history))
            self.log.see('end'); self.log.configure(state='disabled')
        if self.errors:
            self.display_notice(self.errors.pop(0))
        if self.arena_batch_message:
            self.arena_batch_result.configure(text=self.compact_result(self.arena_batch_message),fg=TEXT)
        for action,button in self.arena_batch_buttons.items():
            button.configure(state='disabled' if 'batch:'+action in self.busy else 'normal')
        self.root.after(750, self.update)

    @staticmethod
    def compact_result(message):
        """2026-11-30 UI 정리: 결과 상자는 '제목' 한 줄 + 계정별 결과 한 줄(| 구분)로 짧게 보여 준다."""
        lines=[x.strip() for x in str(message).split(chr(10)) if x.strip()]
        if len(lines)<=1:return lines[0] if lines else ''
        return lines[0]+chr(10)+'   |   '.join(lines[1:])

    def run(self):
        self.errors = []
        self.manager.start()
        self.update()
        try:
            self.root.mainloop()
        finally:
            self.manager.close()
