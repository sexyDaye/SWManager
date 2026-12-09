"""F8 latches a durable stop. No mouse or keyboard events are generated."""
import os,threading,time

class EmergencyKey:
    def __init__(self,root,stop):self.root=root;self.stop=stop;self.closed=threading.Event()
    def __enter__(self):
        def watch():
            held=lambda key:0
            if os.name=='nt':
                import ctypes
                held=ctypes.windll.user32.GetAsyncKeyState
            while not self.closed.wait(.025):
                if (self.root/'data-runtime'/'STOP').exists():self.stop.set();return
                if held(0x77)&0x8000:
                    path=self.root/'data-runtime'/'STOP';path.parent.mkdir(parents=True,exist_ok=True)
                    path.write_text('F8 emergency stop\n',encoding='utf8');self.stop.set();return
        self.thread=threading.Thread(target=watch,daemon=True,name='F8-stop');self.thread.start();return self
    def __exit__(self,*args):self.closed.set();self.thread.join(1)
