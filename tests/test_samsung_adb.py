import json,tempfile,threading,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import xml.etree.ElementTree as ET
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'control'))
from samsung_adb import SamsungAdb
from focus_control import FocusControl

class SamsungTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
    def tearDown(self):self.temp.cleanup()
    def ui(self,iso='800',speed='10'):
        return ET.fromstring(f'''<hierarchy><node resource-id="com.sec.android.app.camera:id/shooting_mode_list" content-desc="Pro, Mode"/>
        <node resource-id="com.sec.android.app.camera:id/pro_main_item_button" content-desc="ISO" bounds="[4,1521][172,1689]"/>
        <node resource-id="com.sec.android.app.camera:id/pro_main_item_text" text="{iso}" bounds="[4,1608][172,1647]"/>
        <node resource-id="com.sec.android.app.camera:id/pro_main_item_button" content-desc="SPEED" bounds="[231,1521][399,1689]"/>
        <node resource-id="com.sec.android.app.camera:id/pro_main_item_text" text="{speed}" bounds="[231,1608][399,1647]"/>
        <node resource-id="com.sec.android.app.camera:id/pro_main_item_sub_text" text="F 1,5"/>
        </hierarchy>''')
    def phone(self):
        phone=object.__new__(SamsungAdb);phone.runtime=self.root;phone.journal=self.root/'journal';phone.journal.mkdir();phone.profile={'direct_iso':800};phone.expected=None;phone.last_capture=None
        phone.adb=SimpleNamespace(device='fake-phone');phone.taps=[]
        phone.ready=lambda **kwargs:{'shutter_xy':[100,200]}
        phone.tap=lambda x,y:phone.taps.append((x,y))
        phone._files=lambda:{'old.jpg','old.dng'}
        return phone
    def test_samsung_reads_sibling_setting_nodes_and_fractional_shutter(self):
        settings=SamsungAdb.settings_from_ui(self.ui())
        self.assertEqual(settings['iso'],800);self.assertEqual(settings['exposure_seconds'],10);self.assertEqual(settings['aperture'],1.5)
        self.assertEqual(SamsungAdb.settings_from_ui(self.ui(speed='1/125'))['exposure_seconds'],1/125)
        with self.assertRaises(RuntimeError):SamsungAdb.settings_from_ui(self.ui(iso='AUTO'))
    def test_focus_value_is_read_from_phone_control_not_ocr(self):
        phone=self.phone();phone._ui=lambda:ET.fromstring('<hierarchy><node resource-id="com.sec.android.app.camera:id/focus_slider" content-desc="0.8, Focus"/></hierarchy>')
        self.assertEqual(phone.read_focus_value(),.8)
        phone._ui=lambda:ET.fromstring('<hierarchy/>')
        with self.assertRaises(RuntimeError):phone.read_focus_value()

    def test_focus_adjusts_using_phone_readback_after_a_short_swipe(self):
        focus=FocusControl(object(),self.root,threading.Event());moves=[];values=iter([1.,.7,.8])
        focus.drag=lambda delta,restore=False:moves.append(delta)
        focus.read=lambda restore=False:next(values)
        focus.close=lambda restore=False:None
        self.assertEqual(focus.set(.8),.8)
        self.assertAlmostEqual(moves[-1],-41)
        self.assertEqual(moves[:3],[-140,-140,-140])

    def test_samsung_focus_uses_small_steps_and_verifies_actual_value(self):
        focus=FocusControl(SimpleNamespace(read_focus_value=lambda:.7),self.root)
        values=iter([.7,.8]);moves=[];closed=[]
        focus.read=lambda restore=False:next(values)
        focus.drag=lambda delta,restore=False:moves.append(delta)
        focus.close=lambda restore=False:closed.append(True)
        self.assertEqual(focus.set(.8),.8)
        self.assertEqual(len(moves),1);self.assertAlmostEqual(moves[0],-22)
        self.assertEqual(closed,[True])

    def test_mismatched_settings_fail_before_shutter(self):
        phone=self.phone();phone._ui=lambda:self.ui()
        with self.assertRaises(RuntimeError):phone.configure_capture({'exposure_seconds':1})
        self.assertEqual(phone.taps,[])
    def test_uncertain_shutter_is_persisted_and_not_repeated(self):
        phone=self.phone();phone.trigger('intent-once')
        self.assertEqual(phone.taps,[(100,200)])
        record=json.loads((phone.journal/'intent-once.json').read_text());self.assertEqual(record['status'],'intent')
        with self.assertRaises(RuntimeError):phone.trigger('intent-once')
        self.assertEqual(len(phone.taps),1)
    def test_file_completion_requires_one_stable_jpeg_raw_pair(self):
        phone=self.phone();phone.trigger('stable-photo')
        phone._files=lambda:{'old.jpg','old.dng','new.jpg','new.dng'}
        phone.adb.run=lambda *args,**kwargs:'24697608' if args[-1].endswith('.dng') else '1000000'
        with patch('samsung_adb.time.sleep'):phone.wait_complete(10,threading.Event())
        self.assertEqual(phone.last_capture['status'],'complete');self.assertEqual(phone.last_capture['jpeg'],'new.jpg')
    def test_ambiguous_photos_do_not_trigger_a_retry(self):
        phone=self.phone();phone.trigger('ambiguous')
        phone._files=lambda:{'one.jpg','one.dng','two.jpg','two.dng'}
        with self.assertRaises(RuntimeError):phone.wait_complete(10,threading.Event())
        self.assertEqual(len(phone.taps),1)
    def test_focus_commands_use_adb_coordinates_without_windows_input(self):
        class Phone:
            def __init__(self):self.taps=[];self.swipes=[]
            def focus(self):pass
            def screenshot(self):return None,SimpleNamespace(left=0,top=0)
            def tap(self,x,y):self.taps.append((x,y))
            def swipe(self,*coords):self.swipes.append(coords)
        phone=Phone();focus=FocusControl(phone,self.root,threading.Event());focus.mapping=(10,20,2)
        with patch('focus_control.time.sleep'):
            focus.click(22,33,focus.mapping)
            focus.open=lambda restore=False:None
            focus.drag(-140)
        self.assertEqual(phone.taps,[(54,86)])
        self.assertEqual(phone.swipes,[(374,1272,94,1272)])

if __name__=='__main__':unittest.main(verbosity=2)
