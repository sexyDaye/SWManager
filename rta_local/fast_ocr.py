"""Persistent Windows OCR (design 29 B, 2026-11-26).

daily_missions.ocr_lines started a new PowerShell per image (~1 s each, three per skill banner), so banner reads
lagged seconds behind. One PowerShell stays up and reads image paths from stdin, one JSON line per image.
Thread-safe (one lock); on any failure the process is restarted once and the old per-call path is used.
"""
import json
import logging
import subprocess
import tempfile
import threading
import time
from pathlib import Path

LOG = logging.getLogger('swmanager')

SERVER = r'''
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime]
$method=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {$_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'} | Select-Object -First 1
function Await-Result($Operation,$ResultType) { $method.MakeGenericMethod($ResultType).Invoke($null,@($Operation)).GetAwaiter().GetResult() }
$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage((New-Object Windows.Globalization.Language('ko')))
[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding
[Console]::InputEncoding=New-Object System.Text.UTF8Encoding
while ($true) {
  $path=[Console]::In.ReadLine()
  if ($null -eq $path -or $path -eq 'EXIT') { break }
  try {
    $file=Await-Result ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
    $stream=Await-Result ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    try {
      $decoder=Await-Result ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
      $bitmap=Await-Result ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
      $result=Await-Result ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
      $lines=@($result.Lines | ForEach-Object { @{text=$_.Text} })
      [Console]::Out.WriteLine((ConvertTo-Json -InputObject $lines -Depth 4 -Compress))
    } finally { $stream.Dispose() }
  } catch { [Console]::Out.WriteLine('[]') }
  [Console]::Out.Flush()
}
'''


class OcrServer:
    def __init__(self):
        self.lock = threading.Lock()
        self.proc = None
        self.dir = Path(tempfile.mkdtemp(prefix='fast-ocr-'))
        self.n = 0
        self.metrics = {'calls': 0, 'ms_total': 0.0, 'restarts': 0, 'fallbacks': 0}

    def _start(self):
        script = self.dir / 'ocr_server.ps1'
        script.write_text(SERVER, encoding='utf-8-sig')
        # -File keeps stdin free for the path-per-line loop (-Command - would also read it as script text)
        self.proc = subprocess.Popen(
            ['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', str(script)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.metrics['restarts'] += 1

    def lines(self, image, timeout=4.0):
        """OCR lines [{'text': ...}] of a PIL image."""
        started = time.perf_counter()
        with self.lock:
            try:
                if self.proc is None or self.proc.poll() is not None:
                    self._start()
                self.n += 1
                path = self.dir / ('o%d.png' % (self.n % 8))
                image.save(path)
                self.proc.stdin.write((str(path) + '\n').encode('utf-8'))
                self.proc.stdin.flush()
                out = self._readline(timeout)
                if out is None:
                    raise TimeoutError('ocr server timeout')
                result = json.loads(out.decode('utf-8-sig').strip() or '[]')
                if isinstance(result, dict):
                    result = [result]
            except Exception:
                LOG.exception('fast OCR failed; per-call OCR used')
                self._kill()
                self.metrics['fallbacks'] += 1
                from swmanager.daily_missions import ocr_lines
                result = ocr_lines(image)
        self.metrics['calls'] += 1
        self.metrics['ms_total'] += (time.perf_counter() - started) * 1000
        return result

    def _readline(self, timeout):
        box = {}

        def read():
            try:
                box['line'] = self.proc.stdout.readline()
            except Exception:
                box['line'] = None
        t = threading.Thread(target=read, daemon=True)
        t.start()
        t.join(timeout)
        return box.get('line') if not t.is_alive() else None

    def _kill(self):
        try:
            if self.proc is not None:
                self.proc.kill()
        except Exception:
            pass
        self.proc = None


_server = None
_server_lock = threading.Lock()


def ocr_lines(image):
    global _server
    with _server_lock:
        if _server is None:
            _server = OcrServer()
    return _server.lines(image)


def metrics():
    return dict(_server.metrics) if _server else {}
