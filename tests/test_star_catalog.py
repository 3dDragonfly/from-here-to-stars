import gc,hashlib,json,sqlite3,sys,tempfile,time,unittest
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
from unittest.mock import patch
PROJECT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(PROJECT/'control'));sys.path.insert(0,str(PROJECT/'AstroCam-Stack/lib'))
from star_catalog import StarCatalog,CATALOG_PATH
from pointing import target_altaz,location_values

class CatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.catalog=StarCatalog()
    def test_bundled_database_integrity_provenance_and_coordinates(self):
        manifest=json.loads(CATALOG_PATH.with_suffix('.json').read_text())
        self.assertEqual(hashlib.sha256(CATALOG_PATH.read_bytes()).hexdigest(),manifest['database_sha256'])
        self.assertEqual(self.catalog.info['license'],'CC BY-SA 4.0')
        with closing(self.catalog.connect()) as db:
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
            self.assertEqual(db.execute('SELECT count(*) FROM objects').fetchone()[0],119626)
            self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE id LIKE 'hyg:%'").fetchone()[0],119625)
            self.assertEqual(db.execute('SELECT count(*) FROM objects WHERE ra_deg<0 OR ra_deg>=360 OR dec_deg < -90 OR dec_deg>90').fetchone()[0],0)
        self.assertIsNone(self.catalog.get('hyg:0'))
    def test_names_aliases_and_exact_identifiers(self):
        polaris=self.catalog.search('Nordstjernen')[0]
        for name in ('Polaris','HIP11767','hip 11767'):
            self.assertEqual(self.catalog.search(name)[0]['id'],polaris['id'])
        self.assertEqual(len(self.catalog.search('HIP1')),1)
        self.assertIn('HIP 1',self.catalog.search('HIP1')[0]['label'])
        self.assertEqual(self.catalog.search('HD 48915')[0]['name'],'Sirius')
        self.assertEqual(self.catalog.search('Gl699')[0]['name'],"Barnard's Star")
        self.assertTrue(self.catalog.search('GJ1293'))
        self.assertEqual(self.catalog.search('NGC224')[0]['id'],'m31')
        self.assertEqual(self.catalog.search('M 31')[0]['id'],'m31')
    def test_ra_hours_have_been_converted_to_degrees(self):
        sirius=self.catalog.search('Sirius')[0]
        self.assertAlmostEqual(sirius['ra_deg'],101.28715,delta=.002)
        self.assertAlmostEqual(sirius['dec_deg'],-16.7161,delta=.002)
        self.assertGreater(self.catalog.search('Polaris')[0]['dec_deg'],89)
    def test_constellation_and_magnitude_filter(self):
        rows=self.catalog.search(constellation='Dra',max_magnitude=5)
        self.assertGreater(len(rows),10)
        self.assertTrue(all(r['constellation']=='Dra' and r['magnitude']<=5 for r in rows))
        self.assertEqual(len(self.catalog.constellations),88)
        self.assertEqual(self.catalog.search('this star does not exist 9999999'),[])
        for options in ({'limit':1000},{'max_magnitude':float('nan')},{'constellation':'xxx'}):
            with self.assertRaises(ValueError):self.catalog.search(**options)
    def test_catalogue_connection_is_read_only_and_missing_file_does_not_download(self):
        with closing(self.catalog.connect()) as db:
            with self.assertRaises(sqlite3.OperationalError):db.execute("DELETE FROM objects WHERE id='m31'")
        with tempfile.TemporaryDirectory() as temporary:
            missing=Path(temporary)/'missing.sqlite3'
            with patch('socket.socket.connect',side_effect=AssertionError('Network must not be used')):
                with self.assertRaises(RuntimeError):StarCatalog(missing)
            self.assertFalse(missing.exists())
    def test_offline_search_and_current_sky_calculation_with_network_blocked(self):
        with patch('socket.socket.connect',side_effect=AssertionError('Network must not be used')),patch('socket.getaddrinfo',side_effect=AssertionError('DNS must not be used')):
            row=StarCatalog().search('Nordstjernen')[0]
            position=target_altaz(row['ra_deg'],row['dec_deg'],location_values(50,0),datetime(2026,11,29,12,tzinfo=timezone.utc))
        self.assertTrue(position['above_horizon'])
        self.assertAlmostEqual(position['altitude_deg'],50,delta=1)
    def test_real_gui_selects_saves_and_restores_catalogue_target_without_camera(self):
        import tkinter as tk
        from tkinter import ttk
        from engine import Controller
        from pointing_dialog import show_pointing
        class NoPhone:
            @staticmethod
            def devices(*args):return []
        def descendants(widget):
            for child in widget.winfo_children():yield child;yield from descendants(child)
        def button(window,label):return next(w for w in descendants(window) if isinstance(w,ttk.Button) and w.cget('text')==label)
        root=tk.Tk();root.withdraw()
        def spin(condition):
            deadline=time.monotonic()+4
            while time.monotonic()<deadline:
                root.update()
                if condition():return
                time.sleep(.02)
            self.fail('GUI did not update')
        try:
            with tempfile.TemporaryDirectory() as temporary,patch('pointing_dialog.PointingLink',NoPhone),patch('socket.socket.connect',side_effect=AssertionError('Network must not be used')):
                runtime=Path(temporary);controller=Controller(runtime)
                (runtime/'pointing.json').write_text(json.dumps({'location':location_values(50,0),'target':'Polaris / Nordstjernen'}))
                popup=show_pointing(root,controller);popup.withdraw()
                spin(lambda:str(button(popup,'Brug sted og mål').cget('state'))=='normal')
                button(popup,'Katalog …').invoke();root.update()
                browser=next(w for w in descendants(popup) if isinstance(w,tk.Toplevel) and w.title().startswith('Lokalt stjernekatalog'))
                browser.geometry('880x600');root.update()
                use_button=button(browser,'Brug valgt mål')
                self.assertTrue(use_button.winfo_ismapped())
                self.assertLessEqual(use_button.winfo_rooty()+use_button.winfo_height(),browser.winfo_rooty()+browser.winfo_height())
                browser.withdraw()
                entry=next(w for w in descendants(browser) if isinstance(w,ttk.Entry));entry.insert(0,'Nordstjernen')
                tree=next(w for w in descendants(browser) if isinstance(w,ttk.Treeview))
                spin(lambda:len(tree.get_children())==1 and 'Polaris' in str(tree.item(tree.get_children()[0],'values')))
                button(browser,'Brug valgt mål').invoke();root.update();button(popup,'Brug sted og mål').invoke()
                saved=json.loads((runtime/'pointing.json').read_text());polaris=self.catalog.search('Polaris')[0]
                self.assertEqual(saved['catalog_id'],polaris['id']);self.assertEqual(saved['ra_deg'],polaris['ra_deg'])
                self.assertFalse(controller.snapshot()['busy'])
                popup.destroy();root.update();time.sleep(.5)
                restored=show_pointing(root,controller);restored.withdraw();root.update()
                choices=[w.get() for w in descendants(restored) if isinstance(w,ttk.Combobox)]
                self.assertIn(polaris['label'],choices)
                restored.destroy();root.update();time.sleep(.5)
        finally:root.destroy();gc.collect()

if __name__=='__main__':unittest.main()
