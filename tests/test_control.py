"""Hardware-free end-to-end tests: no Windows input or real photos are triggered."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from http.client import HTTPConnection
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'control'))
import engine
import cv2
import numpy as np
from PIL import Image,ImageDraw
from engine import Controller
from app import make_server
from phone_link import PhoneLink


def stars(shift=0):
    rng=np.random.default_rng(72)
    yy,xx=np.mgrid[:320,:480]
    image=np.full((320,480),.015,np.float32)
    for x,y,flux in zip(rng.uniform(25,450,70),rng.uniform(25,295,70),rng.uniform(.2,.9,70)):
        image += flux*np.exp(-((xx-x-shift)**2+(yy-y)**2)/(2*1.4**2))
    image=np.uint8(np.clip(image,0,1)*255)
    return Image.fromarray(np.repeat(image[...,None],3,axis=2))


class FakeCamera:
    def __init__(self,folder):
        self.folder=folder
        self.sent=0
    def preflight(self):
        return {'fake_camera':True}
    def trigger(self):
        self.sent+=1
        name=f'20261128_2000{self.sent:02}'
        stars(self.sent*.8).save(self.folder/(name+'.jpg'),quality=98)
        (self.folder/(name+'.dng')).write_bytes(b'II*\x00FAKE-RAW-'+bytes([self.sent])*100)
    def wait_complete(self,exposure,cancelled):
        time.sleep(.04)


def wait(controller,timeout=20):
    deadline=time.monotonic()+timeout
    while controller.snapshot()['busy'] and time.monotonic()<deadline:
        time.sleep(.02)
    state=controller.snapshot()
    if state['busy']:
        raise AssertionError('Controller did not complete in time')
    return state


class ControlTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.base=Path(self.temp.name)
        self.source=self.base/'phone';self.source.mkdir()
        self.camera=FakeCamera(self.source)
        self.control=Controller(self.base/'runtime',camera_factory=lambda:self.camera)
        self.control.configure({'camera_dir':str(self.source),'count':4,'pause_seconds':0})
    def tearDown(self):
        wait(self.control)
        self.temp.cleanup()

    def test_capture_download_preview_and_idempotent_retry(self):
        self.control.submit('capture',{'count':4},'same-request')
        again=self.control.submit('capture',{'count':4},'same-request')
        self.assertTrue(again['already_submitted'])
        with self.assertRaises(RuntimeError):
            self.control.submit('capture',{'count':4},'another-request')
        result=wait(self.control)
        self.assertEqual(result['stage'],'complete',result)
        self.assertEqual((self.camera.sent,result['captured'],result['downloaded_raw'],result['downloaded_jpeg']),(4,4,4,4))
        self.assertEqual(result['preview_count'],4,result)
        elapsed=result['elapsed_seconds']
        time.sleep(.03)
        self.assertEqual(self.control.snapshot()['elapsed_seconds'],elapsed)
        with Image.open(result['preview_path']) as im:
            self.assertGreater(im.width,100)
        for record in result['files']:
            with (self.source/record['file']).open('rb') as f:
                self.assertEqual(hashlib.file_digest(f,'sha256').hexdigest(),record['sha256'])
        self.control.submit('capture',{'count':4},'same-request')
        self.assertEqual(self.camera.sent,4)
        restarted=Controller(self.base/'runtime',camera_factory=lambda:self.camera)
        self.assertTrue(restarted.submit('capture',{'count':4},'same-request')['already_submitted'])
        self.assertEqual(self.camera.sent,4)

    def test_stop_does_not_send_remaining_shutters(self):
        self.control.submit('capture',{'count':10})
        deadline=time.monotonic()+5
        while self.control.snapshot()['captured']<1 and time.monotonic()<deadline:
            time.sleep(.01)
        self.control.stop()
        state=wait(self.control)
        self.assertEqual(state['stage'],'stopped')
        self.assertGreaterEqual(self.camera.sent,1)
        self.assertLess(self.camera.sent,10)
        self.assertEqual(state['downloaded_jpeg'],state['captured'])

    def test_transfer_failure_is_not_reported_as_success(self):
        self.camera.trigger()
        copy=engine.copy_verified
        def fail_raw(source,destination):
            if Path(source).suffix=='.dng':
                raise OSError('Simulated cloud provider failure')
            return copy(source,destination)
        with patch('engine.copy_verified',side_effect=fail_raw):
            self.control.submit('import',{'count':1})
            result=wait(self.control)
        self.assertEqual(result['stage'],'complete_with_errors')
        self.assertEqual(result['downloaded_raw'],0)
        self.assertEqual(result['downloaded_jpeg'],1)
        self.assertEqual(result['preview_count'],1)
        self.assertTrue(any('cloud provider failure' in x for x in result['errors']))
        self.assertEqual(self.camera.sent,1)

    def test_rejects_invalid_capture_without_hardware(self):
        for count in (0,True,1.5,1001):
            with self.assertRaises(ValueError):
                self.control.submit('capture',{'count':count})
        self.assertEqual(self.camera.sent,0)

    def test_raw_rejects_remote_camera_folder_before_starting_process(self):
        self.control.submit('raw',{'input':str(self.base/'CrossDevice'/'phone'/'Camera')})
        result=wait(self.control)
        self.assertEqual(result['stage'],'error')
        self.assertIn('lokalt',result['message'])
        self.assertIsNone(self.control.child)
        self.assertEqual(self.camera.sent,0)

    def test_api_auth_origin_and_single_submission(self):
        server=make_server(self.control,'test-secret',0)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        def request(method,path,body=None,headers=None):
            http=HTTPConnection('127.0.0.1',server.server_port,timeout=5)
            try:
                http.request(method,path,body=body,headers=headers or {})
                response=http.getresponse()
                return response.status,json.load(response)
            finally:
                http.close()
        try:
            self.assertEqual(request('GET','/api/status')[0],401)
            code,_=request('POST','/api/capture',b'{"count":1}',{
                'Authorization':'Bearer test-secret','Content-Type':'application/json','Origin':'https://example.com'})
            self.assertEqual(code,403)
            self.assertEqual(self.camera.sent,0)
            payload=json.dumps({'count':1,'request_id':'retry-key'}).encode()
            for _ in range(2):
                code,_=request('POST','/api/capture',payload,{
                    'Authorization':'Bearer test-secret','Content-Type':'application/json'})
                self.assertEqual(code,202)
            result=wait(self.control)
            self.assertEqual(result['captured'],1)
            self.assertEqual(self.camera.sent,1)
        finally:
            server.shutdown();server.server_close()

    def test_visual_controls_scale_and_no_shutter_in_sky_image(self):
        adapter=object.__new__(PhoneLink)
        adapter.template=cv2.imread(str(Path(__file__).resolve().parents[1]/'control/assets/pro-mode.png'),0)
        image=Image.new('RGB',(364,774),'black')
        draw=ImageDraw.Draw(image);draw.ellipse((149,642,213,706),fill='white')
        template=Image.fromarray(adapter.template).convert('RGB');image.paste(template,(165,595))
        result=adapter.controls(image)
        self.assertIsNotNone(result)
        self.assertTrue(result['pro'],result)
        other_mode=Image.new('RGB',(364,774),'black')
        ImageDraw.Draw(other_mode).ellipse((149,642,213,706),fill='white')
        other_mode.paste(template.point(lambda p:int(p*.6)),(245,595))
        self.assertFalse(adapter.controls(other_mode)['pro'])
        for factor in (.8,1.5):
            scaled=image.resize((round(364*factor),round(774*factor)))
            result=adapter.controls(scaled)
            self.assertIsNotNone(result)
            self.assertTrue(result['pro'],result)
        self.assertIsNone(adapter.controls(stars()))

    def test_ready_can_be_observed_while_stop_panel_has_focus(self):
        adapter=object.__new__(PhoneLink)
        adapter.hwnd=42
        adapter.template=cv2.imread(str(Path(__file__).resolve().parents[1]/'control/assets/pro-mode.png'),0)
        image=Image.new('RGB',(364,774),'black')
        ImageDraw.Draw(image).ellipse((149,642,213,706),fill='white')
        image.paste(Image.fromarray(adapter.template).convert('RGB'),(165,595))
        class Rect:
            left=100
            top=100
        class Windows:
            def GetForegroundWindow(self):return 99
            def WindowFromPoint(self,point):return 43
            def GetAncestor(self,window,kind):return 42
        adapter.u=Windows()
        adapter.screenshot=lambda:(image,Rect())
        self.assertIsNotNone(adapter.ready())


class FocusTests(unittest.TestCase):
    setUp_base=ControlTests.setUp
    tearDown=ControlTests.tearDown
    # Reuse the existing, hardware-free camera and controller fixture.
    def setUp(self):
        self.setUp_base()
        self.camera.focus=.8;self.focus_moves=[]
        outer=self
        class Focus:
            def __init__(self,camera,folder,cancelled):self.camera=camera;self.cancelled=cancelled
            def read(self):return self.camera.focus
            def close(self):pass
            def set(self,value,restore=False):
                if self.cancelled.is_set() and not restore:raise InterruptedError('stopped')
                outer.focus_moves.append((value,restore));self.camera.focus=value;return value
        self.control.focus_factory=Focus
        self.truth_points=np.random.default_rng(384).uniform([30,30],[450,290],(30,2))

    def catalog(self,path):
        # Independent synthetic catalogue: true optimum is 0.8.
        value=self.camera.focus
        return {'points':self.truth_points.copy(),'hfr':np.full(len(self.truth_points),3+80*(value-.8)**2),
                'flux':np.full(len(self.truth_points),100.)}

    def test_focus_sweep_restores_and_keeps_science_series(self):
        science=self.base/'previous-science';science.mkdir();self.control.last_capture=science
        with patch('focus_analysis.inspect_raw',side_effect=self.catalog):
            self.control.submit('focus_test',{'values':[.7,.8,.9],'frames':1},'focus-once')
            result=wait(self.control)
        self.assertEqual(result['stage'],'complete',result)
        self.assertEqual(self.camera.sent,3)
        self.assertEqual(self.camera.focus,.8)
        self.assertTrue(result['focus_restored'])
        self.assertEqual(self.focus_moves[-1],(.8,True))
        self.assertEqual(self.control.last_capture,science)
        self.assertEqual(result['focus_summary']['best_focus'],.8)
        self.assertEqual(len(result['focus_summary']['rows']),3)
        self.assertEqual((result['downloaded_jpeg'],result['downloaded_raw']),(3,3))
        self.assertEqual(len(list(Path(result['session']).glob('focus-*/Originals/*.dng'))),3)
        self.control.submit('focus_test',{'values':[.7,.8,.9],'frames':1},'focus-once')
        self.assertEqual(self.camera.sent,3)
        restarted=Controller(self.control.runtime,camera_factory=lambda:self.camera)
        self.assertEqual(restarted.snapshot()['focus_summary']['best_focus'],.8)

    def test_focus_stop_restores_and_does_not_continue(self):
        original=self.camera.wait_complete
        def finish(exposure,cancelled):
            original(exposure,cancelled);self.control.stop()
        self.camera.wait_complete=finish
        with patch('focus_analysis.inspect_raw',side_effect=self.catalog):
            self.control.submit('focus_test',{'values':[.7,.8,.9]})
            result=wait(self.control)
        self.assertEqual(result['stage'],'stopped',result)
        self.assertEqual(self.camera.sent,1)
        self.assertEqual(self.camera.focus,.8)
        self.assertEqual(result['downloaded_raw'],1)
        self.assertFalse(result['focus_summary']['complete'])
        self.assertIsNone(result['focus_summary']['best_focus'])

    def test_focus_measurement_failure_restores(self):
        with patch('focus_analysis.inspect_raw',side_effect=RuntimeError('simulated measurement failure')):
            self.control.submit('focus_test',{'values':[.7,.8]})
            result=wait(self.control)
        self.assertEqual(result['stage'],'error')
        self.assertEqual(self.camera.sent,1)
        self.assertEqual(self.camera.focus,.8)
        self.assertTrue(result['focus_restored'])
        self.assertFalse(result['focus_summary']['complete'])

    def test_bad_focus_readback_never_triggers_photo(self):
        normal=self.control.focus_factory
        class Wrong(normal):
            def set(self,value,restore=False):
                if not restore:raise RuntimeError('Focus readback mismatch')
                return super().set(value,restore=restore)
        self.control.focus_factory=Wrong
        self.control.submit('focus_test',{'values':[.7,.8]})
        result=wait(self.control)
        self.assertEqual(result['stage'],'error')
        self.assertEqual(self.camera.sent,0)
        self.assertTrue(result['focus_restored'])

    def test_focus_validation_and_manual_set_without_exposure(self):
        for value in (True,float('nan'),-1,1.1,.75,None):
            with self.assertRaises(ValueError):self.control.submit('focus_set',{'focus':value})
        for params in ({'values':[.8,.8]},{'values':[.8]},{'frames':True},{'frames':4}):
            with self.assertRaises(ValueError):self.control.submit('focus_test',params)
        self.control.submit('focus_set',{'focus':.7})
        result=wait(self.control)
        self.assertEqual(result['stage'],'complete')
        self.assertEqual(self.camera.focus,.7)
        self.assertEqual(self.camera.sent,0)

    def test_focus_window_starts_default_test(self):
        import tkinter as tk
        from app import desktop
        def descendants(widget):
            for child in widget.winfo_children():
                yield child;yield from descendants(child)
        def drive():
            root=tk._default_root;root.withdraw()
            try:
                focus_button=next(w for w in descendants(root) if isinstance(w,tk.ttk.Button) and w.cget('text')=='Fokus …')
                focus_button.invoke()
                popup=next(w for w in root.winfo_children() if isinstance(w,tk.Toplevel));popup.withdraw()
                start=next(w for w in descendants(popup) if isinstance(w,tk.ttk.Button) and 'Test fokus' in w.cget('text'))
                start.invoke()
                state=wait(self.control)
                self.assertEqual(state.get('action'),'focus_test',state)
                self.assertEqual(state['requested'],3)
                self.assertEqual(state['focus_summary']['best_focus'],.8)
                entry=next(w for w in descendants(popup) if isinstance(w,tk.ttk.Spinbox))
                entry.set('0,7')
                manual=next(w for w in descendants(popup) if isinstance(w,tk.ttk.Button) and w.cget('text')=='Indstil fokus')
                manual.invoke()
                state=wait(self.control)
                self.assertEqual(state['stage'],'complete',state)
                self.assertEqual(self.camera.focus,.7)
                self.assertEqual(self.camera.sent,3)
            finally:root.destroy()
        with patch('focus_analysis.inspect_raw',side_effect=self.catalog),patch('tkinter.Tk.mainloop',side_effect=drive):
            desktop(self.control)
        # Destroy Tcl variable cycles on the creating thread before later workers run.
        import gc
        gc.collect()

    def test_focus_ruler_uses_manual_shutter_geometry(self):
        from focus_control import FocusControl
        image=Image.new('RGB',(364,774),'black');draw=ImageDraw.Draw(image)
        draw.ellipse((156,654,208,706),fill='white')
        draw.rectangle((262,538,269,547),fill='yellow');draw.rectangle((181,609,183,633),fill='yellow')
        detector=object.__new__(PhoneLink)
        detector.template=cv2.imread(str(Path(__file__).resolve().parents[1]/'control/assets/pro-mode.png'),0)
        class Phone:
            def screenshot(self):return image,None
            def controls(self,im):return detector.controls(im)
        f=FocusControl(Phone(),self.base/'focus')
        normalized,_,controls,mapping=f.frame()
        self.assertEqual(controls['shutter_diameter'],53)
        self.assertEqual(mapping,(0.,0.,1.))
        self.assertTrue(f.is_ruler(normalized))

    def test_cloudy_focus_frames_do_not_choose_a_winner(self):
        from focus_analysis import summarize
        empty={'points':np.empty((0,2)),'hfr':np.empty(0),'flux':np.empty(0)}
        result=summarize([{'focus':v,'path':Path(str(v)+'.dng'),'catalog':empty} for v in (.7,.8)])
        self.assertIsNone(result['best_focus'])
        self.assertEqual(len(result['rows']),2)

    def test_ocr_uses_selected_number_and_rejects_ambiguity(self):
        from focus_control import focus_word_value
        def word(text,x):return {'text':text,'x':x,'y':225,'width':50,'height':32}
        self.assertEqual(focus_word_value([word('0.7',250),word('0.8',465),word('I.O',720)]),.8)
        self.assertEqual(focus_word_value([word('I.O',465)]),1.)
        for words in ([],[word('0.8',250)],[word('0.8',460),word('0.9',470)]):
            with self.assertRaises(RuntimeError):focus_word_value(words)


if __name__=='__main__':
    unittest.main(verbosity=2)
