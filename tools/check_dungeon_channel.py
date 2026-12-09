"""Read-only authenticated channel check; no game command is admitted."""
import json
import urllib.request
from pathlib import Path
from swmanager.notify import SERVICE, vault

cfg=json.loads(Path('config.json').read_text(encoding='utf-8'))
remote=cfg['remote_control'];secret=vault().get_password(SERVICE,'remote_skill_secret')
for n in (1,2):
    payload={'bot':{'id':remote['bot_id']},'userRequest':{'user':{'id':remote['allowed_user_ids'][0]},'utterance':f'{n}번 던전 변경'}}
    req=urllib.request.Request(remote['public_url'].rstrip('/')+'/kakao/skill/'+secret,
        json.dumps(payload).encode(),{'Content-Type':'application/json','User-Agent':'KakaoBot'},method='POST')
    with urllib.request.urlopen(req,timeout=15) as response:
        result=json.loads(response.read())
    replies=result['template']['quickReplies']
    assert [r['messageText'] for r in replies[:3]]==[f'{n}번 {key} 변경' for key in ('거던','용던','죽던')]
    print(f'{n}번 외부 HTTPS 카카오 던전 메뉴 정상 · 게임 명령 실행 없음')
    for text in ('홈',f'{n}번 현황',f'{n}번 관리 메뉴',f'{n}번 충전 메뉴','전체 관리 메뉴','결과 메뉴'):
        payload['userRequest']['utterance']=text
        req=urllib.request.Request(remote['public_url'].rstrip('/')+'/kakao/skill/'+secret,
            json.dumps(payload).encode(),{'Content-Type':'application/json','User-Agent':'Kakao'},method='POST')
        with urllib.request.urlopen(req,timeout=15) as response: result=json.loads(response.read())
        replies=result['template']['quickReplies']
        assert len(replies)<=5
        assert '홈' in [r['messageText'] for r in replies] or text=='홈'
    print(f'{n}번 계정 트리 메뉴 왕복 조회 정상 · 실행 명령 없음')
