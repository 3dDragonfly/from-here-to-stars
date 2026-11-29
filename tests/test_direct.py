"""Direct-camera protocol and controller tests without a real phone."""
import hashlib,io,json,subprocess,sys,tempfile,threading,time,unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'control'))
from app import make_server
from engine import Controller
from direct_phone import AdbClient,DirectPhone,DirectFocus,PhoneHTTP,endpoint
from test_control import stars,wait
import numpy as np

class CameraServer:
    def __init__(self):
        self.token='test-camera-token';self.focus=.05;self.revision=1;self.iso=800;self.exposure=10_000_000_000
        self.jobs={};self.shutters=0;self.posts=0;self.fail_post=False
        buffer=io.BytesIO();stars().save(buffer,format='JPEG',quality=98)
        self.files={'image.jpg':buffer.getvalue(),'image.dng':b'II*\x00TEST-RAW'*1000}
        owner=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def send(self,status,value):
                payload=value if isinstance(value,bytes) else json.dumps(value).encode()
                self.send_response(status);self.send_header('Content-Length',str(len(payload)));self.end_headers();self.wfile.write(payload)
            def do_GET(self):self.handle_call(False)
            def do_POST(self):self.handle_call(True)
            def handle_call(self,post):
                if self.headers.get('Authorization')!='Bearer '+owner.token:return self.send(401,{'error':'unauthorized'})
                body=json.loads(self.rfile.read(int(self.headers.get('Content-Length','0'))) or b'{}')
                if self.path=='/v1/info':return self.send(200,{'protocol':1,'model':'SM-G970F','manual_focus':True,'manual_sensor':True,'raw_supported':True,'focus_max_diopters':10,'iso_min':100,'iso_max':6400,'exposure_min_ns':100_000,'exposure_max_ns':30_000_000_000,'apertures':[1.5,2.4]})
                if self.path=='/v1/status':return self.send(200,{'camera_ready':True,'applied_revision':owner.revision,'metadata':{'focus_diopters':owner.focus,'lens_state':0,'iso':owner.iso,'exposure_ns':owner.exposure}})
                if self.path=='/v1/settings' and post:
                    owner.focus=body.get('focus_diopters',owner.focus);owner.iso=body.get('iso',owner.iso);owner.exposure=body.get('exposure_ns',owner.exposure);owner.revision+=1
                    return self.send(200,{'revision':owner.revision})
                if self.path=='/v1/capture' and post:
                    owner.posts+=1;key=body['request_id']
                    if key not in owner.jobs:
                        owner.shutters+=1
                        owner.jobs[key]={'id':key,'purpose':body.get('purpose','science'),'status':'complete','metadata':{'focus_diopters':owner.focus,'iso':owner.iso,'exposure_ns':owner.exposure,'aperture':1.5},'files':[{'name':name,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()} for name,data in owner.files.items()]}
                    if owner.fail_post:self.connection.shutdown(2);self.connection.close();return
                    return self.send(202,owner.jobs[key])
                if self.path=='/v1/captures':return self.send(200,{'captures':list(owner.jobs.values())})
                parts=self.path.split('/')
                if len(parts)==4 and parts[2]=='captures':return self.send(200,owner.jobs[parts[3]])
                if len(parts)==6 and parts[4]=='files':return self.send(200,owner.files[parts[5]])
                return self.send(404,{'error':'not found'})
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=self.server.serve_forever,daemon=True).start()
    def close(self):self.server.shutdown();self.server.server_close()

class DirectTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.server=CameraServer()
        self.transport=PhoneHTTP(self.server.server.server_port,self.server.token)
        self.phone=DirectPhone(self.root,{'direct_iso':800},transport=self.transport)
    def tearDown(self):self.server.close();self.temp.cleanup()
    def test_capture_metadata_transfer_and_checksums(self):
        self.phone.preflight();self.phone.configure_capture({'exposure_seconds':10});self.phone.trigger('one-frame');self.phone.wait_complete(10,threading.Event())
        result=self.phone.download_capture(self.root/'Originals')
        self.assertEqual(result['metadata']['focus_diopters'],.05)
        self.assertEqual(len(result['files']),2)
        for row in result['files']:
            path=self.root/'Originals'/row['file'];self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),row['sha256'])
        self.phone.trigger('one-frame');self.assertEqual(self.server.shutters,1)
    def test_failed_capture_post_is_not_retried(self):
        self.phone.preflight();self.server.fail_post=True
        with self.assertRaises(Exception):self.phone.trigger('uncertain')
        self.assertEqual(self.server.posts,1);self.assertEqual(self.server.shutters,1);self.assertEqual(self.phone.job_id,'uncertain')
    def test_checksum_failure_does_not_publish_partial_file(self):
        data=self.server.files['image.dng'];target=self.root/'bad.dng'
        with self.assertRaises(RuntimeError):self.transport.download('/v1/captures/one/files/image.dng',target,{'bytes':len(data),'sha256':'0'*64})
        self.assertFalse(target.exists());self.assertFalse(target.with_suffix('.dng.partial').exists())
    def test_focus_is_read_from_capture_metadata_without_rounding(self):
        self.phone.preflight();focus=DirectFocus(self.phone,self.root,threading.Event())
        self.assertEqual(focus.read(),.05);self.assertEqual(focus.set(.125),.125);self.assertEqual(self.server.focus,.125);self.assertEqual(self.server.shutters,0)
    def test_focus_reports_small_hardware_quantization_without_claiming_exact_zero(self):
        self.phone.preflight()
        original=self.transport.request
        def quantized(path,body=None):
            result=original(path,body)
            if path=='/v1/status':result['metadata']['focus_diopters']=.0058834795
            return result
        with patch.object(self.transport,'request',side_effect=quantized):
            result=DirectFocus(self.phone,self.root,threading.Event()).set(0)
        self.assertEqual(result,.0058834795)
        self.assertEqual(self.server.shutters,0)

    def test_capture_range_is_checked_before_shutter(self):
        self.phone.preflight()
        with self.assertRaises(ValueError):self.phone.configure_capture({'exposure_seconds':100})
        self.assertEqual(self.server.shutters,0)
    def controller(self):
        c=Controller(self.root/'runtime',camera_factory=lambda:DirectPhone(self.root,dict(c.profile),transport=self.transport))
        c.configure({'connection_mode':'direct','camera_dir':'','count':3,'pause_seconds':0,'exposure_seconds':10})
        return c
    def test_controller_captures_without_crossdevice_or_visual_clicks(self):
        c=self.controller()
        with patch('engine.camera_files',side_effect=AssertionError('CrossDevice must not be read')):
            c.submit('capture',{'count':3});s=wait(c)
        self.assertEqual(s['stage'],'complete',s);self.assertEqual(s['downloaded_raw'],3);self.assertEqual(s['downloaded_jpeg'],3)
        self.assertEqual(s['preview_count'],3);self.assertEqual(self.server.shutters,3);self.assertTrue(c.last_capture.is_relative_to(self.root))
    def test_direct_focus_test_restores_precise_original(self):
        c=self.controller();c.last_capture=self.root/'science'
        points=np.random.default_rng(197).uniform([20,20],[420,270],(30,2))
        def catalog(path):return {'points':points,'hfr':np.full(30,3+80*(self.server.focus-.1)**2),'flux':np.full(30,100.)}
        with patch('focus_analysis.inspect_raw',side_effect=catalog),patch('engine.camera_files',side_effect=AssertionError('CrossDevice must not be read')):
            c.submit('focus_test',{'values':[0,.1,.2]});s=wait(c)
        self.assertEqual(s['stage'],'complete',s);self.assertAlmostEqual(self.server.focus,.05);self.assertEqual(s['focus_summary']['best_focus'],.1)
        self.assertEqual(s['focus_summary']['connection_mode'],'direct');self.assertEqual(c.last_capture,self.root/'science')
    def test_import_direct_recovers_files_without_new_exposures(self):
        self.phone.preflight();self.phone.trigger('existing-shot');self.phone.wait_complete(10,threading.Event())
        self.phone.trigger('focus-shot',purpose='focus');self.phone.wait_complete(10,threading.Event())
        c=self.controller()
        with patch('engine.camera_files',side_effect=AssertionError('CrossDevice must not be read')):
            c.submit('import',{'count':10});s=wait(c)
        self.assertEqual(s['stage'],'complete',s);self.assertEqual(s['downloaded_raw'],1)
        self.assertEqual(self.server.shutters,2);self.assertEqual(s['sent'],0)

    def test_pair_code_is_not_persisted(self):
        c=self.controller()
        with patch.object(c,'_direct_setup'):
            c.submit('direct_pair',{'host':'10.0.0.15','connect_port':1234,'pairing_port':5678,'pairing_code':'123456'});wait(c)
        self.assertNotIn('123456',c.requests_path.read_text())
    def test_old_pro_ruler_result_is_not_applied_to_camera2(self):
        c=self.controller();c.focus_summary={'connection_mode':'phone_link','best_focus':.8,'complete':True}
        self.assertIsNone(c.snapshot()['focus_summary'])
    def test_wifi_discovery_matches_pairing_port_to_same_phone(self):
        from direct_phone import wifi_services
        output='List of discovered mdns services\na _adb-tls-connect._tcp 10.0.0.15:34031\nb _adb-tls-pairing._tcp 10.0.0.15:42345\nc _adb-tls-pairing._tcp 10.0.0.20:11111\n'
        phones=wifi_services(output)
        self.assertEqual(len(phones),1);self.assertEqual(phones[0]['pairing_port'],42345)
        self.assertEqual(phones[0]['connect_port'],34031)
        ambiguous=wifi_services(output+'d _adb-tls-pairing._tcp 10.0.0.15:42346\n')
        self.assertIsNone(ambiguous[0]['pairing_port'])

    def test_wifi_pairing_uses_stdin_and_checks_s10e_identity(self):
        executable=self.root/'adb.exe';executable.write_bytes(b'not executed');calls=[]
        def runner(command,**kw):
            calls.append((command,kw.get('input')))
            if command[1]=='pair':result='Successfully paired to 10.0.0.15'
            elif command[1]=='connect':result='connected to 10.0.0.15:23456'
            elif command[1]=='devices':result='List of devices attached\n10.0.0.15:23456 device\n'
            else:result='SM-G970F'
            return subprocess.CompletedProcess(command,0,result,'')
        adb=AdbClient(executable,runner=runner);self.assertEqual(adb.pair('10.0.0.15',12345,'123456',23456),'10.0.0.15:23456')
        self.assertFalse(any('123456' in arg for command,_ in calls for arg in command));self.assertEqual(calls[0][1],'123456\n')
        for host,port in [('8.8.8.8',1),('127.0.0.1',2),('10.0.0.15',True),('10.0.0.15',0)]:
            with self.assertRaises(ValueError):endpoint(host,port)

if __name__=='__main__':unittest.main(verbosity=2)
