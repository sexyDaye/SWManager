"""Channel Event API transport. Requires explicit paid-service enablement."""
import json
import re
import urllib.request
from .notify import vault, SERVICE

class ChannelEvents:
    def __init__(self, config, remote):
        self.config, self.remote = config, remote

    def send(self, eid, text):
        if self.config.get('enabled') is not True or self.config.get('billing_approved') is not True:
            raise ValueError('채널 Event API 유료 발송 미승인')
        bot=self.remote.get('bot_id','')
        users=self.remote.get('allowed_user_ids',[])
        event=self.config.get('event_name')
        if not re.fullmatch(r'[a-zA-Z0-9_-]+',bot) or not users or not event:
            raise ValueError('채널 Event API 봇·수신자·이벤트 설정 필요')
        key=vault().get_password(SERVICE,'channel_event_rest_api_key')
        if not key:raise ValueError('채널 Event API REST 키 등록 필요')
        headers={'Authorization':'KakaoAK '+key,'Content-Type':'application/json'}
        body={'event':{'name':event},'user':[{'type':'botUserKey','id':u} for u in sorted(set(users))], 'params':{'notification_id':eid}}
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self,*args):return None
        opener=urllib.request.build_opener(NoRedirect())
        def request(url,data=None):
            req=urllib.request.Request(url, None if data is None else json.dumps(data).encode(), headers,method='GET' if data is None else 'POST')
            with opener.open(req,timeout=10) as response:return json.loads(response.read(65536))
        result=request('https://bot-api.kakao.com/v2/bots/'+bot+'/talk',body)
        task=result.get('taskId','')
        if result.get('status')!='SUCCESS' or not re.fullmatch(r'[a-zA-Z0-9_-]+',task):
            raise ValueError('채널 Event API 요청 실패')
        # POST acceptance is not delivery. Never repeat a paid POST on ambiguity.
        result=request('https://bot-api.kakao.com/v1/tasks/'+task)
        if result.get('successCount')!=len(set(users)) or result.get('status')!='ALL SUCCESS':
            raise ValueError('채널 Event API 발송 결과 확인 필요')
