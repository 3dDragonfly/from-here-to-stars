import gc,json,sys,tempfile,time,unittest
from datetime import datetime,timezone
from pathlib import Path
from unittest.mock import patch
PROJECT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(PROJECT/'control'));sys.path.insert(0,str(PROJECT/'AstroCam-Stack/lib'))
from pointing import guidance,target_altaz,location_values,signed_angle,sensor_readout

class PointingTests(unittest.TestCase):
    def sample(self,**changes):
        return dict({'foreground':True,'fresh':True,'age_ms':20,'accuracy':3,
            'back_azimuth_true_deg':359,'back_altitude_deg':30,'pitch_deg':0,'roll_deg':0},**changes)
    def target(self,az=1,alt=40):return {'azimuth_deg':az,'altitude_deg':alt,'above_horizon':alt>0}
    def test_short_turn_crosses_north_in_both_directions(self):
        result=guidance(self.sample(),self.target())
        self.assertEqual(result['delta_az_deg'],2);self.assertEqual(result['delta_alt_deg'],10)
        self.assertIn('Højre',result['horizontal'])
        result=guidance(self.sample(back_azimuth_true_deg=1),self.target(359))
        self.assertEqual(result['delta_az_deg'],-2);self.assertIn('Venstre',result['horizontal'])
    def test_unusable_samples_have_no_direction_arrows(self):
        for changes in ({'fresh':False},{'foreground':False},{'age_ms':1600},{'age_ms':-1},{'accuracy':0},{'back_azimuth_true_deg':None},{'back_altitude_deg':float('nan')}):
            result=guidance(self.sample(**changes),self.target())
            self.assertFalse(result['usable']);self.assertNotIn('horizontal',result)
        self.assertFalse(guidance(self.sample(),self.target(),extra_age_ms=1600)['usable'])
    def test_raw_sensor_readings_visible_without_compass_or_target_guidance(self):
        text=sensor_readout(self.sample(accuracy=0,pitch_deg=12,roll_deg=-3),'A26')
        self.assertIn('Pitch 12.0',text);self.assertIn('roll -3.0',text);self.assertIn('kompasstatus 0/3',text)
        self.assertIn('venter',sensor_readout(self.sample(age_ms=1600),'A26'))
        self.assertIn('baggrunden',sensor_readout(self.sample(foreground=False),'A26'))
    def test_below_horizon_target_does_not_give_pointing_instructions(self):
        result=guidance(self.sample(),self.target(0,-20))
        self.assertFalse(result['usable']);self.assertIn('horisont',result['message'])
    def test_near_vertical_direction_is_labelled_ambiguous(self):
        result=guidance(self.sample(back_altitude_deg=89),self.target())
        self.assertTrue(result['usable']);self.assertIn('usikker',result['horizontal'])
    def test_spherical_separation_and_angle_wrap(self):
        result=guidance(self.sample(back_azimuth_true_deg=0,back_altitude_deg=45),self.target(0,45))
        self.assertAlmostEqual(result['separation_deg'],0,places=5)
        self.assertEqual(signed_angle(359),-1);self.assertEqual(signed_angle(-359),1)
    def test_offline_altaz_matches_equatorial_transit_geometry(self):
        # At J2000 noon Greenwich sidereal angle is ~280.460618 deg.
        when=datetime(2000,1,1,12,tzinfo=timezone.utc)
        site={'latitude':50,'longitude':0,'altitude_m':0}
        transit=target_altaz(280.460618,0,site,when)
        self.assertAlmostEqual(transit['altitude_deg'],40,delta=.04)
        self.assertAlmostEqual(transit['azimuth_deg'],180,delta=.08)
        opposite=target_altaz(100.460618,0,site,when)
        self.assertAlmostEqual(opposite['altitude_deg'],-40,delta=.04)
        self.assertFalse(opposite['above_horizon'])
        from astropy.utils import iers
        self.assertFalse(iers.conf.auto_download)
        from astropy.config.paths import get_cache_dir, get_config_dir
        self.assertTrue(Path(get_cache_dir()).is_relative_to(PROJECT/'runtime'))
        self.assertTrue(Path(get_config_dir()).is_relative_to(PROJECT/'runtime'))
    def test_location_and_time_validation(self):
        for args in ((91,0),(0,181),(float('nan'),0),(0,0,20000)):
            with self.assertRaises(ValueError):location_values(*args)
        with self.assertRaises(ValueError):target_altaz(0,0,location_values(0,0),datetime(2026,1,1))
    def test_pointing_window_connects_without_camera_and_hides_stale_arrows(self):
        import tkinter as tk
        from tkinter import ttk
        from engine import Controller
        from pointing_dialog import show_pointing
        class FakeLink:
            stale=False;closed=False
            def __init__(self,*args,**kwargs):self.info={'model':'TEST-A26','installation_id':'fake'}
            @staticmethod
            def devices(*args):return [{'model':'TEST-A26','device':'TEST-USB','transport':'USB'}]
            def install(self):pass
            def connect(self,location):return self.info
            def set_location(self,location):pass
            def sample(self):return {'foreground':True,'fresh':not FakeLink.stale,'age_ms':20,'accuracy':3,'back_azimuth_true_deg':100,'back_altitude_deg':30,'pitch_deg':0,'roll_deg':0}
            def close(self):FakeLink.closed=True
        def descendants(widget):
            for child in widget.winfo_children():yield child;yield from descendants(child)
        with tempfile.TemporaryDirectory() as temporary:
            runtime=Path(temporary);controller=Controller(runtime)
            (runtime/'pointing.json').write_text(json.dumps({'location':location_values(50,0),'target':'Polaris / Nordstjernen','device':'TEST-USB'}))
            root=tk.Tk();root.withdraw()
            try:
                def spin(condition):
                    deadline=time.monotonic()+4
                    while time.monotonic()<deadline:
                        root.update()
                        if condition():return
                        time.sleep(.02)
                    self.fail('GUI did not update')
                with patch('pointing_dialog.PointingLink',FakeLink),patch('pointing_dialog.target_altaz',return_value={**self.target(110,40),'utc':'2026-11-29T12:00:00+00:00'}) as calculate:
                    popup=show_pointing(root,controller);popup.withdraw()
                    connect=next(w for w in descendants(popup) if isinstance(w,ttk.Button) and w.cget('text')=='Forbind sensorer')
                    spin(lambda:str(connect.cget('state'))=='normal')
                    connect.invoke()
                    def texts():return [str(w.cget('text')) if not str(w.cget('textvariable')) else str(root.getvar(w.cget('textvariable'))) for w in descendants(popup) if isinstance(w,ttk.Label)]
                    spin(lambda:any('Højre 10.0' in v for v in texts()))
                    self.assertTrue(any('Op 10.0' in v for v in texts()))
                    self.assertEqual(controller.snapshot().get('sent',0),0)
                    calculate.side_effect=RuntimeError('simulated sky calculation error')
                    spin(lambda:any('målretningen kunne ikke beregnes' in v for v in texts()))
                    self.assertTrue(any('Pitch 0.0' in v for v in texts()))
                    self.assertFalse(FakeLink.closed)
                    status=json.loads((runtime/'pointing-status.json').read_text())
                    self.assertTrue(status['connected']);self.assertIn('simulated',status['target_error'])
                    calculate.side_effect=None
                    spin(lambda:any('Højre 10.0' in v for v in texts()))
                    FakeLink.stale=True
                    spin(lambda:any('aktuelle sensordata' in v for v in texts()))
                    self.assertFalse(any('Højre 10.0' in v for v in texts()))
                    popup.destroy();root.update();time.sleep(.5)
                    self.assertTrue(FakeLink.closed)
            finally:root.destroy();gc.collect()

if __name__=='__main__':unittest.main()
