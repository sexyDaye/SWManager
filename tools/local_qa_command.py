"""Invoke this installation's authenticated local command endpoint; redact URLs."""
import json,sys
from pathlib import Path
from urllib.request import Request,urlopen
from swmanager.notify import vault,SERVICE

def main():
    cfg=json.loads(Path('config.json').read_text(encoding='utf-8'))['remote_control']
    secret=vault().get_password(SERVICE,'remote_skill_secret')
    body={'bot':{'id':cfg['bot_id']},'userRequest':{'user':{'id':cfg['allowed_user_ids'][0]},'utterance':sys.argv[1]}}
    request=Request('http://127.0.0.1:'+str(cfg.get('port',8791))+'/kakao/skill/'+secret,
                    json.dumps(body).encode(),{'Content-Type':'application/json'})
    result=json.load(urlopen(request,timeout=15))
    for output in result.get('template',{}).get('outputs',[]):
        for item in output.values():
            for key in ('text','title','description'):
                if key in item:print(item[key])
if __name__=='__main__':main()
