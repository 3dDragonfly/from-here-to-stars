"""Verified control of the S10e manual focus ruler through ADB or Phone Link."""
import json,re,subprocess,time
from pathlib import Path
import cv2
import numpy as np
from PIL import Image,ImageOps
from phone_link import W


def focus_word_value(words):
    candidates=[]
    for word in words:
        text=word['text'].upper().replace(',','.').replace('O','0').replace('I','1').replace('L','1').replace(' ','')
        if re.fullmatch(r'0[0-9]|10',text):text=text[0]+'.'+text[1]
        if not re.fullmatch(r'0\.[0-9]|1\.0',text):continue
        x,y=word['x']+word['width']/2,word['y']+word['height']/2
        # Coordinates in a 4x enlarged crop of the manual focus controls.
        if abs(x-488)<70 and abs(y-244)<48:candidates.append((abs(x-488),float(text)))
    if len(candidates)!=1:raise RuntimeError('Fokustallet kunne ikke aflæses entydigt. Ingen værdi gættes.')
    return candidates[0][1]


class FocusControl:
    def __init__(self,phone,folder,cancelled=None):
        self.phone=phone;self.folder=Path(folder).resolve();self.folder.mkdir(parents=True,exist_ok=True)
        self.cancelled=cancelled;self.mapping=None;self.last_value=None

    def check(self,restore=False):
        if not restore and self.cancelled is not None and self.cancelled.is_set():raise InterruptedError('Fokustest stoppet')

    def frame(self):
        image,rect=self.phone.screenshot();control=self.phone.controls(image)
        if not control:return image,rect,None,None
        scale=control['shutter_diameter']/(64 if control['pro'] else 53)
        x,y=control['shutter_xy'];base_y=674 if control['pro'] else 680
        offset=(x-182*scale,y-base_y*scale,scale)
        a=cv2.warpAffine(np.asarray(image),np.array([[1/scale,0,-offset[0]/scale],[0,1/scale,-offset[1]/scale]],np.float32),(364,774))
        return Image.fromarray(a),rect,control,offset

    @staticmethod
    def is_ruler(image):
        a=np.asarray(image)
        yellow=lambda r:(r[:,:,0]>170)&(r[:,:,1]>140)&(r[:,:,2]<130)
        return np.count_nonzero(yellow(a[608:637,76:258]))>12 and np.count_nonzero(yellow(a[535:550,258:275]))>5

    def point(self,x,y,rect,offset):
        ox,oy,scale=offset
        return W.POINT(round(rect.left+ox+x*scale),round(rect.top+oy+y*scale))

    def click(self,x,y,offset,restore=False):
        self.check(restore);p=self.phone;p.focus();_,rect=p.screenshot();point=self.point(x,y,rect,offset)
        if hasattr(p,'tap'):
            p.tap(point.x,point.y);time.sleep(.35);return
        if p.u.GetAncestor(p.u.WindowFromPoint(point),2)!=p.hwnd:raise RuntimeError('Et andet vindue dækker fokusknappen')
        p.u.SetCursorPos(point.x,point.y);p.u.mouse_event(2,0,0,0,0);p.u.mouse_event(4,0,0,0,0);time.sleep(.35)

    def open(self,restore=False):
        self.check(restore);p=self.phone;p.discover();p.focus();deadline=time.monotonic()+15;clicked=False;reopened=False
        while time.monotonic()<deadline:
            self.check(restore);image,rect,control,offset=self.frame()
            if not control and not reopened:
                p.reopen_closed_app();reopened=True
            if control and not control['pro'] and self.is_ruler(image):
                self.mapping=offset;return image
            if control and control['pro'] and not clicked:
                self.click(256,550,offset,restore);clicked=True
            time.sleep(.25)
        raise RuntimeError('Åbn S10e Kamera i Pro. Den manuelle fokuslinje kunne ikke genkendes.')

    def read(self,restore=False):
        image=self.open(restore)
        if hasattr(self.phone,'read_focus_value'):
            value=self.phone.read_focus_value();self.last_value=value
            image.save(self.folder/f'focus-{value:.1f}-verified.png')
            return value
        path=self.folder/'focus-ocr.png'
        ImageOps.invert(image.crop((60,530,285,640)).convert('L')).resize((900,440),Image.Resampling.LANCZOS).save(path)
        result=subprocess.run(['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',str(Path(__file__).with_name('Read-Focus.ps1')),'-ImagePath',str(path)],
            capture_output=True,encoding='utf-8',errors='replace',timeout=12,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if result.returncode:raise RuntimeError('Windows kunne ikke aflæse fokustallet: '+result.stderr.strip()[-250:])
        value=focus_word_value(json.loads(result.stdout)['words'])
        image.save(self.folder/f'focus-{value:.1f}-verified.png');self.last_value=value
        return value

    def drag(self,delta,restore=False):
        self.check(restore);self.open(restore);p=self.phone;_,rect=p.screenshot()
        start=self.point(182,626,rect,self.mapping);end=self.point(182+delta,626,rect,self.mapping)
        if hasattr(p,'swipe'):
            p.swipe(start.x,start.y,end.x,end.y);time.sleep(.45);return
        if any(p.u.GetAncestor(p.u.WindowFromPoint(pt),2)!=p.hwnd for pt in (start,end)):raise RuntimeError('Fokuslinjen er dækket')
        p.u.SetCursorPos(start.x,start.y);p.u.mouse_event(2,0,0,0,0)
        try:
            for t in np.linspace(0,1,25):
                p.u.SetCursorPos(round(start.x+(end.x-start.x)*t),round(start.y+(end.y-start.y)*t));time.sleep(.02)
        finally:p.u.mouse_event(4,0,0,0,0)
        time.sleep(.45)

    def close(self,restore=False):
        self.open(restore);self.click(182,360,self.mapping,restore)
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            if self.phone.ready():return
            time.sleep(.2)
        raise RuntimeError('Kameraet vendte ikke tilbage til Pro efter fokusindstillingen')

    def set(self,value,restore=False):
        self.check(restore)
        if hasattr(self.phone,'read_focus_value'):
            # The Samsung slider reports its actual rounded value. Small steps
            # avoid overshooting and do not require sweeping to an endpoint.
            observed=self.read(restore)
            for _ in range(6):
                if observed==value:
                    self.close(restore);return observed
                movement=max(-110,min(110,(observed-value)*220))
                self.drag(movement,restore)
                observed=self.read(restore)
            raise RuntimeError(f'Telefonen viser fokus {observed:.1f}, forventet {value:.1f}. Ingen optagelse startet.')
        # Reference the physical far end; taps on the ruler do not move it.
        # Rounding on the phone is one decimal, so finer values are not claimed.
        for _ in range(3):self.drag(-140,restore)
        if self.read(restore)!=1.:raise RuntimeError('Fokuslinjens endepunkt kunne ikke bekræftes')
        remaining=(1-value)*330
        while remaining>.1:
            movement=min(remaining,132)
            self.drag(movement+8,restore);remaining-=movement
        observed=self.read(restore)
        for _ in range(2):
            if observed==value:break
            difference=value-observed
            correction=-(1 if difference>0 else -1)*(abs(difference)*330+8)
            self.drag(max(-140,min(140,correction)),restore)
            observed=self.read(restore)
        if observed!=value:raise RuntimeError(f'Telefonen viser fokus {observed:.1f}, forventet {value:.1f}. Ingen optagelse startet.')
        self.close(restore);return observed
