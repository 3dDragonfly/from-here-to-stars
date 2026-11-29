"""Shared controller for the desktop UI and authenticated local API."""
from copy import deepcopy
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid


def atomic_json(path, value):
    path = Path(path)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding='utf-8')
    os.replace(temporary, path)


def camera_files(folder):
    files = {}
    for path in Path(folder).iterdir():
        if path.is_file() and path.suffix.lower() in ('.jpg', '.jpeg', '.dng'):
            files.setdefault(path.stem.casefold(), {})[path.suffix.lower()] = path
    return files


def copy_verified(source, destination):
    source, destination = Path(source), Path(destination)
    before = source.stat()
    digest = hashlib.sha256()
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, suffix='.partial', delete=False) as out:
            temporary = Path(out.name)
            with source.open('rb') as inp:
                while block := inp.read(1024*1024):
                    out.write(block)
                    digest.update(block)
        after = source.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise RuntimeError('Kildefilen ændrede sig under overførslen')
        if temporary.stat().st_size != before.st_size:
            raise RuntimeError('Overførslen er ufuldstændig')
        with temporary.open('rb') as inp:
            if hashlib.file_digest(inp, 'sha256').digest() != digest.digest():
                raise RuntimeError('Checksum stemmer ikke')
        # These are new per-job directories, never another session's originals.
        os.replace(temporary, destination)
        return {'file':destination.name, 'bytes':before.st_size, 'sha256':digest.hexdigest()}
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


class Controller:
    def __init__(self, runtime, camera_factory=None, focus_factory=None):
        self.runtime = Path(runtime).resolve()
        self.runtime.mkdir(parents=True, exist_ok=True)
        self.profile_path = self.runtime/'profile.json'
        self.profile = {'camera_dir':'',
                        'count':10, 'exposure_seconds':10, 'pause_seconds':.5,
                        'download_raw':True,'connection_mode':'phone_link','direct_device':'','adb_path':'',
                        'direct_iso':800,'direct_aperture':None,'connection_transport':'auto'}
        if self.profile_path.exists():
            self.profile.update(json.loads(self.profile_path.read_text(encoding='utf-8')))
        if self.profile['connection_mode']=='phone_link' and not self.profile['camera_dir']:
            candidates=list((Path.home()/'CrossDevice').glob('*S10e*/storage/DCIM/Camera'))
            if len(candidates)==1:self.profile['camera_dir']=str(candidates[0])
        self.lock = threading.RLock()
        self.cancelled = threading.Event()
        self.focus_factory = focus_factory
        self.focus_summary_path = self.runtime/'last-focus.json'
        self.focus_summary = json.loads(self.focus_summary_path.read_text(encoding='utf-8')) if self.focus_summary_path.exists() else None
        self.camera_factory = camera_factory
        self.child = None
        self.last_capture = None
        self.requests_path = self.runtime/'requests.json'
        self.jobs = json.loads(self.requests_path.read_text(encoding='utf-8')) if self.requests_path.exists() else {}
        self.state = {'busy':False, 'stage':'idle', 'message':'Klar', 'job_id':None,
                      'requested':0, 'sent':0, 'captured':0, 'downloaded_jpeg':0,
                      'downloaded_raw':0, 'preview_count':0, 'errors':[], 'events':[]}
        latest = self.runtime/'last-session.json'
        if latest.exists():
            previous = Path(json.loads(latest.read_text(encoding='utf-8'))['session'])/'session.json'
            if previous.is_file():
                self.state.update(json.loads(previous.read_text(encoding='utf-8')))
                if self.state['busy']:
                    self.state.update(busy=False,stage='interrupted',
                                      message='Forrige opgave blev afbrudt. Ingen billeder genoptages automatisk.')
        if self.state.get('connection_mode','phone_link')!=self.profile['connection_mode']:
            previous_preview=self.state.get('preview_path')
            self.state={'busy':False,'stage':'idle','message':('S10e via Wi-Fi klar. Kontrollér forbindelsen.' if self.profile.get('direct_device') else 'Direkte Wi-Fi valgt. Åbn Forbindelse … for at parre S10e.'),'job_id':None,
                        'requested':0,'sent':0,'captured':0,'downloaded_jpeg':0,'downloaded_raw':0,'preview_count':0,'errors':[],'events':[],
                        'connection_mode':self.profile['connection_mode']}
            if previous_preview:self.state['preview_path']=previous_preview
        for metadata in sorted((self.runtime/'sessions').glob('*/session.json'),reverse=True)[:100]:
            try:
                saved=json.loads(metadata.read_text(encoding='utf-8'))
                if saved.get('captured',0)>0 and saved.get('downloaded_raw',0)>0:
                    self.last_capture=metadata.parent
                    break
            except (OSError,ValueError):
                continue

    def snapshot(self):
        with self.lock:
            result = deepcopy(self.state)
            result['profile'] = deepcopy(self.profile)
            result['focus_summary'] = deepcopy(self.focus_summary) if self.focus_summary and self.focus_summary.get('connection_mode','phone_link')==self.profile['connection_mode'] else None
            result['last_capture_session'] = str(self.last_capture) if self.last_capture else None
            if result.get('started_monotonic'):
                result['elapsed_seconds'] = round(time.monotonic()-result['started_monotonic'],1)
            result.pop('started_monotonic',None)
            return result

    def update(self, **values):
        with self.lock:
            self.state.update(values)
            if 'message' in values:
                self.state['events'] = (self.state['events'] + [
                    {'time':datetime.now().astimezone().isoformat(timespec='seconds'),
                     'message':values['message']}])[-50:]
            session = self.state.get('session')
            if session:
                atomic_json(Path(session)/'session.json', self.snapshot())
                atomic_json(self.runtime/'last-session.json',{'session':session})

    def configure(self, values):
        allowed = {'camera_dir','count','exposure_seconds','pause_seconds','download_raw','connection_mode','direct_device','adb_path','direct_iso','direct_aperture','connection_transport'}
        if set(values)-allowed:
            raise ValueError('Ukendt profilindstilling')
        with self.lock:
            if self.state['busy']:
                raise RuntimeError('Vent til den aktive opgave er færdig')
            self.profile.update(self.validate({**self.profile, **values}))
            atomic_json(self.profile_path, self.profile)
        return self.snapshot()

    @staticmethod
    def validate(p):
        if not isinstance(p.get('camera_dir'),str):
            raise ValueError('Kameramappen skal være en sti')
        if type(p.get('count')) is not int or not 1 <= p['count'] <= 1000:
            raise ValueError('Antal skal være et heltal fra 1 til 1000')
        for key, low, high in [('exposure_seconds',.1,300),('pause_seconds',0,30)]:
            if type(p.get(key)) not in (int,float) or not low <= p[key] <= high:
                raise ValueError(f'Ugyldig {key}')
        if type(p.get('download_raw')) is not bool:
            raise ValueError('download_raw skal være sand eller falsk')
        if p.get('connection_mode','phone_link') not in ('phone_link','direct','samsung_adb'):raise ValueError('Ukendt forbindelsestype')
        if p.get('connection_transport','auto') not in ('auto','usb','wifi'):raise ValueError('Ukendt forbindelsesvalg')
        if type(p.get('direct_iso',800)) is not int or not 25<=p.get('direct_iso',800)<=12800:raise ValueError('ISO skal være 25–12800')
        aperture=p.get('direct_aperture')
        if aperture is not None and (type(aperture) not in (int,float) or not math.isfinite(aperture) or not .5<=aperture<=16):raise ValueError('Ugyldig blænde')
        for key in ('direct_device','adb_path'):
            if not isinstance(p.get(key,''),str):raise ValueError('Ugyldig forbindelsesindstilling')
        return p

    def camera(self):
        if self.camera_factory:
            return self.camera_factory()
        if self.profile['connection_mode']=='samsung_adb':
            from samsung_adb import SamsungAdb
            return SamsungAdb(self.runtime,self.profile)
        if self.profile['connection_mode']=='direct':
            from direct_phone import DirectPhone
            return DirectPhone(self.runtime,self.profile)
        from phone_link import PhoneLink
        return PhoneLink()

    def warm_source(self, source):
        files = camera_files(source)
        jpeg = [p for pair in files.values() for ext,p in pair.items() if ext in ('.jpg','.jpeg')]
        if jpeg:
            self.update(message='Kontrollerer læseadgang til telefonens billeder…')
            try:
                with max(jpeg,key=lambda p:p.name).open('rb') as stream:
                    if stream.read(2) != b'\xff\xd8':
                        raise OSError('JPEG-filen kunne ikke læses korrekt')
            except OSError as exc:
                raise RuntimeError('Telefonens filadgang fejler. Brug Reparer Windows-filadgang og kontrollér forbindelsen igen.') from exc
        return files

    def submit(self, action, params=None, request_id=None):
        params = params or {}
        if action not in ('connect','capture','import','preview','raw','repair','focus_read','focus_set','focus_test','direct_pair','direct_connect','direct_install','direct_open','direct_usb','direct_select'):
            raise ValueError('Ukendt handling')
        if action.startswith('focus_'):
            allowed={'focus'} if action=='focus_set' else ({'values','frames'} if action=='focus_test' else set())
            if set(params)-allowed:raise ValueError('Ukendte fokusparametre')
            def focus_value(value):
                maximum=100 if self.profile['connection_mode']=='direct' else 1
                if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=maximum:
                    raise ValueError('Fokus ligger uden for intervallet')
                if self.profile['connection_mode']!='direct' and abs(value*10-round(value*10))>1e-7:
                    raise ValueError('Telefonlink-fokus skal have én decimal')
            if action=='focus_set':focus_value(params.get('focus'))
            if action=='focus_test':
                values=params.get('values',[0,.1,.2] if self.profile['connection_mode']=='direct' else [.7,.8,.9]);frames=params.get('frames',1)
                if not isinstance(values,list) or not 2<=len(values)<=11:raise ValueError('Vælg 2–11 fokusværdier')
                for value in values:focus_value(value)
                if len(set(values))!=len(values):raise ValueError('Fokusværdier må ikke gentages')
                if type(frames) is not int or not 1<=frames<=3:raise ValueError('Vælg 1–3 billeder pr. fokusværdi')
                params={**params,'values':values,'frames':frames}
        key = request_id or str(uuid.uuid4())
        signature = json.dumps([action, params],sort_keys=True)
        if action=='direct_pair':signature=hashlib.sha256(signature.encode()).hexdigest()
        with self.lock:
            if key in self.jobs:
                if self.jobs[key]['signature'] != signature:
                    raise ValueError('Samme request_id blev brugt med andre parametre')
                return {'job_id':key, 'already_submitted':True}
            if self.state['busy']:
                raise RuntimeError('En opgave er allerede i gang')
            if action == 'capture':
                unknown = set(params)-{'count','exposure_seconds','pause_seconds','download_raw'}
                if unknown:
                    raise ValueError('Ukendte optageparametre')
                params = self.validate({**self.profile,**params})
            self.cancelled.clear()
            previous_preview=self.state.get('preview_path')
            self.state = {'connection_mode':self.profile['connection_mode'],'busy':True,'stage':action,'action':action,'message':'Starter…','job_id':key,
                          'requested':params.get('count',0),'sent':0,'captured':0,
                          'downloaded_jpeg':0,'downloaded_raw':0,'preview_count':0,
                          'errors':[],'events':[],'started_monotonic':time.monotonic()}
            if (action.startswith(('focus_','direct_')) or action=='connect') and previous_preview:self.state['preview_path']=previous_preview
            self.jobs[key] = {'signature':signature}
            while len(self.jobs)>256:
                self.jobs.pop(next(iter(self.jobs)))
            atomic_json(self.requests_path,self.jobs)
            threading.Thread(target=self._run,args=(action,params),daemon=True).start()
        return {'job_id':key,'already_submitted':False}

    def stop(self):
        with self.lock:
            if self.state['busy']:
                self.cancelled.set()
                if self.child and self.child.poll() is None:
                    self.child.terminate()
                self.update(message='Stopper efter det igangværende billede / den igangværende overførsel')
        return self.snapshot()

    def new_session(self):
        folder = self.runtime/'sessions'/(datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:6])
        (folder/'Originals').mkdir(parents=True)
        self.update(session=str(folder), preview_path=str(folder/'preview.jpg'))
        return folder

    def _run(self, action, params):
        try:
            if action == 'connect':
                camera = self.camera()
                info = camera.preflight()
                if getattr(camera,'direct',False):
                    capabilities=info['capabilities'];
                    if capabilities.get('protocol')==1:atomic_json(self.runtime/'direct-capabilities.json',capabilities)
                    self.update(connection=info,message='Forbundet: '+info['camera'])
                else:
                    path = Path(self.profile['camera_dir'])
                    if not path.is_dir():raise RuntimeError('Vælg S10e-kameramappen under indstillinger')
                    files = self.warm_source(path)
                    self.update(connection=info, known_photo_pairs=len(files), message='Telefonlink og kameramappe fundet')
            elif action == 'repair':
                from phone_link import repair_file_provider
                repair_file_provider()
                self.update(message='Windows-filudbyderen er genstartet. Prøv forbindelsen igen.')
            elif action == 'capture':
                self._capture(params)
            elif action == 'import':
                self._import(params)
            elif action == 'preview':
                self._preview(params)
            elif action == 'raw':
                self._raw(params)
            elif action.startswith('focus_'):
                self._focus(action,params)
            elif action.startswith('direct_'):
                self._direct_setup(action,params)
            self.update(stage='stopped' if self.cancelled.is_set() else
                        ('complete_with_errors' if self.state['errors'] else 'complete'),
                        message='Stoppet' if self.cancelled.is_set() else
                        ('Færdig med bemærkninger – se hændelser' if self.state['errors'] else self.state.get('focus_message','Færdig')))
        except Exception as exc:
            self.update(stage='error',message=str(exc),errors=self.state['errors']+[str(exc)])
        finally:
            elapsed=time.monotonic()-self.state.get('started_monotonic',time.monotonic())
            self.update(busy=False,started_monotonic=None,elapsed_seconds=round(elapsed,1))

    def _download_worker(self, tasks, folder, raw):
        from preview import PreviewStack
        preview = PreviewStack(folder/'preview.jpg')
        while True:
            task = tasks.get()
            if task is None:
                return
            stem, pair, source_folder = task
            # JPEG first gives a preview while the much larger RAW is transferred.
            for extension in ('.jpg','.dng') if raw else ('.jpg',):
                path = pair.get(extension) or (pair.get('.jpeg') if extension == '.jpg' else None)
                if path is None and extension == '.dng':
                    deadline = time.monotonic()+15
                    while time.monotonic() < deadline:
                        path = camera_files(source_folder).get(stem,{}).get('.dng')
                        if path:
                            break
                        time.sleep(.3)
                if path is None:
                    with self.lock:
                        self.update(errors=self.state['errors']+[f'Mangler {stem}{extension}'])
                    continue
                try:
                    record = copy_verified(path,folder/'Originals'/path.name)
                    with self.lock:
                        field = 'downloaded_jpeg' if extension == '.jpg' else 'downloaded_raw'
                        records = self.state.get('files',[]) + [record]
                        self.update(**{field:self.state[field]+1},files=records)
                    if extension == '.jpg':
                        try:
                            info = preview.add(folder/'Originals'/path.name)
                            self.update(preview_count=info['accepted'],preview_info=info,
                                        message=f'Hurtig visning: {info["accepted"]} billeder')
                        except Exception as exc:
                            with self.lock:
                                self.update(message=f'Forhåndsvisning sprang et billede over: {exc}',
                                            errors=self.state['errors']+[f'Visning {path.name}: {exc}'])
                except Exception as exc:
                    with self.lock:
                        self.update(errors=self.state['errors']+[f'{path.name}: {exc}'],
                                    message='Filoverførsel fejlede. Originalen er stadig på telefonen.')

    def _download_guard(self, tasks, folder, raw):
        try:
            self._download_worker(tasks,folder,raw)
        except Exception as exc:
            with self.lock:
                self.update(errors=self.state['errors']+[f'Overførselsarbejder: {exc}'])

    def _capture(self, params):
        from preview import PreviewStack  # Fail before taking photos if dependencies are missing.
        direct_camera=self.camera()
        if getattr(direct_camera,'direct',False):
            return self._capture_direct(params,direct_camera)
        if not params['camera_dir'] or not Path(params['camera_dir']).is_dir():
            raise ValueError('Vælg en eksisterende S10e-kameramappe')
        camera = self.camera()
        self.update(message='Finder kamera og kontrollerer Pro…')
        self.update(connection=camera.preflight())
        source = Path(params['camera_dir'])
        baseline = set(self.warm_source(source))
        folder = self.new_session()
        self.last_capture = folder
        tasks = queue.Queue()
        downloader = threading.Thread(target=self._download_guard,args=(tasks,folder,params['download_raw']),daemon=True)
        downloader.start()
        try:
            for index in range(params['count']):
                if self.cancelled.is_set():
                    break
                self.update(stage='capturing',message=f'Optager {index+1}/{params["count"]}')
                # Persist intent before interacting with the phone. A failed or
                # uncertain trigger is never automatically resent.
                self.update(pending_shutter=index+1)
                camera.trigger()
                self.update(sent=index+1,pending_shutter=None)
                camera.wait_complete(params['exposure_seconds'],self.cancelled)
                deadline = time.monotonic()+15
                while True:
                    files = camera_files(source)
                    new = [stem for stem,pair in files.items() if stem not in baseline and
                           ('.jpg' in pair or '.jpeg' in pair)]
                    if len(new) > 1:
                        raise RuntimeError('Flere nye billeder dukkede op samtidigt. Serien stoppes uden at gætte.')
                    if new:
                        stem = new[0]
                        baseline.add(stem)
                        tasks.put((stem,files[stem],source))
                        self.update(captured=index+1,last_capture=stem)
                        break
                    if time.monotonic() > deadline:
                        raise RuntimeError('Intet nyt JPEG fundet. Udløseren gentages ikke.')
                    time.sleep(.3)
                self.cancelled.wait(params['pause_seconds'])
        finally:
            self.update(stage='transferring',message='Afslutter de igangværende overførsler…')
            tasks.put(None)
            downloader.join()

    def _import(self, params):
        direct_camera=self.camera()
        if getattr(direct_camera,'direct',False):return self._import_direct(params,direct_camera)
        from preview import PreviewStack
        if not self.profile['camera_dir'] or not Path(self.profile['camera_dir']).is_dir():
            raise ValueError('Vælg en eksisterende S10e-kameramappe')
        source = Path(self.profile['camera_dir'])
        pairs = camera_files(source)
        names = params.get('stems')
        if names is None:
            count = params.get('count',10)
            if type(count) is not int or not 1 <= count <= 1000:
                raise ValueError('Ugyldigt antal')
            names = sorted(stem for stem,p in pairs.items() if '.jpg' in p or '.jpeg' in p)[-count:]
        if not isinstance(names,list) or not 1 <= len(names) <= 1000:
            raise ValueError('Vælg mellem 1 og 1000 optagelser')
        if any(not isinstance(s,str) or Path(s).name != s or s not in pairs for s in names):
            raise ValueError('En eller flere optagelser findes ikke i kameramappen')
        if len(set(names)) != len(names):
            raise ValueError('En optagelse må kun vælges én gang')
        folder = self.new_session()
        self.last_capture = folder
        self.update(requested=len(names),captured=len(names),stage='transferring')
        tasks = queue.Queue()
        for name in names:
            tasks.put((name,pairs[name],source))
        tasks.put(None)
        self._download_guard(tasks,folder,True)

    def _preview(self, params):
        from preview import PreviewStack
        source = Path(params['input']).resolve(strict=True)
        files = sorted(p for p in source.iterdir() if p.suffix.lower() in ('.jpg','.jpeg'))
        if not files:
            raise ValueError('Mappen indeholder ingen JPEG-billeder')
        folder = self.new_session()
        preview = PreviewStack(folder/'preview.jpg')
        self.update(requested=len(files),input=str(source))
        for index,path in enumerate(files):
            if self.cancelled.is_set():
                break
            try:
                info = preview.add(path)
                self.update(preview_count=info['accepted'],preview_info=info,
                            message=f'Hurtig visning {index+1}/{len(files)}')
            except Exception as exc:
                self.update(errors=self.state['errors']+[f'{path.name}: {exc}'])

    def _raw(self, params):
        requested=params.get('input')
        if not requested and self.last_capture:
            requested=str(self.last_capture/'Originals')
        if not requested:
            raise ValueError('Optag eller hent en lokal serie først')
        source = Path(requested)
        if any(part.casefold()=='crossdevice' for part in source.parts):
            raise ValueError('Hent først den ønskede serie lokalt. Fuld RAW-stack må ikke køre direkte på hele telefonens kameramappe.')
        source = source.resolve(strict=True)
        if any(part.casefold()=='crossdevice' for part in source.parts):
            raise ValueError('Vælg en lokal kopi af serien, ikke en genvej til telefonmappen')
        count=sum(p.is_file() and p.suffix.lower()=='.dng' for p in source.iterdir())
        if count<3:
            raise ValueError('Der skal være mindst 3 lokale DNG-filer i serien')
        previous_preview=(self.last_capture/'preview.jpg') if self.last_capture else None
        folder = self.new_session()
        output = folder/'RAW-stack'
        script = Path(__file__).resolve().parents[1]/'AstroCam-Stack'/'astrocam_stack.py'
        self.update(stage='stacking',requested=count,input=str(source),raw_output=str(output),
                    message='Beregner fuld RAW-stack…',raw_progress=0.)
        if previous_preview and previous_preview.is_file():
            self.update(preview_path=str(previous_preview))
        last_line=None
        with (folder/'raw-stack.log').open('w',encoding='utf-8') as log:
            with self.lock:
                self.child = subprocess.Popen([sys.executable,'-u',str(script),'--input',str(source),'--output',str(output)],
                    stdout=log,stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            while self.child.poll() is None:
                try:
                    with (folder/'raw-stack.log').open('rb') as reader:
                        reader.seek(max(0,reader.seek(0,2)-8192))
                        lines=reader.read().decode('utf-8',errors='replace').splitlines()
                    line=lines[-1] if lines else ''
                    if line and line!=last_line:
                        progress=self.state.get('raw_progress',0.)
                        for expression,base,scale in [
                                (r'Kvalitetskontrol (\d+)/(\d+)',0,.15),
                                (r'Praecis justering (\d+)/(\d+)',.15,.35),
                                (r'Kombinerer begge metoder: (\d+)/(\d+)',.5,.4)]:
                            match=re.search(expression,line)
                            if match:
                                progress=base+scale*int(match[1])/max(1,int(match[2]))
                        self.update(message='RAW: '+line[:180],raw_progress=progress)
                        last_line=line
                except OSError:
                    pass
                if self.cancelled.wait(.5):
                    self.child.terminate()
                    self.child.wait()
                    return
            if self.cancelled.is_set():
                self.child = None
                return
            if self.child.returncode:
                raise RuntimeError('RAW-stack fejlede. Se raw-stack.log i resultatmappen.')
        self.child = None
        details=json.loads((output/'comparison-report.json').read_text(encoding='utf-8'))
        self.update(preview_path=str(output/'AstroCam-v04-preview.jpg'),message='Fuld RAW-stack færdig',
                    raw_progress=1.,stacked_raw=details['same_frame_count'])

    def _save_focus_summary(self, folder, report):
        report={**report,'session':str(folder),'connection_mode':self.profile['connection_mode']}
        if self.profile['connection_mode']=='direct' and report.get('method'):
            report['method']=report['method'].replace('Telefonens fokusværdi har én decimal.','Fokus læses fra kameraets Camera2-resultatmetadata.')
        with self.lock:
            self.focus_summary=report
            atomic_json(folder/'focus-results.json',report)
            atomic_json(self.focus_summary_path,report)
        self.update(focus_results=report)

    def _focus(self, action, params):
        from focus_control import FocusControl
        folder=self.runtime/'focus-tests'/(datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:6])
        folder.mkdir(parents=True)
        self.update(session=str(folder),stage=action,message='Aflæser fokus på telefonen…')
        camera=self.camera()
        if getattr(camera,'direct',False) and not getattr(camera,'samsung_pro',False):
            from direct_phone import DirectFocus
            focus=DirectFocus(camera,folder,self.cancelled)
        else:
            if getattr(camera,'samsung_pro',False):camera.preflight()
            focus=self.focus_factory(camera,folder,self.cancelled) if self.focus_factory else FocusControl(camera,folder,self.cancelled)
        original=focus.read()
        self.update(focus_current=original,focus_original=original)
        if action=='focus_read':
            focus.close()
            self.update(focus_message=f'Telefonens fokus: {original:g}')
            return
        if action=='focus_set':
            try:
                value=focus.set(params['focus'])
                self.update(focus_current=value,focus_message=f'Fokus indstillet og bekræftet: {value:g}')
            except BaseException:
                focus.set(original,restore=True)
                self.update(focus_current=original)
                if not self.cancelled.is_set():raise
            return
        from focus_analysis import inspect_raw, summarize
        if getattr(camera,'samsung_pro',False):focus.close()
        values=params['values'];frames=params['frames'];samples=[]
        report={'rows':[],'best_focus':None,'complete':False,'original_focus':original}
        self._save_focus_summary(folder,report)
        self.update(requested=len(values)*frames,focus_steps=len(values),focus_index=0)
        try:
            if getattr(camera,'direct',False):
                camera.configure_capture(self.profile);source=None;baseline=set()
            else:
                source=Path(self.profile['camera_dir'])
                if not source.is_dir():raise ValueError('Vælg S10e-kameramappen før fokustesten')
                baseline=set(self.warm_source(source))
            for index,value in enumerate(values):
                if self.cancelled.is_set():break
                self.update(stage='focus_test',message=f'Indstiller fokus {value:g} ({index+1}/{len(values)})…',focus_index=index)
                actual=focus.set(value)
                self.update(focus_current=actual)
                destination=folder/f'focus-{index+1:02d}-{value:g}'/'Originals'
                destination.mkdir(parents=True)
                for repeat in range(frames):
                    if self.cancelled.is_set():break
                    self.update(message=f'Fokus {value:g}: optager billede {repeat+1}/{frames}',pending_shutter=self.state['sent']+1)
                    if getattr(camera,'direct',False):
                        raw_path,preview=self._direct_photo(camera,destination,folder,value,self.profile['exposure_seconds'])
                    else:
                        camera.trigger()
                        self.update(sent=self.state['sent']+1,pending_shutter=None)
                        camera.wait_complete(self.profile['exposure_seconds'],self.cancelled)
                        # Windows can publish a photo well after exposure ends.
                        # Wait for this one intent; an uncertain shutter is never resent.
                        deadline=time.monotonic()+75
                        while True:
                            files=camera_files(source)
                            new=[stem for stem,pair in files.items() if stem not in baseline and ('.jpg' in pair or '.jpeg' in pair)]
                            if len(new)>1:raise RuntimeError('Flere nye billeder: fokustesten stoppes uden at gætte')
                            if new:break
                            if time.monotonic()>deadline:raise RuntimeError('Intet nyt billede fra telefonen; udløseren gentages ikke')
                            time.sleep(.3)
                        stem=new[0];baseline.add(stem);pair=files[stem]
                        self.update(captured=self.state['captured']+1,message=f'Fokus {value:g}: henter JPEG og RAW…')
                        jpeg=pair.get('.jpg') or pair.get('.jpeg')
                        record=copy_verified(jpeg,destination/jpeg.name)
                        self.update(downloaded_jpeg=self.state['downloaded_jpeg']+1,
                            files=self.state.get('files',[])+[{**record,'focus':value,'relative_path':str((destination/jpeg.name).relative_to(folder))}])
                        from PIL import Image, ImageOps
                        preview=destination.parent/'preview.jpg'
                        with Image.open(destination/jpeg.name) as im:
                            im=ImageOps.exif_transpose(im).convert('RGB');im.thumbnail((1280,1280));im.save(preview,quality=93)
                        self.update(preview_path=str(preview))
                        deadline=time.monotonic()+30
                        while '.dng' not in pair and time.monotonic()<deadline:
                            time.sleep(.3);pair=camera_files(source).get(stem,{})
                        if '.dng' not in pair:raise RuntimeError('RAW mangler. Aktivér RAW i telefonens Pro-indstillinger')
                        raw=pair['.dng'];record=copy_verified(raw,destination/raw.name)
                        self.update(downloaded_raw=self.state['downloaded_raw']+1,
                            files=self.state.get('files',[])+[{**record,'focus':value,'relative_path':str((destination/raw.name).relative_to(folder))}],
                            message=f'Fokus {value:g}: måler stjerner…')
                        raw_path=destination/raw.name
                    catalog=inspect_raw(raw_path)
                    samples.append({'focus':value,'path':raw_path,'catalog':catalog,'preview_path':str(preview)})
                    report={**summarize(samples),'complete':False,'best_focus':None,'original_focus':original}
                    self._save_focus_summary(folder,report)
                self.update(focus_index=index+1)
        except InterruptedError:
            if not self.cancelled.is_set():raise
        finally:
            self.update(message=f'Gendanner fokus {original:g}…')
            try:
                focus.set(original,restore=True)
                self.update(focus_current=original,focus_restored=True)
            except Exception as exc:
                self.update(focus_current=None,focus_restored=False)
                raise RuntimeError('Fokus kunne ikke gendannes. Kontrollér telefonen: '+str(exc)) from exc
        if self.cancelled.is_set():
            self._save_focus_summary(folder,{**report,'best_focus':None,'complete':False,'cancelled':True,'restored_focus':original})
            return
        report={**summarize(samples),'complete':True,'original_focus':original,'restored_focus':original}
        self._save_focus_summary(folder,report)
        best=report['best_focus']
        if best is not None:
            best_sample=next(sample for sample in samples if sample['focus']==best)
            self.update(preview_path=best_sample['preview_path'])
        self.update(focus_message=report['message']+f' · oprindeligt fokus {original:g} gendannet')

    def _direct_setup(self,action,params):
        from direct_phone import AdbClient
        adb=AdbClient(self.profile.get('adb_path'),self.profile.get('direct_device'))
        if action=='direct_select':
            if set(params)!={'device'} or not isinstance(params['device'],str) or not params['device'] or len(params['device'])>256:raise ValueError('Vælg en mobil fra listen')
            adb=AdbClient(self.profile.get('adb_path'),params['device'])
            selected=adb.select();model=adb.verify_model()
            from direct_phone import transport_kind
            transport=transport_kind(selected)
            with self.lock:
                self.profile.update(connection_mode='direct' if self.profile['connection_mode']=='direct' else 'samsung_adb',direct_device=selected,connection_transport=transport)
                atomic_json(self.profile_path,self.profile)
            self.update(connection={'device':selected,'model':model,'transport':transport},message='Kameramobil valgt: '+model+'. Kameraet er ikke åbnet.')
        elif action=='direct_usb':
            if params:raise ValueError('Ukendte USB-parametre')
            self.update(message='Finder godkendt S10e via USB…')
            adb=AdbClient(self.profile.get('adb_path'),preference='usb')
            device=adb.select()
            with self.lock:
                self.profile.update(connection_mode='direct' if self.profile['connection_mode']=='direct' else 'samsung_adb',direct_device=device,connection_transport='usb')
                atomic_json(self.profile_path,self.profile)
            self.update(connection={'device':device,'transport':'usb'},focus_message='S10e fundet via USB. Ingen parring eller Wi-Fi nødvendig')
        elif action in ('direct_pair','direct_connect'):

            allowed={'host','connect_port'}|({'pairing_port','pairing_code'} if action=='direct_pair' else set())
            if set(params)!=allowed:raise ValueError('Ufuldstændige forbindelsesoplysninger')
            self.update(message='Parrer S10e via Wi-Fi…' if action=='direct_pair' else 'Forbinder til S10e via Wi-Fi…')
            device=adb.pair(params['host'],params['pairing_port'],params['pairing_code'],params['connect_port']) if action=='direct_pair' else adb.connect(params['host'],params['connect_port'])
            with self.lock:
                self.profile.update(connection_mode='samsung_adb' if self.profile['connection_mode']=='samsung_adb' else 'direct',direct_device=device,connection_transport='wifi')
                atomic_json(self.profile_path,self.profile)
            self.update(connection={'device':device,'transport':'wifi'},focus_message='S10e er forbundet via Wi-Fi. Åbn det valgte kamera som næste trin.')
        elif action=='direct_install':
            if params:raise ValueError('Ukendte installationsparametre')
            self.update(message='Installerer og åbner kamera-appen på S10e…')
            adb=AdbClient(self.profile.get('adb_path'),self.profile.get('direct_device'),preference=self.profile.get('connection_transport','auto'))
            result=adb.install()
            with self.lock:
                self.profile.update(connection_mode='samsung_adb' if self.profile['connection_mode']=='samsung_adb' else 'direct',direct_device=adb.device)
                atomic_json(self.profile_path,self.profile)
            self.update(focus_message=result['message'])
        elif action=='direct_open':
            if params:raise ValueError('Ukendte åbn-parametre')
            if self.profile['connection_mode']=='samsung_adb':
                info=self.camera().preflight();self.update(connection=info,focus_message='Samsung Pro er åbnet på S10e via '+('USB' if info.get('transport')=='usb' else 'Wi-Fi'))
            else:
                adb=AdbClient(self.profile.get('adb_path'),self.profile.get('direct_device'),preference=self.profile.get('connection_transport','auto'))
                adb.open_app();self.update(focus_message='Kamera-appen er åbnet på S10e. Tillad kamera, og kontrollér forbindelsen.')

    def _direct_photo(self,camera,destination,folder,value,exposure):
        request_id=str(uuid.uuid4())
        self.update(pending_shutter={'index':self.state['sent']+1,'request_id':request_id})
        camera.trigger(request_id=request_id,purpose='science' if value is None else 'focus')
        self.update(sent=self.state['sent']+1,pending_shutter=None)
        camera.wait_complete(exposure,self.cancelled)
        self.update(captured=self.state['captured']+1,message='Henter JPEG + RAW direkte fra S10e…')
        result=camera.download_capture(destination)
        records=[{**record,'focus':value,'relative_path':str((destination/record['file']).relative_to(folder)),'capture_id':result['capture_id']} for record in result['files']]
        self.update(downloaded_jpeg=self.state['downloaded_jpeg']+1,downloaded_raw=self.state['downloaded_raw']+1,
            files=self.state.get('files',[])+records,camera_metadata=result['metadata'])
        from PIL import Image,ImageOps
        preview=destination.parent/'preview.jpg'
        with Image.open(result['jpeg']) as im:
            im=ImageOps.exif_transpose(im).convert('RGB');im.thumbnail((1280,1280));im.save(preview,quality=93)
        self.update(preview_path=str(preview))
        return result['raw'],preview

    def _capture_direct(self,params,camera):
        from preview import PreviewStack
        self.update(message='Forbinder direkte til S10e-kameraet…')
        if not params['download_raw']:raise ValueError('Direkte optagelse bruger JPEG + RAW; aktivér RAW-overførsel')
        info=camera.preflight();camera.configure_capture(params)
        if info['capabilities'].get('protocol')==1:atomic_json(self.runtime/'direct-capabilities.json',info['capabilities'])
        self.update(connection=info)
        folder=self.new_session();self.last_capture=folder
        preview=PreviewStack(folder/'preview.jpg')
        for index in range(params['count']):
            if self.cancelled.is_set():break
            self.update(stage='capturing',message=f'Optager direkte {index+1}/{params["count"]}')
            raw,_=self._direct_photo(camera,folder/'Originals',folder,None,params['exposure_seconds'])
            jpeg=raw.with_suffix('.jpg')
            try:
                result=preview.add(jpeg)
                self.update(preview_count=result['accepted'],preview_path=str(folder/'preview.jpg'))
            except Exception as exc:
                self.update(errors=self.state['errors']+['Hurtig visning: '+str(exc)])
            self.cancelled.wait(params['pause_seconds'])

    def _import_direct(self,params,camera):
        from preview import PreviewStack
        if set(params)-{'count'}:raise ValueError('Direkte import bruger antal, ikke Windows-filnavne')
        count=params.get('count',10)
        if type(count) is not int or not 1<=count<=128:raise ValueError('Vælg 1–128 optagelser')
        camera.preflight(require_camera=False)
        jobs=camera.recent_captures(count) if hasattr(camera,'recent_captures') else camera.http.request('/v1/captures').get('captures',[])
        jobs=[job for job in jobs if job.get('status')=='complete' and job.get('purpose','science')=='science'][-count:]
        if not jobs:raise RuntimeError('Kamera-appen har endnu ingen afsluttede optagelser')
        folder=self.new_session();self.last_capture=folder;stack=PreviewStack(folder/'preview.jpg')
        self.update(requested=len(jobs),stage='transferring')
        for job in jobs:
            if self.cancelled.is_set():break
            camera.job_id=job['id'];camera.last_capture=job
            result=camera.download_capture(folder/'Originals')
            self.update(captured=self.state['captured']+1,downloaded_jpeg=self.state['downloaded_jpeg']+1,downloaded_raw=self.state['downloaded_raw']+1,
                files=self.state.get('files',[])+[{**record,'capture_id':job['id']} for record in result['files']],camera_metadata=result['metadata'])
            try:
                preview=stack.add(result['jpeg']);self.update(preview_count=preview['accepted'],preview_path=str(folder/'preview.jpg'))
            except Exception as exc:self.update(errors=self.state['errors']+['Hurtig visning: '+str(exc)])
