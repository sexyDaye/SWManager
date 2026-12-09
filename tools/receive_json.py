"""One-shot localhost receiver for saving public stats captured in the browser.

GET /  serves a tiny page that accepts window.postMessage(jsonText) from the
opener (lucksack.gg pages block direct fetches to localhost) and POSTs it here.
The first valid POSTed JSON body is written to OUT, then the server exits.
Usage: python -X utf8 tools/receive_json.py OUT.json [port]
"""
import http.server
import json
import sys

OUT = sys.argv[1]
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8765
PAGE = b"""<!doctype html><meta charset=utf-8><title>receiver</title><body>waiting
<script>
window.addEventListener('message', async e => {
  if (e.origin !== 'https://lucksack.gg') return;
  const r = await fetch('/', {method: 'POST', body: e.data});
  document.body.textContent = 'saved ' + r.status + ' ' + e.data.length;
  e.source.postMessage('saved:' + r.status, e.origin);
});
(window.opener || window.parent).postMessage('ready', 'https://lucksack.gg');
</script>"""


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.end_headers()
        self.wfile.write(PAGE)

    def do_POST(self):
        body = self.rfile.read(int(self.headers['Content-Length']))
        json.loads(body)
        with open(OUT, 'wb') as f:
            f.write(body)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'ok')
        print('saved', OUT, len(body), flush=True)
        raise SystemExit


http.server.HTTPServer(('127.0.0.1', PORT), Handler).serve_forever()
