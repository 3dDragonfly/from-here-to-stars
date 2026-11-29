"""Samsung Pro control and verified image transfer over authorized ADB/Wi-Fi."""
import hashlib,io,json,math,os,re,subprocess,time,uuid
from pathlib import Path
from types import SimpleNamespace
import xml.etree.ElementTree as ET
from PIL import Image
import cv2
from direct_phone import AdbClient,FLAGS,atomic_json,transport_kind,transport_name
from phone_link import PhoneLink

class SamsungAdb:
    direct=True
    samsung_pro=True
    def __init__(self,runtime,profile,adb=None):
        self.runtime=Path(runtime);self.profile=profile;self.adb=adb or AdbClient(profile.get('adb_path'),profile.get('direct_device'),preference=profile.get('connection_transport','auto'))
        self.detector=object.__new__(PhoneLink);self.detector.template=cv2.imread(str(Path(__file__).parent/'assets/pro-mode.png'),0)
        self.verified=False;self._size=None;self.expected=None;self.job_id=None;self.last_capture=None;self.before=set()
        self.journal=self.runtime/'samsung-shutters';self.journal.mkdir(parents=True,exist_ok=True)
    def discover(self):
        if not self.verified:self.adb.select();self.verified=True
        return self.adb.device
    def focus(self):
        self.discover();windows=self.adb.run('shell','dumpsys','window',device=True)
        current=next((line for line in windows.splitlines() if 'mCurrentFocus=' in line),'')
        if 'com.sec.android.app.camera' not in current:raise RuntimeError('Hold Samsung Kamera åbent i Pro på S10e')
    def screenshot(self):
        self.focus();result=subprocess.run([str(self.adb.path),'-s',self.adb.device,'exec-out','screencap','-p'],capture_output=True,timeout=12,creationflags=FLAGS)
        if result.returncode or not result.stdout.startswith(b'\x89PNG'):raise RuntimeError('Kunne ikke læse Samsung-kamerabilledet')
        image=Image.open(io.BytesIO(result.stdout)).convert('RGB');self._size=image.size
        return image,SimpleNamespace(left=0,top=0,right=image.width,bottom=image.height)
    def controls(self,image):return self.detector.controls(image)
    def ready(self,bring_forward=False):
        if bring_forward:self.focus()
        control=self.controls(self.screenshot()[0])
        return control if control and control['pro'] else None
    def reopen_closed_app(self):return False
    def tap(self,x,y):
        self.focus()
        if self._size and not(0<=x<self._size[0] and 0<=y<self._size[1]):raise RuntimeError('Kamerakontrol uden for billedet')
        self.adb.run('shell','input','tap',str(int(x)),str(int(y)),device=True)
    def swipe(self,x,y,end_x,end_y):
        self.focus();self.adb.run('shell','input','swipe',*[str(int(v)) for v in (x,y,end_x,end_y)],'1500',device=True)
    def _ui(self):
        self.adb.run('shell','uiautomator','dump','/data/local/tmp/astrocam-camera.xml',device=True,timeout=15)
        return ET.fromstring(self.adb.run('shell','cat','/data/local/tmp/astrocam-camera.xml',device=True))
    @staticmethod
    def settings_from_ui(root):
        mode=next((node.get('content-desc') for node in root.iter('node') if node.get('resource-id','').endswith('/shooting_mode_list')),None)
        if mode not in ('Pro, Mode','Pro, Tilstand'):raise RuntimeError('Vælg Pro i Samsung Kamera på S10e')
        values={}
        for node in root.iter('node'):
            if not node.get('resource-id','').endswith('/pro_main_item_button'):continue
            name=node.get('content-desc','');bounds=list(map(int,re.findall(r'\d+',node.get('bounds',''))))
            candidates=[]
            if len(bounds)==4:
                left,top,right,bottom=bounds
                for item in root.iter('node'):
                    if not item.get('resource-id','').endswith('/pro_main_item_text'):continue
                    box=list(map(int,re.findall(r'\d+',item.get('bounds',''))))
                    if len(box)==4 and left<=(box[0]+box[2])/2<=right and top<=(box[1]+box[3])/2<=bottom:candidates.append(item.get('text',''))
            if len(candidates)==1:values[name]=candidates[0]
        try:
            iso=int(values['ISO']);text=values['SPEED'].replace(',','.').replace('s','').replace('"','').strip()
            exposure=float(text.split('/')[0])/float(text.split('/')[1]) if '/' in text else float(text)
        except (KeyError,ValueError):raise RuntimeError('Indstil ISO og lukkertid manuelt i Samsung Pro')
        aperture_text=next((n.get('text','') for n in root.iter('node') if n.get('resource-id','').endswith(('/aperture_indicator','/pro_main_item_sub_text')) and n.get('text','').upper().startswith('F')),'')
        aperture=float(aperture_text.upper().replace('F','').replace(',','.').strip()) if aperture_text else None
        return {'iso':iso,'exposure_seconds':exposure,'aperture':aperture,'focus_mode':values.get('FOCUS')}
    def preflight(self,require_camera=True):
        self.discover()
        try:self.focus()
        except RuntimeError:
            result=self.adb.run('shell','am','start','-n','com.sec.android.app.camera/.Camera','--activity-single-top',device=True)
            if 'Error' in result:raise RuntimeError('Samsung Kamera kunne ikke åbnes')
            time.sleep(1)
        ui=self._ui()
        if any(node.get('resource-id','').endswith('/focus_slider') for node in ui.iter('node')):
            self.focus();self.adb.run('shell','input','keyevent','4',device=True);time.sleep(.3);ui=self._ui()
        settings=self.settings_from_ui(ui)
        if not self.ready():raise RuntimeError('Pro-udløseren kunne ikke genkendes på S10e')
        return {'camera':'Samsung Pro via '+transport_name(self.adb.device),'device':self.adb.device,'transport':transport_kind(self.adb.device),'capabilities':{'protocol':'samsung_pro','current_settings':settings}}
    def read_focus_value(self):
        root=self._ui();sliders=[node for node in root.iter('node') if node.get('resource-id','').endswith('/focus_slider')]
        if len(sliders)!=1:raise RuntimeError('Telefonens fokusværdi er ikke tilgængelig')
        match=re.match(r'\s*((?:0|1)(?:[.,]\d+)?)',sliders[0].get('content-desc',''))
        if not match:raise RuntimeError('Telefonens fokusværdi kunne ikke læses')
        value=float(match.group(1).replace(',','.'))
        if not 0<=value<=1:raise RuntimeError('Telefonen rapporterede en ugyldig fokusværdi')
        return value

    def configure_capture(self,params):
        settings=self.settings_from_ui(self._ui())
        if settings['iso']!=self.profile.get('direct_iso',800) or not math.isclose(settings['exposure_seconds'],params['exposure_seconds'],rel_tol=.01):
            raise RuntimeError(f'Samsung Pro viser ISO {settings["iso"]} og {settings["exposure_seconds"]:g} s. Indstil de ønskede værdier på telefonen, eller match felterne i pc-appen')
        aperture=self.profile.get('direct_aperture')
        if aperture is not None and (settings['aperture'] is None or not math.isclose(settings['aperture'],aperture,abs_tol=.02)):raise RuntimeError('Indstil den valgte blænde i Samsung Pro')
        self.expected=settings
    def _files(self):
        names=self.adb.run('shell','ls','-1','/sdcard/DCIM/Camera',device=True).splitlines()
        return {name.strip() for name in names if re.fullmatch(r'[A-Za-z0-9_.-]{1,160}\.(?:jpg|dng)',name.strip(),re.I)}
    def trigger(self,request_id=None,purpose='science'):
        self.job_id=request_id or str(uuid.uuid4())
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,96}',self.job_id):raise ValueError('Ugyldigt optage-id')
        journal=self.journal/(self.job_id+'.json')
        if journal.exists():raise RuntimeError('Optage-id er allerede registreret. En usikker udløser gentages ikke')
        controls=self.ready(bring_forward=True)
        if not controls:raise RuntimeError('Samsung Pro er ikke klar; ingen udløser sendt')
        self.before=self._files();self.last_capture=None
        atomic_json(journal,{'id':self.job_id,'status':'intent','purpose':purpose,'before':sorted(self.before),'device':self.adb.device})
        self.tap(*controls['shutter_xy'])
    def wait_complete(self,exposure,cancelled):
        deadline=time.monotonic()+max(40,exposure*2+30);previous=None;stable=0
        while time.monotonic()<deadline:
            new=self._files()-self.before;jpegs=[name for name in new if name.lower().endswith('.jpg')]
            if len(jpegs)>1:raise RuntimeError('Flere nye billeder dukkede op; serien stoppes uden at gætte')
            if jpegs:
                jpeg=jpegs[0];raw=str(Path(jpeg).with_suffix('.dng'))
                if raw in new:
                    sizes=tuple(int(self.adb.run('shell','stat','-c','%s','/sdcard/DCIM/Camera/'+name,device=True)) for name in (jpeg,raw))
                    stable=stable+1 if sizes==previous and sizes[0]>1000 and sizes[1]>1000000 else 0;previous=sizes
                    if stable>=1:
                        path=self.journal/(self.job_id+'.json');record=json.loads(path.read_text());record.update(status='complete',jpeg=jpeg,raw=raw);atomic_json(path,record);self.last_capture=record;return
            time.sleep(.35)
        raise RuntimeError('Intet sikkert JPEG+RAW-resultat fra Samsung Pro. Udløseren gentages ikke')
    def _download(self,name,destination):
        remote='/sdcard/DCIM/Camera/'+name;temporary=destination.with_suffix(destination.suffix+'.partial')
        before=self.adb.run('shell','sha256sum',remote,device=True).split()[0]
        try:
            self.adb.run('pull',remote,str(temporary),device=True,timeout=60)
            after=self.adb.run('shell','sha256sum',remote,device=True).split()[0]
            with temporary.open('rb') as stream:local=hashlib.file_digest(stream,'sha256').hexdigest()
            if not re.fullmatch('[0-9a-f]{64}',before) or before!=after or before!=local:raise RuntimeError('Samsung-billedets SHA-256 stemmer ikke')
            size=temporary.stat().st_size;os.replace(temporary,destination)
            return {'file':destination.name,'bytes':size,'sha256':local}
        finally:
            if temporary.exists():temporary.unlink()
    def download_capture(self,destination):
        if not self.last_capture:raise RuntimeError('Ingen afsluttet Samsung-optagelse')
        destination=Path(destination);destination.mkdir(parents=True,exist_ok=True)
        record=self.last_capture;files=[]
        for key in ('jpeg','raw'):files.append(self._download(record[key],destination/record[key]))
        jpeg=destination/record['jpeg'];raw=destination/record['raw']
        with Image.open(jpeg) as im:exif=im.getexif().get_ifd(34665)
        metadata={'iso':int(exif[34855]),'exposure_ns':round(float(exif[33434])*1e9),'aperture':float(exif[33437]),'source':'Samsung Pro JPEG EXIF','focus_diopters':None}
        if self.expected and (metadata['iso']!=self.expected['iso'] or not math.isclose(metadata['exposure_ns']/1e9,self.expected['exposure_seconds'],rel_tol=.01)):raise RuntimeError('Samsung Pro-optagelsens faktiske ISO/lukkertid ændrede sig. De hentede originaler er bevaret')
        return {'jpeg':jpeg,'raw':raw,'files':files,'metadata':metadata,'capture_id':self.job_id}

    def recent_captures(self,count):
        files=self._files();excluded=set()
        for path in self.journal.glob('*.json'):
            record=json.loads(path.read_text())
            if record.get('purpose')=='focus' and record.get('jpeg'):excluded.add(record['jpeg'])
        jpegs=sorted(name for name in files if name.lower().endswith('.jpg') and name not in excluded and str(Path(name).with_suffix('.dng')) in files)[-count:]
        return [{'id':'import-'+Path(name).stem,'status':'complete','purpose':'science','jpeg':name,'raw':str(Path(name).with_suffix('.dng'))} for name in jpegs]
