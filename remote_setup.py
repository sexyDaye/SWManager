"""User-operated setup; credentials are stored only in Windows Credential Manager."""
import json,secrets,tkinter as tk
from tkinter import messagebox
from pathlib import Path
from urllib.parse import urlparse
from swmanager.notify import vault,SERVICE

root=tk.Tk();root.title('카카오톡 원격 제어 연결');root.geometry('760x570')
pairing=None
fields={}
for label,key in [('공개 HTTPS 주소','public_url'),('챗봇 ID','bot_id'),('허용할 본인 봇 사용자 ID','owner')]:
 tk.Label(root,text=label).pack(anchor='w',padx=20,pady=(12,0))
 value=tk.StringVar();tk.Entry(root,textvariable=value,width=90).pack(padx=20);fields[key]=value
status=tk.StringVar(value='채널·챗봇·HTTPS 프록시를 먼저 준비하세요. 임의의 요청자는 구매할 수 없습니다.')
tk.Label(root,textvariable=status,wraplength=700).pack(pady=20)
def parameters():
 url=fields['public_url'].get().strip().rstrip('/');p=urlparse(url)
 if p.scheme!='https' or not p.hostname or p.path not in {'','/'} or p.query or p.fragment:raise ValueError('공개 서버의 HTTPS 기본 주소를 입력해 주세요')
 bot=fields['bot_id'].get().strip()
 if not bot:raise ValueError('봇 ID가 필요합니다')
 keyring=vault();secret=keyring.get_password(SERVICE,'remote_skill_secret')
 if not secret:secret=secrets.token_urlsafe(32);keyring.set_password(SERVICE,'remote_skill_secret',secret)
 return url,bot,secret

def begin_pairing():
 global pairing
 try:
  from swmanager.pairing import PairingServer
  url,bot,secret=parameters()
  if pairing:raise ValueError('이미 연결 대기 중입니다. 연결 창을 닫고 다시 열면 새 연결을 시작할 수 있습니다')
  candidate=PairingServer(secret,bot,8792);candidate.start();pairing=candidate
  root.clipboard_clear();root.clipboard_append(url+'/kakao/skill/'+secret)
  status.set('스킬 URL을 복사했습니다. 챗봇 스킬에 연결한 뒤 본인 휴대폰에서 10분 안에 입력: 연결 '+pairing.code+'\n게임 제어 없이 사용자 ID만 확인합니다.')
  root.after(1000,watch_pairing)
 except Exception as e:messagebox.showerror('연결 준비',str(e) if isinstance(e,ValueError) else '수신 서버 또는 자격 증명 접근 실패. PC에서 실행하고 포트 8792 사용 여부를 확인해 주세요.')

def watch_pairing():
 if pairing and pairing.pending:
  status.set('휴대폰 연결 요청을 받았습니다. 방금 본인 휴대폰에서 보냈다면 아래 본인 연결 확인을 누르세요. 아직 원격 권한은 부여되지 않았습니다.')
 elif pairing:root.after(1000,watch_pairing)

def approve_pairing():
 if not pairing or not pairing.pending:
  messagebox.showerror('본인 연결 확인','휴대폰에서 연결 문구를 먼저 보내주세요.');return
 fields['owner'].set(pairing.pending)
 status.set('본인 사용자 ID를 입력했습니다. 설정 저장을 누른 뒤 관리자 재실행으로 연결을 적용하세요.')

tk.Button(root,text='휴대폰 연결 시작 · 스킬 URL 복사',command=begin_pairing).pack(pady=4)
tk.Button(root,text='방금 내 휴대폰에서 보냈음 · 본인 연결 확인',command=approve_pairing).pack(pady=4)
def save():
 try:
  url,bot,secret=parameters();owner=fields['owner'].get().strip()
  if not bot or not owner:raise ValueError('봇 ID와 본인 사용자 ID가 필요합니다')
  path=Path(__file__).with_name('manager-config.json');cfg=json.loads(path.read_text(encoding='utf-8'))
  cfg['remote_control'].update(enabled=True,port=8792,bot_id=bot,allowed_user_ids=[owner],public_url=url)
  tmp=path.with_suffix('.json.tmp');tmp.write_text(json.dumps(cfg,ensure_ascii=False,indent=2),encoding='utf-8');tmp.replace(path)
  root.clipboard_clear();root.clipboard_append(url+'/kakao/skill/'+secret)
  status.set('저장 완료. 스킬 URL을 클립보드에 복사했습니다. HTTPS 프록시를 localhost:8792에 연결하고 챗봇 관리자센터에 URL을 붙여넣은 뒤 관리자를 재실행하세요. 이 URL은 공개하지 마세요.')
 except Exception as e:messagebox.showerror('연결 확인',str(e) if isinstance(e,ValueError) else '자격 증명 저장에 실패했습니다. PC에서 직접 실행해 주세요.')
tk.Button(root,text='설정 저장 · 스킬 URL 복사',command=save).pack(pady=12)
def close():
 if pairing:pairing.close()
 root.destroy()
root.protocol('WM_DELETE_WINDOW',close)
root.mainloop()
