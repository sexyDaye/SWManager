"""MuMu instance-bound ADB transport. Never touches the Windows pointer/focus.

Only an explicit configured serial receives device-side touchscreen events.
Uncertain input is never retried; the next action requires a visual ACK.
"""
import io,json,math,os,re,socket,struct,subprocess,threading,time
from concurrent.futures import Future
from pathlib import Path
from PIL import Image

class DeviceError(RuntimeError):pass
class InputUncertain(DeviceError):pass

def expired_before_send(exc):
    """Only the transport's explicit pre-DOWN rejection is safe to re-observe."""
    return type(exc) is DeviceError and str(exc)=='Device frame expired; no input sent'

class MuMuDevice:
    def __init__(self,executable,vm_config,serial,stop,timeout=2.0,run=subprocess.run,*,fast_capture=False):
        self.executable=str(executable);self.vm_config=Path(vm_config);self.serial=serial
        if not re.fullmatch(r'127\.0\.0\.1:[0-9]{1,5}',serial):raise ValueError('Only explicit local MuMu serials are supported')
        self.stop=stop;self.timeout=timeout;self.run=run;self.lock=threading.Lock()
        self.last_size=None;self.last_capture_at=None;self.metrics={'captures':0,'inputs':0,'capture_max_ms':0,'input_max_ms':0}
        self.max_frame_age=.75
        self.completed_input=None
        self._prefetch_lock=threading.Lock()
        self._prefetched=None
        self._input_finished_at=float('-inf')
        self._fast_capture=fast_capture and not any(os.environ.get(name) for name in (
            'ADB_SERVER_SOCKET','ANDROID_ADB_SERVER_ADDRESS','ANDROID_ADB_SERVER_PORT'))
        self._socket_retry_at=0

    def check_binding(self):
        data=json.loads(self.vm_config.read_text(encoding='utf8'))
        port=int(data['vm']['nat']['port_forward']['adb']['host_port'])
        if not 1<=port<=65535 or self.serial!=f'127.0.0.1:{port}':raise DeviceError('MuMu instance/serial binding changed')

    def command(self,args,device=True,timeout=None):
        command=[self.executable]+(['-s',self.serial] if device else [])+list(args)
        result=self.run(command,capture_output=True,timeout=timeout or self.timeout,check=False,
                        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if result.returncode:raise DeviceError('MuMu device command failed; input was not retried')
        return result.stdout

    def connect(self):
        self.check_binding()
        # A cold adb server takes >2s to start. If the short per-command
        # timeout kills the client mid-startup the server never comes up and
        # every reconnect repeats the failure, so start it with a long bound.
        self.command(['start-server'],device=False,timeout=max(self.timeout,15))
        self.command(['connect',self.serial],device=False)
        try:ok=self.command(['get-state']).strip()==b'device'
        except DeviceError:ok=False
        if not ok:
            # 2026-12-10: a stale 'offline' transport survives 'adb connect'; drop only this serial and retry once.
            try:self.command(['disconnect',self.serial],device=False)
            except DeviceError:pass
            self.command(['connect',self.serial],device=False)
            if self.command(['get-state']).strip()!=b'device':raise DeviceError('MuMu unavailable or requires manual ADB authorization')

    @staticmethod
    def decode_raw(data):
        if len(data)<12:raise DeviceError('Truncated MuMu frame')
        width,height,fmt=struct.unpack_from('<III',data)
        if not (320<=width<=8192 and 240<=height<=8192) or fmt not in (1,2):raise DeviceError('Unsupported MuMu raw frame')
        pixels=width*height*4;offset=len(data)-pixels
        if offset not in (12,16):raise DeviceError('Unexpected MuMu frame stride/header')
        return Image.frombytes('RGBA',(width,height),data[offset:]).convert('RGB')

    def _capture_raw_socket(self):
        # The local ADB server handles the same exec-out service as the CLI.
        # Only screen reads take this route. Bind the configured serial before
        # opening the service, and fall back if this local server rejects it.
        with socket.create_connection(('127.0.0.1',5037),timeout=self.timeout) as conn:
            with conn.makefile('rwb') as stream:
                for command in ('host:transport:'+self.serial,'exec:screencap'):
                    message=command.encode('ascii')
                    stream.write(f'{len(message):04x}'.encode('ascii')+message)
                    stream.flush()
                    if stream.read(4)!=b'OKAY':raise DeviceError('Local ADB capture service unavailable')
                return stream.read(36*1024**2+1)

    def _read_frame(self):
        if self.stop.is_set():raise DeviceError('Stopped')
        self.check_binding();started=time.monotonic()
        if self._fast_capture and started>=self._socket_retry_at:
            try:
                image=self.decode_raw(self._capture_raw_socket())
                if image.width<image.height:raise DeviceError('RTA requires a visible landscape device frame')
                return image,started,time.monotonic()
            except (DeviceError,OSError):
                self._socket_retry_at=time.monotonic()+60
                started=time.monotonic()
        data=self.command(['exec-out','screencap'])
        try:image=self.decode_raw(data)
        except DeviceError:
            # Read-only fallback, never an input retry or a serial fallback.
            started=time.monotonic()
            data=self.command(['exec-out','screencap','-p']);image=Image.open(io.BytesIO(data)).convert('RGB');image.load()
        if image.width<image.height:raise DeviceError('RTA requires a visible landscape device frame')
        return image,started,time.monotonic()

    def prime_capture(self):
        """Read the next frame while the account worker evaluates this one."""
        with self._prefetch_lock:
            if self._prefetched is not None or self.stop.is_set():
                return
            pending=Future()
            self._prefetched=pending
            def read():
                if not pending.set_running_or_notify_cancel():
                    return
                try:
                    frame=self._read_frame()
                    hook=getattr(self,'frame_hook',None)
                    if hook is not None:
                        # 2026-11-11 speed: shared per-frame work (1000x562
                        # resize) runs here, in parallel with the worker.
                        try:hook(frame[0])
                        except Exception:pass
                    pending.set_result(frame)
                except Exception as exc:pending.set_exception(exc)
            threading.Thread(target=read,name='MuMu frame '+self.serial,daemon=True).start()

    read_ema=.5   # seconds per real frame read (starts at the ADB cost; learns the renderer's)

    def _note_read(self,frame):
        try:took=max(0.0,float(frame[2])-float(frame[1]))
        except (TypeError,ValueError,IndexError):return
        self.read_ema=took if self.metrics.get('reads_timed') is None else .8*self.read_ema+.2*took
        self.metrics['reads_timed']=self.metrics.get('reads_timed',0)+1
        self.metrics['read_ema_ms']=round(self.read_ema*1000,1)

    def invalidate_prefetch(self):
        # Every touch outcome, including uncertainty, retires frames begun
        # before that touch. Keep any one in-flight read bounded per account.
        self._input_finished_at=time.monotonic()

    def capture(self):
        if self.stop.is_set():raise DeviceError('Stopped')
        with self._prefetch_lock:
            pending=self._prefetched
        frame=None
        if pending is not None:
            try:
                candidate=pending.result(timeout=.55)
                self._note_read(candidate)
                previous=self.last_capture_at if self.last_capture_at is not None else float('-inf')
                age=time.monotonic()-candidate[1]
                # 2026-11-26 stale_frame (design 03): the loop primes right after each capture and uses
                # that frame one loop (~0.5 s) later. With the renderer a fresh read costs tens of ms,
                # so a prefetched frame older than one read + 0.10 s is replaced by a fresh read.
                # On ADB (~0.5 s per read) the old 0.5 s bound still decides.
                if (candidate[1]>max(previous,self._input_finished_at)
                        and age<=min(.50,self.max_frame_age*.75)):
                    if age<=self.read_ema+.10:frame=candidate
                    else:self.metrics['stale_prefetch_dropped']=self.metrics.get('stale_prefetch_dropped',0)+1
            except (DeviceError,subprocess.TimeoutExpired,TimeoutError,OSError):
                pass
            finally:
                with self._prefetch_lock:
                    if self._prefetched is pending and pending.done():
                        self._prefetched=None
        if self.stop.is_set():raise DeviceError('Stopped')
        prefetched=frame is not None
        if frame is None:
            frame=self._read_frame();self._note_read(frame)
        image,started,finished=frame
        self.last_size=image.size;self.last_capture_at=started
        self.metrics['captures']+=1
        self.metrics['capture_max_ms']=max(self.metrics['capture_max_ms'],(finished-started)*1000)
        if prefetched:
            self.metrics['prefetched_captures']=self.metrics.get('prefetched_captures',0)+1
        return image

    def tap(self,point):
        if self.stop.is_set():raise DeviceError('Stopped')
        self.check_binding()
        if (self.last_size is None or len(point)!=2 or
                any(isinstance(v,bool) or not isinstance(v,(float,int)) or not math.isfinite(v) for v in point)):
            raise DeviceError('No verified device-frame input target')
        if self.last_capture_at is None or not 0<=time.monotonic()-self.last_capture_at<=self.max_frame_age:
            raise DeviceError('Device frame expired; no input sent')
        x,y=map(round,point)
        if not 0<=x<self.last_size[0] or not 0<=y<self.last_size[1]:raise DeviceError('Device target out of bounds')
        with self.lock:
            if self.stop.is_set():raise DeviceError('Stopped')
            if not 0<=time.monotonic()-self.last_capture_at<=self.max_frame_age:raise DeviceError('Device frame expired; no input sent')
            started=time.monotonic()
            try:self.command(['shell','input','touchscreen','tap',str(x),str(y)],timeout=self.timeout)
            except (subprocess.TimeoutExpired,DeviceError,OSError) as exc:
                # A DOWN may have reached Android. Never resend blindly.
                raise InputUncertain('MuMu input outcome uncertain; wait for explicit reconciliation') from exc
            finally:
                self.invalidate_prefetch()
            self.metrics['inputs']+=1
            self.metrics['input_max_ms']=max(self.metrics['input_max_ms'],(time.monotonic()-started)*1000)
        return True
