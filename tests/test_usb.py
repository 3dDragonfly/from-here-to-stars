"""Transport selection and real GUI USB action, using simulated ADB devices."""
import gc,json,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'control'))
from direct_phone import AdbClient,transport_kind
from engine import Controller
from test_control import wait

USB='TEST-S10E';WIFI='10.1.2.3:43210';MDNS='adb-TEST-S10E-abc._adb-tls-connect._tcp'
class UsbTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.executable=self.root/'adb.exe';self.executable.write_bytes(b'never executed')
        self.rows=[(USB,'device'),(WIFI,'device'),(MDNS,'device')];self.calls=[]
        self.models={};self.identities={USB:'PHONE-ONE',WIFI:'PHONE-ONE',MDNS:'PHONE-ONE'}
    def tearDown(self):self.temp.cleanup()
    def runner(self,command,**kw):
        args=command[1:];self.calls.append(args)
        if args==['devices','-l']:out='List of devices attached\n'+'\n'.join(d+' '+state for d,state in self.rows)+'\n'
        elif args[:1]==['-s'] and args[2:]==['shell','getprop','ro.product.model']:out=self.models.get(args[1],'SM-G970F')
        elif args[:1]==['-s'] and args[2:]==['shell','getprop','ro.serialno']:out=self.identities.get(args[1],args[1])
        else:raise AssertionError('Unexpected command: '+repr(args))
        return subprocess.CompletedProcess(command,0,out,'')
    def client(self,preference='auto',device=WIFI):return AdbClient(self.executable,device,runner=self.runner,preference=preference)
    def test_auto_prefers_usb_despite_saved_wifi_and_mdns_alias(self):
        adb=self.client();self.assertEqual(adb.select(),USB)
        self.assertEqual(transport_kind(adb.device),'usb')
        self.assertFalse(any(WIFI in c or MDNS in c for c in self.calls))
    def test_explicit_usb_does_not_fall_back_to_available_wifi(self):
        self.rows=[(WIFI,'device'),(MDNS,'device')]
        with self.assertRaisesRegex(RuntimeError,'Ingen godkendt S10e via USB'):self.client('usb').select()
    def test_unauthorized_usb_has_clear_approval_message(self):
        self.rows=[(USB,'unauthorized'),(WIFI,'device')]
        with self.assertRaisesRegex(RuntimeError,'Godkend USB'):self.client('usb').select()
    def test_auto_without_usb_uses_saved_wifi(self):
        self.rows=[(WIFI,'device'),(MDNS,'device')]
        self.assertEqual(self.client().select(),WIFI)
    def test_wifi_selection_ignores_usb_and_deduplicates_same_phone(self):
        self.assertEqual(self.client('wifi',device=USB).select(),WIFI)
        self.assertFalse(any(c[:2]==['-s',USB] for c in self.calls))
    def test_two_usb_phones_are_rejected_before_any_camera_action(self):
        self.rows.append(('SECOND-S10E','device'))
        with self.assertRaisesRegex(RuntimeError,'Flere S10e'):self.client().select()
    def test_failed_command_stays_on_selected_usb_without_retry(self):
        adb=self.client();adb.select();attempts=[]
        def fail(command,**kw):
            attempts.append(command);return subprocess.CompletedProcess(command,1,'','device offline')
        adb.runner=fail
        with self.assertRaises(RuntimeError):adb.run('shell','echo','test',device=True)
        self.assertEqual(len(attempts),1);self.assertEqual(attempts[0][1:3],['-s',USB])
    def test_configuration_validates_and_persists_transport(self):
        controller=Controller(self.root/'runtime')
        controller.configure({'connection_transport':'usb'})
        self.assertEqual(Controller(self.root/'runtime').profile['connection_transport'],'usb')
        with self.assertRaises(ValueError):controller.configure({'connection_transport':'bluetooth'})
    def test_usb_button_discovers_phone_without_pairing_or_capture(self):
        import tkinter as tk
        from tkinter import ttk
        from connection_dialog import show_connection
        controller=Controller(self.root/'runtime')
        controller.configure({'connection_mode':'samsung_adb','adb_path':str(self.executable),'direct_device':WIFI})
        real_client=AdbClient
        def factory(path=None,device=None,**kwargs):return real_client(path,device,runner=self.runner,**kwargs)
        def descendants(widget):
            for child in widget.winfo_children():yield child;yield from descendants(child)
        root=tk.Tk();root.withdraw()
        # Avoid a discovery worker: this test exercises the actual USB button/job.
        class NoDiscovery:
            def __init__(self,*args,**kwargs):pass
            def start(self):pass
        try:
            with patch('connection_dialog.threading.Thread',NoDiscovery):dialog=show_connection(root,controller)
            dialog.withdraw()
            button=next(w for w in descendants(dialog) if isinstance(w,ttk.Button) and w.cget('text')=='Find og brug USB')
            with patch('direct_phone.AdbClient',side_effect=factory):
                button.invoke();state=wait(controller)
            root.update_idletasks()
            self.assertEqual(state['stage'],'complete',state)
            self.assertEqual(state['profile']['connection_transport'],'usb')
            self.assertEqual(state['profile']['direct_device'],USB)
            self.assertEqual(state['connection']['transport'],'usb')
            self.assertEqual(state['sent'],0)
            self.assertEqual(len(self.calls),2)
        finally:root.destroy();gc.collect()

if __name__=='__main__':unittest.main()
