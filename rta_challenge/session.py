"""Durable challenge-only match accounting, independent of ranked wings."""
import json, os, time, uuid
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

def day():
    return datetime.now(ZoneInfo('Asia/Seoul')).date().isoformat()

def replace_with_retry(temp,path,attempts=40,delay=.05):
    """Windows refuses os.replace (WinError 5) while another reader (dashboard,
    Kakao summary, antivirus) briefly holds the target open. Retry for ~2s
    instead of stopping the whole challenge on a transient share violation."""
    for n in range(attempts):
        try:
            os.replace(temp,path);return
        except PermissionError:
            if n==attempts-1:raise
            time.sleep(delay)

def read_json_with_retry(path,attempts=10,delay=.05):
    for n in range(attempts):
        try:return json.loads(Path(path).read_text(encoding='utf8'))
        except PermissionError:
            if n==attempts-1:raise
            time.sleep(delay)

class Session:
    def __init__(self,path,account,limit=30,mode='challenge'):
        # 2026-11-20: 'swc' (SWC Special Battle) keeps its own file and records.
        if (account not in ('account1','account2','account3') or mode not in ('challenge','swc')
                or (limit is not None and (type(limit) is not int or not 1<=limit<=30))):
            raise ValueError('invalid_challenge_request')
        self.path=Path(path)
        self.data=read_json_with_retry(self.path) if self.path.exists() else {
            'schema':1,'mode':mode,'account':account,'request_id':uuid.uuid4().hex,
            'limit':limit,'matches':[],'current':None,'pending':None,'attempt_days':{},'phase':'ready'}
        if self.data['account']!=account or self.data.get('mode')!=mode:
            raise ValueError('challenge_account_mismatch')
        if self.data['limit']!=limit:raise ValueError('challenge_limit_changed')
    def save(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        temp=self.path.with_suffix('.tmp')
        with temp.open('w',encoding='utf8') as f:
            json.dump(self.data,f,ensure_ascii=False,indent=2);f.flush();os.fsync(f.fileno())
        replace_with_retry(temp,self.path)
    @property
    def complete(self):return self.data['limit'] is not None and len(self.data['matches'])>=self.data['limit']
    def reserve(self,*,adopt=False,lives=None):
        if self.complete or self.data['current']:raise ValueError('challenge_queue_blocked')
        if lives is not None and (type(lives) is not int or not 1<=lives<=3):raise ValueError('challenge_lives_exhausted_or_unknown')
        mid=uuid.uuid4().hex
        self.data.update(current={'id':mid,'day':day(),'adopted':adopt,'before_lives':lives,'reserved_at':time.time()},phase='in_match')
        self.save();return mid
    def settle(self,result,source='verified_result'):
        if result not in ('victory','defeat','draw'):raise ValueError('challenge_result_unknown')
        current=self.data['current']
        if not current:raise ValueError('challenge_no_match')
        existing=next((m for m in self.data['matches'] if m['id']==current['id']),None)
        if existing:
            if existing['result']!=result:raise ValueError('challenge_result_conflict')
            return False
        self.data['matches'].append({**current,'result':result,'source':source,'ended':datetime.now(ZoneInfo('Asia/Seoul')).isoformat()})
        self.data['phase']='result';self.save();return True
    def lobby(self):
        if self.data['current']:
            if not any(m['id']==self.data['current']['id'] for m in self.data['matches']):
                raise ValueError('challenge_result_missing')
            self.data['current']=None
        self.data.pop('closing_unowned_run_end',None)
        self.data.update(pending=None,phase='complete' if self.complete else 'ready');self.save()
    def note_attempt(self,observed_remaining):
        if type(observed_remaining) is not int or not 1<=observed_remaining<=10:
            raise ValueError('challenge_attempts_unverified')
        used=self.data['attempt_days'].get(day(),0)
        if used>=10:raise ValueError('challenge_daily_attempts_exhausted')
        self.data['attempt_days'][day()]=used+1;self.save()
    def reconcile_lives(self,lives,zero_streak=False):
        current=self.data['current']
        if not current:return False
        if any(m['id']==current['id'] for m in self.data['matches']):return False
        before=current.get('before_lives')
        if current.get('day')!=day():return False
        if type(before) is int and 1<=before<=3 and (lives==before-1 or (before==1 and lives==3 and zero_streak is True)):
            return self.settle('defeat','verified_life_reset' if lives==3 else 'verified_life_decrement')
        if lives==0 and current.get('entered'):
            # 2026-11-19: 0 hearts in the lobby can only follow a lost last life
            # (an unentered queue reservation is never counted).
            return self.settle('defeat','verified_lives_zero')
        return False
