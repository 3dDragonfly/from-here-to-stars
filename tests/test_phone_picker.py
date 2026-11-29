import gc,json,sys,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'control'))
from direct_phone import AdbClient
from engine import Controller
from phone_picker import camera_supported,phone_name,show_phone_picker
import test_usb
from test_usb import USB,WIFI
from test_control import wait

# Reuse the simulated ADB runner without repeating its inherited test methods.
class PhoneSelectionTests(unittest.TestCase):
    setUp=test_usb.UsbTests.setUp
    tearDown=test_usb.UsbTests.tearDown
    runner=test_usb.UsbTests.runner
    def factory(self,path=None,device=None,**kwargs):return AdbClient(path,device,runner=self.runner,**kwargs)
    def controller(self):
        c=Controller(self.root/'runtime');c.configure({'adb_path':str(self.executable),'connection_mode':'samsung_adb','direct_device':WIFI});return c
    def test_explicit_phone_selection_sets_only_selected_device_without_camera(self):
        self.rows.append(('SECOND-S10E','device'));c=self.controller()
        with patch('direct_phone.AdbClient',side_effect=self.factory):c.submit('direct_select',{'device':'SECOND-S10E'});state=wait(c)
        self.assertEqual(state['stage'],'complete',state)
        self.assertEqual(state['profile']['direct_device'],'SECOND-S10E');self.assertEqual(state['profile']['connection_transport'],'usb')
        self.assertEqual(state['connection']['model'],'SM-G970F');self.assertEqual(state['sent'],0)
        self.assertTrue(all(args==['devices','-l'] or args[2:]==['shell','getprop','ro.product.model'] for args in self.calls))
        adb=self.factory(self.executable,'SECOND-S10E',preference='usb');self.assertEqual(adb.select(),'SECOND-S10E')
    def test_local_api_can_select_phone_without_capture(self):
        import http.client,threading
        from app import make_server
        c=self.controller();server=make_server(c,'test-token',port=0)
        worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
        try:
            with patch('direct_phone.AdbClient',side_effect=self.factory):
                client=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=3)
                client.request('POST','/api/direct_select',body=json.dumps({'device':USB}),headers={'Authorization':'Bearer test-token','Content-Type':'application/json'})
                response=client.getresponse();body=json.loads(response.read());client.close()
                self.assertEqual(response.status,202,body);state=wait(c)
            self.assertEqual(state['stage'],'complete',state);self.assertEqual(state['profile']['direct_device'],USB)
            self.assertEqual(state['sent'],0)
        finally:server.shutdown();server.server_close();worker.join(timeout=2)
    def test_selected_usb_missing_does_not_switch_to_another_phone(self):
        self.rows.append(('SECOND-S10E','device'))
        self.rows=[r for r in self.rows if r[0]!=USB]
        with self.assertRaisesRegex(RuntimeError,'valgte USB-mobil'):self.factory(self.executable,USB,preference='usb').select()
    def test_selected_wifi_missing_does_not_switch_to_another_phone(self):
        self.rows=[('10.1.2.99:45678','device')]
        with self.assertRaisesRegex(RuntimeError,'valgte Wi-Fi-mobil'):self.factory(self.executable,WIFI,preference='wifi').select()
    def test_a26_cannot_be_selected_as_camera_even_through_controller(self):
        self.rows.append(('TEST-A26','device'));self.models['TEST-A26']='SM-A266B';c=self.controller()
        with patch('direct_phone.AdbClient',side_effect=self.factory):c.submit('direct_select',{'device':'TEST-A26'});state=wait(c)
        self.assertEqual(state['stage'],'error');self.assertEqual(state['profile']['direct_device'],WIFI);self.assertEqual(state['sent'],0)
        self.assertIn('SM-A266B',str(state['errors']))
    def test_a26_selection_reaches_existing_pointing_window_with_two_phones(self):
        import tkinter as tk
        from tkinter import ttk
        from pointing_dialog import show_pointing
        c=self.controller();self.rows=[(USB,'device'),('TEST-A26','device')];self.models['TEST-A26']='SM-A266B'
        (c.runtime/'pointing.json').write_text(json.dumps({'location':{'latitude':50,'longitude':0,'altitude_m':0},'device':USB,'target':'Polaris / Nordstjernen'}))
        selected=[]
        class SensorLink:
            closed=False
            def __init__(self,runtime,device,adb_path=None):selected.append(device);self.info={'model':'SM-A266B'}
            @staticmethod
            def devices(*args):return [{'device':USB,'model':'SM-G970F','transport':'USB'},{'device':'TEST-A26','model':'SM-A266B','transport':'USB'}]
            def connect(self,location):return self.info
            def sample(self):return {'fresh':False,'foreground':True,'age_ms':2000}
            def close(self):SensorLink.closed=True
        def descendants(widget):
            for child in widget.winfo_children():yield child;yield from descendants(child)
        root=tk.Tk();root.withdraw()
        def spin(condition):
            deadline=time.monotonic()+4
            while time.monotonic()<deadline:
                root.update()
                if condition():return
                time.sleep(.02)
            self.fail('Phone selection did not update')
        try:
            with patch('pointing.AdbClient',side_effect=self.factory),patch('pointing_dialog.PointingLink',SensorLink),patch('pointing_dialog.target_altaz',return_value={'azimuth_deg':0,'altitude_deg':50,'above_horizon':True,'utc':'2026-11-29T12:00:00+00:00'}):
                popup=show_pointing(root,c);popup.withdraw()
                chooser=next(w for w in descendants(popup) if isinstance(w,ttk.Combobox))
                spin(lambda:'S10e' in chooser.get())
                dialog=show_phone_picker(root,c,lambda row:self.fail('No camera selection expected'),popup.select_sensor_device)
                tree=next(w for w in descendants(dialog) if isinstance(w,ttk.Treeview));spin(lambda:len(tree.get_children())==2)
                a26=next(key for key in tree.get_children() if tree.set(key,'device')=='TEST-A26')
                tree.selection_set(a26);tree.focus(a26);tree.event_generate('<<TreeviewSelect>>');root.update()
                next(w for w in descendants(dialog) if isinstance(w,ttk.Button) and w.cget('text')=='Brug til pejling').invoke();root.update()
                self.assertIn('Galaxy A26',chooser.get())
                connect=next(w for w in descendants(popup) if isinstance(w,ttk.Button) and w.cget('text')=='Forbind sensorer')
                spin(lambda:str(connect.cget('state'))=='normal');connect.invoke();spin(lambda:bool(selected))
                self.assertEqual(selected,['TEST-A26']);self.assertEqual(c.profile['direct_device'],WIFI)
                popup.destroy();root.update();spin(lambda:SensorLink.closed);time.sleep(.1)
        finally:root.destroy();gc.collect()
    def test_picker_routes_a26_to_pointing_without_changing_camera(self):
        import tkinter as tk
        from tkinter import ttk
        self.rows=[('TEST-A26','device')];self.models['TEST-A26']='SM-A266B';c=self.controller();received=[];camera=[]
        root=tk.Tk();root.withdraw()
        def descendants(widget):
            for child in widget.winfo_children():yield child;yield from descendants(child)
        try:
            with patch('pointing.AdbClient',side_effect=self.factory):
                dialog=show_phone_picker(root,c,camera.append,received.append)
                deadline=time.monotonic()+3
                while time.monotonic()<deadline:
                    root.update();tree=next(w for w in descendants(dialog) if isinstance(w,ttk.Treeview))
                    if tree.get_children():break
                    time.sleep(.02)
                self.assertEqual(len(tree.get_children()),1)
                item=tree.get_children()[0]
                self.assertEqual(tree.set(item,'pointing'),'Ja (afprøvet)')
                self.assertEqual(tree.set(item,'capture'),'Kommer senere')
                buttons={w.cget('text'):w for w in descendants(dialog) if isinstance(w,ttk.Button)}
                self.assertEqual(str(buttons['Brug som kameramobil'].cget('state')),'disabled')
                self.assertEqual(str(buttons['Brug til pejling'].cget('state')),'normal')
                self.assertTrue(buttons['Brug til pejling'].winfo_ismapped())
                buttons['Brug til pejling'].invoke();root.update()
            self.assertEqual(received,['TEST-A26']);self.assertEqual(camera,[])
            self.assertEqual(c.profile['direct_device'],WIFI);self.assertEqual(c.snapshot()['sent'],0)
            self.assertIn('Galaxy A26',phone_name('SM-A266B'));self.assertFalse(camera_supported('SM-A266B'))
        finally:root.destroy();gc.collect()

if __name__=='__main__':unittest.main()
