"""Windows Phone Link adapter: discover windows, recognize controls, click once."""
import ctypes
from ctypes import wintypes as W
from pathlib import Path
import subprocess
import time

import cv2
import numpy as np
from PIL import ImageGrab


class PhoneLink:
    def __init__(self):
        if not hasattr(ctypes, 'WinDLL'):
            raise RuntimeError('Telefonlink-styring kræver Windows')
        self.u = ctypes.WinDLL('user32', use_last_error=True)
        self.k = ctypes.WinDLL('kernel32', use_last_error=True)
        self.u.SetProcessDPIAware()
        self.u.GetForegroundWindow.restype = W.HWND
        self.u.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
        self.u.GetWindowThreadProcessId.restype = W.DWORD
        self.u.IsWindow.argtypes = [W.HWND]
        self.u.IsWindowVisible.argtypes = [W.HWND]
        self.u.GetWindowRect.argtypes = [W.HWND, ctypes.POINTER(W.RECT)]
        self.u.GetWindowTextW.argtypes = [W.HWND, W.LPWSTR, ctypes.c_int]
        self.u.SetForegroundWindow.argtypes = [W.HWND]
        self.u.BringWindowToTop.argtypes = [W.HWND]
        self.u.SetFocus.argtypes = [W.HWND]
        self.u.SetFocus.restype = W.HWND
        self.u.GetAncestor.argtypes = [W.HWND, W.UINT]
        self.u.GetAncestor.restype = W.HWND
        self.u.WindowFromPoint.argtypes = [W.POINT]
        self.u.WindowFromPoint.restype = W.HWND
        self.k.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
        self.k.OpenProcess.restype = W.HANDLE
        self.k.QueryFullProcessImageNameW.argtypes = [W.HANDLE, W.DWORD, W.LPWSTR, ctypes.POINTER(W.DWORD)]
        self.k.CloseHandle.argtypes = [W.HANDLE]
        self.hwnd = None
        self.template = cv2.imread(str(Path(__file__).parent/'assets'/'pro-mode.png'), cv2.IMREAD_GRAYSCALE)
        if self.template is None:
            raise RuntimeError('Pro-genkendelsesskabelonen mangler')

    def discover(self):
        found = []
        callback_type = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
        def visit(hwnd, unused):
            if not self.u.IsWindowVisible(hwnd):
                return True
            text = ctypes.create_unicode_buffer(512)
            self.u.GetWindowTextW(hwnd, text, len(text))
            if text.value.casefold() not in ('camera', 'kamera'):
                return True
            pid = W.DWORD()
            self.u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            handle = self.k.OpenProcess(0x1000, False, pid.value)
            if handle:
                try:
                    name = ctypes.create_unicode_buffer(2048)
                    length = W.DWORD(len(name))
                    if self.k.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(length)):
                        if Path(name.value).name.casefold() == 'yourphoneappproxyhost.exe':
                            found.append(hwnd)
                finally:
                    self.k.CloseHandle(handle)
            return True
        callback = callback_type(visit)
        self.u.EnumWindows(callback, 0)
        if len(found) != 1:
            raise RuntimeError('Åbn ét Kamera-vindue i Telefonlink på S10e (Apps → Kamera).')
        self.hwnd = found[0]
        return self.hwnd

    def focus(self):
        if not self.hwnd or not self.u.IsWindow(self.hwnd):
            self.discover()
        foreground = self.u.GetForegroundWindow()
        other = self.u.GetWindowThreadProcessId(foreground, None)
        own = self.k.GetCurrentThreadId()
        attached = False
        try:
            if other and other != own:
                attached = bool(self.u.AttachThreadInput(own, other, True))
            self.u.BringWindowToTop(self.hwnd)
            self.u.SetForegroundWindow(self.hwnd)
        finally:
            if attached:
                self.u.AttachThreadInput(own, other, False)
        time.sleep(.15)
        if self.u.GetForegroundWindow() != self.hwnd:
            raise RuntimeError('Kameraet kunne ikke bringes frem. Klik på Telefonlinks Kamera-vindue.')

    def screenshot(self):
        rect = W.RECT()
        if not self.hwnd or not self.u.GetWindowRect(self.hwnd, ctypes.byref(rect)):
            raise RuntimeError('Kameravinduet er lukket')
        if rect.left < -10000 or rect.right-rect.left < 200:
            raise RuntimeError('Gendan det minimerede Kamera-vindue')
        return ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom)), rect

    def controls(self, image):
        gray = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2GRAY)
        h, w = gray.shape
        white = np.uint8(gray > 230) * 255
        contours, _ = cv2.findContours(white, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        candidates = []
        for contour in contours:
            x, y, cw, ch = cv2.boundingRect(contour)
            area = cv2.contourArea(contour)
            if not .003 < area/(w*h) < .04 or not .8 < cw/ch < 1.25:
                continue
            if area/(cw*ch) < .65 or cv2.arcLength(contour, True) <= 0:
                continue
            if 4*np.pi*area/cv2.arcLength(contour, True)**2 < .75:
                continue
            cx, cy = x+cw/2, y+ch/2
            if not (cy > .65*h or cx > .7*w):
                continue
            candidates.append((area, cx, cy, cw))
        if not candidates:
            return None
        _, x, y, diameter = max(candidates)
        # Search at multiple scales, tied to the observed shutter diameter.
        best = -1.
        selected = False
        search = gray[int(.45*h):int(.91*h)]
        for scale in np.linspace(diameter/64*.75, diameter/64*1.25, 7):
            template = cv2.resize(self.template, None, fx=float(scale), fy=float(scale))
            if template.shape[0] >= search.shape[0] or template.shape[1] >= search.shape[1]:
                continue
            _, score, _, location = cv2.minMaxLoc(cv2.matchTemplate(search, template, cv2.TM_CCOEFF_NORMED))
            tx, ty = location
            patch = search[ty:ty+template.shape[0],tx:tx+template.shape[1]]
            ink = template > 180
            brightness = float(patch[ink].mean()) if ink.any() else 0
            centred = abs(tx+template.shape[1]/2-x) < diameter*.45
            if centred and brightness > 205 and score > best:
                best, selected = score, True
        return {'shutter_xy':[round(x),round(y)],'shutter_diameter':round(diameter), 'pro_score':round(best,3), 'pro':selected and best >= .82}

    def ready(self, bring_forward=False):
        if bring_forward:
            self.focus()
        image, rect = self.screenshot()
        controls = self.controls(image)
        if controls and controls['pro']:
            x,y=controls['shutter_xy']
            point=W.POINT(rect.left+x,rect.top+y)
            # Reading an unobscured camera does not require stealing focus from
            # the Stop button. A real trigger still verifies foreground below.
            if self.u.GetAncestor(self.u.WindowFromPoint(point),2)==self.hwnd:
                return controls
        return None

    def preflight(self):
        self.discover()
        self.focus()
        controls = self.ready()
        if not controls and self.reopen_closed_app():
            deadline = time.monotonic()+15
            while time.monotonic() < deadline:
                time.sleep(.4)
                controls = self.ready()
                if controls:
                    break
        if not controls:
            raise RuntimeError('Pro og udløser kunne ikke genkendes. Åbn Pro i Kamera og gør vinduet synligt.')
        return {'camera':'S10e via Telefonlink', 'window_handle':int(self.hwnd), 'controls':controls}

    def reopen_closed_app(self):
        # Phone Link exposes its own "app was closed" panel to UI Automation.
        # Invoke that specific Open button, never an Android shutter.
        script = r'''
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$root=[System.Windows.Automation.AutomationElement]::FromHandle([intptr]HANDLE)
$elements=$root.FindAll([System.Windows.Automation.TreeScope]::Descendants,[System.Windows.Automation.Condition]::TrueCondition)
$closed=$false
foreach($element in $elements){if($element.Current.Name -match 'Camera.*(lukket|closed)|appen Camera var lukket'){$closed=$true}}
if($closed){foreach($element in $elements){if($element.Current.Name -in 'Åbn','Open' -and $element.Current.ControlType -eq [System.Windows.Automation.ControlType]::Button){
 $pattern=$element.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
 $pattern.Invoke();Write-Output 'REOPENED';exit 0
}}}
Write-Output 'NO_ACTION'
'''.replace('HANDLE',str(int(self.hwnd)))
        result = subprocess.run(['powershell.exe','-NoProfile','-Command',script],
            capture_output=True,encoding='utf-8',errors='replace',timeout=8,
            creationflags=subprocess.CREATE_NO_WINDOW)
        return 'REOPENED' in result.stdout

    def trigger(self):
        controls = self.ready(bring_forward=True)
        if not controls:
            raise RuntimeError('Kameraet er optaget, dækket eller ikke i Pro. Ingen udløser sendt.')
        _, rect = self.screenshot()
        x, y = controls['shutter_xy']
        point = W.POINT(rect.left+x, rect.top+y)
        root = self.u.GetAncestor(self.u.WindowFromPoint(point), 2)
        if root != self.hwnd or self.u.GetForegroundWindow() != self.hwnd:
            raise RuntimeError('Et andet vindue dækker udløseren. Ingen udløser sendt.')
        self.u.SetCursorPos(point.x, point.y)
        self.u.mouse_event(0x0002, 0, 0, 0, 0)
        self.u.mouse_event(0x0004, 0, 0, 0, 0)

    def wait_complete(self, exposure, cancelled):
        start = time.monotonic()
        busy_seen = False
        ready_samples = 0
        while time.monotonic()-start < max(30, exposure*2+20):
            # A capture in progress is allowed to finish even after Stop.
            current = self.ready()
            busy_seen |= current is None
            if busy_seen and current and time.monotonic()-start >= exposure*.7:
                ready_samples += 1
                if ready_samples >= 2:
                    return
            else:
                ready_samples = 0
            if not busy_seen and time.monotonic()-start > 5:
                raise RuntimeError('Eksponeringen blev ikke bekræftet. Udløseren gentages ikke.')
            time.sleep(.25)
        raise RuntimeError('Kameraet blev ikke klar igen. Kontrollér Telefonlink; udløseren gentages ikke.')


def repair_file_provider():
    script = r'''
$ErrorActionPreference='Stop'
$package=Get-AppxPackage -Name MicrosoftWindows.CrossDevice
if(-not $package){throw 'Windows CrossDevice er ikke installeret'}
$exe=Join-Path $package.InstallLocation 'CrossDeviceService.exe'
Get-Process CrossDeviceService -ErrorAction SilentlyContinue | Where-Object {$_.Path -eq $exe} | Stop-Process
Start-Process -FilePath $exe -ArgumentList '-RegisterProcessAsComServer' -WindowStyle Hidden
'''
    subprocess.run(['powershell.exe','-NoProfile','-Command',script],check=True,
                   creationflags=subprocess.CREATE_NO_WINDOW,timeout=20,capture_output=True)
