"""Loopback-only bridge to the documented Kakao JavaScript image uploader.

OAuth credentials never enter the browser. A random path protects report images.
"""
import json, secrets, threading, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

class ImageBridge:
    def __init__(self, key, port=8790):
        self.key,self.port=key,port
        self.secret=secrets.token_urlsafe(32)
        self.lock=threading.RLock();self.jobs={};self.server=None

    @property
    def url(self):return f'http://127.0.0.1:{self.port}/{self.secret}/'

    def start(self, open_browser=True):
        bridge=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def reply(self,data,mime='application/json',status=200):
                if not isinstance(data,bytes):data=json.dumps(data).encode()
                self.send_response(status);self.send_header('Content-Type',mime)
                self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
                self.end_headers();self.wfile.write(data)
            def route(self):
                prefix='/'+bridge.secret+'/'
                if self.headers.get('Host')!=f'127.0.0.1:{bridge.port}' or not self.path.startswith(prefix):return None
                return self.path[len(prefix):]
            def do_GET(self):
                route=self.route()
                if route is None:return self.reply({},status=403)
                if not route:
                    html=Path(__file__).with_name('image_bridge.html').read_text(encoding='utf-8').replace('__JS_KEY__',bridge.key)
                    return self.reply(html.encode(),'text/html;charset=utf-8')
                with bridge.lock:
                    if route=='jobs':return self.reply([{'id':k} for k,v in bridge.jobs.items() if not v['event'].is_set()])
                    if route.startswith('image/'):
                        job=bridge.jobs.get(route[6:])
                        if job:return self.reply(job['bytes'],'image/png')
                self.reply({},status=404)
            def do_POST(self):
                route=self.route()
                if route is None or self.headers.get('Origin')!=f'http://127.0.0.1:{bridge.port}':return self.reply({},status=403)
                try:
                    size=int(self.headers.get('Content-Length','0'))
                    if not 0<size<=4096:raise ValueError()
                    data=json.loads(self.rfile.read(size))
                    with bridge.lock:
                        job=bridge.jobs.get(route.removeprefix('result/'))
                        if not route.startswith('result/') or not job:raise ValueError()
                        url=data.get('url','');p=urlparse(url)
                        if url and (p.scheme!='https' or not (p.hostname or '').endswith('.kakao.com')):raise ValueError()
                        job['url']=url;job['event'].set()
                    self.reply({'ok':True})
                except (ValueError,TypeError):self.reply({},status=400)
        self.server=ThreadingHTTPServer(('127.0.0.1',self.port),Handler)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        if open_browser:webbrowser.open(self.url)

    def upload(self,path,timeout=45):
        key=secrets.token_hex(16);job={'bytes':Path(path).read_bytes(),'event':threading.Event(),'url':''}
        if len(job['bytes'])>5*1024*1024:raise ValueError('보고 이미지가 5MB를 초과합니다')
        with self.lock:self.jobs[key]=job
        try:
            if not job['event'].wait(timeout) or not job['url']:raise ValueError('이미지 업로드 창 연결을 확인해 주세요')
            return job['url']
        finally:
            with self.lock:self.jobs.pop(key,None)
    def close(self):
        if self.server:self.server.shutdown();self.server.server_close()
