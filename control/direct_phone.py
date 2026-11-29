"""Direct Camera2 connection over an authorized ADB USB or Wi-Fi/TLS link."""
import hashlib,http.client,ipaddress,json,math,os,re,shutil,subprocess,time,uuid
from pathlib import Path

PACKAGE='org.fromheretostars.camera'
PROJECT=Path(__file__).resolve().parents[1]
FLAGS=getattr(subprocess,'CREATE_NO_WINDOW',0)

def atomic_json(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);temporary=path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value,indent=2),encoding='utf-8');os.replace(temporary,path)

def endpoint(host,port):
    address=ipaddress.ip_address(host.strip())
    if address.version!=4 or not address.is_private or address.is_loopback or address.is_unspecified:
        raise ValueError('Brug telefonens lokale IPv4-adresse på samme Wi-Fi')
    if type(port) is not int or not 1<=port<=65535:raise ValueError('Port skal være 1–65535')
    return f'{address}:{port}'

def wifi_services(output):
    connect=[];pairing={}
    for line in output.splitlines():
        fields=line.split()
        if len(fields)<3 or fields[1] not in ('_adb-tls-connect._tcp','_adb-tls-pairing._tcp'):continue
        try:
            host,text=fields[2].rsplit(':',1);port=int(text);endpoint(host,port)
        except (ValueError,TypeError):continue
        if fields[1]=='_adb-tls-connect._tcp':connect.append({'host':host,'connect_port':port,'name':fields[0]})
        else:pairing.setdefault(host,[]).append(port)
    for phone in connect:
        ports=pairing.get(phone['host'],[])
        phone['pairing_port']=ports[0] if len(ports)==1 else None
    return connect

def transport_kind(device):
    if not device:return None
    return 'wifi' if ':' in device or '._adb-tls-connect._tcp' in device else 'usb'


def transport_name(device):
    return {'usb':'USB','wifi':'Wi-Fi'}.get(transport_kind(device),'Ikke valgt')


class AdbClient:
    def __init__(self,path=None,device=None,runner=None,preference=None):
        choices=[Path(path)] if path else []
        choices += [parent/'adb.exe' for parent in PROJECT.parents]
        found=shutil.which('adb.exe') or shutil.which('adb')
        if found:choices.append(Path(found))
        self.path=next((p for p in choices if p.is_file()),None)
        if self.path is None:raise RuntimeError('adb.exe mangler. Vælg adb.exe fra scrcpy-mappen')
        if preference not in (None,'auto','usb','wifi'):raise ValueError('Ukendt forbindelsesvalg')
        self.preference=preference
        self.device=device or '';self.runner=runner or subprocess.run
    def run(self,*args,device=False,timeout=25,input=None):
        command=[str(self.path)]
        if device:
            if not self.device or not re.fullmatch(r'[A-Za-z0-9_.:\-]{1,160}',self.device):raise ValueError('Vælg en gyldig, godkendt S10e-forbindelse')
            command+=['-s',self.device]
        result=self.runner(command+list(args),input=input,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=timeout,creationflags=FLAGS)
        if result.returncode:raise RuntimeError((result.stderr or result.stdout).strip()[-500:] or 'ADB-forbindelsen fejlede')
        return result.stdout.strip()
    def devices(self):
        rows=[]
        for line in self.run('devices','-l').splitlines()[1:]:
            fields=line.split()
            if len(fields)>=2:rows.append({'device':fields[0],'state':fields[1]})
        return rows
    def select(self):
        rows=self.devices()
        available=[row['device'] for row in rows if row['state']=='device']
        if self.preference is not None:return self._select_transport(rows,available)
        if self.device:
            if self.device not in available:raise RuntimeError('Den valgte S10e er ikke forbundet eller godkendt. Vælg USB eller forbind igen via Wi-Fi')
            self.verify_model();return self.device
        matching=[]
        for candidate in available:
            self.device=candidate
            model=self.run('shell','getprop','ro.product.model',device=True)
            if model.startswith('SM-G970'):matching.append(candidate)
        if len(matching)!=1:
            self.device='';raise RuntimeError('Forbind præcis én godkendt Galaxy S10e, eller vælg dens adresse')
        self.device=matching[0];return self.device
    def _matching(self,candidates):
        matches=[]
        for candidate in candidates:
            self.device=candidate
            if self.run('shell','getprop','ro.product.model',device=True).startswith('SM-G970'):matches.append(candidate)
        return matches
    def _select_transport(self,rows,available):
        saved=self.device
        if saved and transport_kind(saved)=='usb' and self.preference=='usb':
            if saved not in available:raise RuntimeError('Den valgte USB-mobil er ikke tilsluttet og godkendt. Vælg en mobil igen; en anden bruges ikke automatisk')
            self.device=saved;self.verify_model();return self.device
        if saved and transport_kind(saved)=='wifi' and self.preference=='wifi' and saved not in available:
            raise RuntimeError('Den valgte Wi-Fi-mobil er ikke forbundet. Forbind den igen eller vælg en mobil fra listen')
        if self.preference in ('auto','usb'):
            matches=self._matching([d for d in available if transport_kind(d)=='usb'])
            if len(matches)>1:raise RuntimeError('Flere S10e er tilsluttet via USB. Tilslut præcis én til denne optagekø')
            if matches:
                self.device=matches[0];return self.device
            if self.preference=='usb':
                self.device=saved
                pending=any(transport_kind(r['device'])=='usb' and r['state']=='unauthorized' for r in rows)
                raise RuntimeError('Godkend USB-fejlfinding på S10e' if pending else 'Ingen godkendt S10e via USB. Kontrollér datakabel og USB-fejlfinding. Wi-Fi vælges ikke automatisk i USB-tilstand')
        network=[d for d in available if transport_kind(d)=='wifi']
        if saved in network:
            self.device=saved;self.verify_model();return self.device
        matches=self._matching(network);phones={}
        for candidate in matches:
            self.device=candidate
            identity=self.run('shell','getprop','ro.serialno',device=True).strip()
            key=identity if identity and identity.lower() not in ('unknown','null') else candidate
            phones.setdefault(key,candidate)
        if len(phones)!=1:
            self.device=saved
            raise RuntimeError('Ingen entydig S10e-forbindelse. Vælg USB eller forbind den ønskede telefon via Wi-Fi')
        self.device=next(iter(phones.values()));return self.device
    def verify_model(self):
        model=self.run('shell','getprop','ro.product.model',device=True)
        if not model.startswith('SM-G970'):raise RuntimeError('Den valgte enhed er '+model+'; AstroCam forventer S10e')
        return model
    def pair(self,host,pairing_port,code,connect_port):
        pair_address=endpoint(host,pairing_port);address=endpoint(host,connect_port)
        if not isinstance(code,str) or not re.fullmatch(r'\d{6}',code.strip()):raise ValueError('Parringskoden skal have seks cifre')
        # Keep the one-time code out of process arguments and persisted settings.
        output=self.run('pair',pair_address,input=code.strip()+'\n',timeout=30)
        if 'successfully paired' not in output.lower():raise RuntimeError('Parring mislykkedes. Åbn en ny parringskode på S10e')
        return self.connect(host,connect_port)
    def connect(self,host,port):
        address=endpoint(host,port);output=self.run('connect',address,timeout=20)
        if 'connected to' not in output.lower():raise RuntimeError('S10e er ikke parret, eller forbindelsesporten er ændret. Brug Par og forbind med koden fra telefonen. '+output)
        self.device=address;self.select();return self.device
    def open_app(self):
        self.select();output=self.run('shell','am','start','-n',PACKAGE+'/.MainActivity',device=True)
        if 'Error' in output:raise RuntimeError('Kamera-appen er ikke installeret. Brug Installer kamera-app')
    def install(self,apk=None):
        self.select();path=Path(apk) if apk else PROJECT/'android/build/FromHereToStars.apk'
        if not path.is_file():raise RuntimeError('Kamera-appens APK mangler; byg android/Build.ps1 først')
        checksum_path=Path(str(path)+'.sha256')
        if not checksum_path.is_file():raise RuntimeError('APK-kontrolsum mangler')
        with path.open('rb') as stream:actual=hashlib.file_digest(stream,'sha256').hexdigest()
        if actual!=checksum_path.read_text().split()[0]:raise RuntimeError('APK-kontrolsummen stemmer ikke')
        output=self.run('install','-r',str(path),device=True,timeout=90)
        if 'Success' not in output:raise RuntimeError('Installation fejlede: '+output)
        self.open_app();return {'device':self.device,'apk_sha256':actual,'message':'Kamera-appen er installeret og åbnet. Tillad kamera på S10e.'}

class PhoneHTTP:
    def __init__(self,port,token,timeout=10):
        if type(port) is not int or not 1<=port<=65535:raise ValueError('Ugyldig lokal port')
        self.port=port;self.token=token;self.timeout=timeout
    def request(self,path,body=None):
        if not path.startswith('/v1/'):raise ValueError('Ugyldigt kamera-endpoint')
        connection=http.client.HTTPConnection('127.0.0.1',self.port,timeout=self.timeout)
        try:
            data=None if body is None else json.dumps(body,allow_nan=False).encode()
            # A capture POST is intentionally sent once, with no automatic retry.
            connection.request('GET' if body is None else 'POST',path,body=data,headers={'Authorization':'Bearer '+self.token,'Content-Type':'application/json'})
            response=connection.getresponse();result=json.loads(response.read(1024*1024))
            if response.status>=400:raise RuntimeError(result.get('error','Kamera-API fejlede'))
            return result
        finally:connection.close()
    def download(self,path,destination,expected):
        # Retrying an immutable file GET is safe; capture POSTs are never retried.
        for attempt in range(3):
            try:return self._download_once(path,destination,expected)
            except (OSError,http.client.IncompleteRead,http.client.RemoteDisconnected):
                if attempt==2:raise
                time.sleep(.25*(attempt+1))

    def _download_once(self,path,destination,expected):
        destination=Path(destination);destination.parent.mkdir(parents=True,exist_ok=True)
        temporary=destination.with_suffix(destination.suffix+'.partial')
        if type(expected.get('bytes')) is not int or not 0<expected['bytes']<=128*1024*1024:raise ValueError('Ugyldig billedstørrelse')
        if not re.fullmatch(r'[0-9a-f]{64}',expected.get('sha256','')):raise ValueError('Ugyldig kontrolsum fra kamera')
        connection=http.client.HTTPConnection('127.0.0.1',self.port,timeout=30);digest=hashlib.sha256();count=0
        try:
            connection.request('GET',path,headers={'Authorization':'Bearer '+self.token})
            response=connection.getresponse()
            if response.status!=200 or response.getheader('Content-Length')!=str(expected['bytes']):raise RuntimeError('Telefonen returnerede ikke den forventede billedfil')
            with temporary.open('wb') as out:
                while block:=response.read(128*1024):
                    count+=len(block)
                    if count>expected['bytes']:raise RuntimeError('Billedfilen er større end lovet')
                    out.write(block);digest.update(block)
            if count!=expected['bytes'] or digest.hexdigest()!=expected['sha256']:raise RuntimeError('Billedoverførslen er ufuldstændig eller har forkert SHA-256')
            with temporary.open('rb') as stream:
                if hashlib.file_digest(stream,'sha256').hexdigest()!=expected['sha256']:raise RuntimeError('Den lokale kontrolsum stemmer ikke')
            os.replace(temporary,destination)
            return {'file':destination.name,'bytes':count,'sha256':digest.hexdigest()}
        finally:
            connection.close()
            if temporary.exists():temporary.unlink()
    def preview(self):
        connection=http.client.HTTPConnection('127.0.0.1',self.port,timeout=5)
        try:
            connection.request('GET','/v1/preview',headers={'Authorization':'Bearer '+self.token})
            response=connection.getresponse();data=response.read(4*1024*1024+1)
            if response.status!=200 or len(data)>4*1024*1024 or not data.startswith(b'\xff\xd8'):raise RuntimeError('Livebillede er ikke klar')
            return data
        finally:connection.close()

class DirectPhone:
    direct=True
    def __init__(self,runtime,profile,transport=None,adb=None):
        self.runtime=Path(runtime);self.profile=profile;self.http=transport;self.adb=adb
        self.info=None;self.job_id=None;self.last_capture=None;self.expected_settings=None
    def preflight(self,require_camera=True):
        if self.http is None:
            if self.adb is None:self.adb=AdbClient(self.profile.get('adb_path'),self.profile.get('direct_device'),preference=self.profile.get('connection_transport','auto'))
            self.adb.open_app()
            connection=None;last_error=None
            for _ in range(16):
                try:
                    connection=json.loads(self.adb.run('shell','run-as',PACKAGE,'cat','files/connection.json',device=True))
                    break
                except Exception as exc:last_error=exc;time.sleep(.25)
            if connection is None:raise RuntimeError('Åbn kamera-appen på S10e; forbindelsesdata mangler') from last_error
            if connection.get('protocol')!=1 or connection.get('port')!=8787 or not re.fullmatch(r'[A-Za-z0-9_-]{40,64}',connection.get('token','')):raise RuntimeError('Uventet kamera-protokol')
            saved_path=self.runtime/'direct-phone.json'
            saved=json.loads(saved_path.read_text()) if saved_path.is_file() else {}
            forwards=self.adb.run('forward','--list').splitlines()
            expected=f'{self.adb.device} tcp:{saved.get("port")} tcp:8787'
            forward=str(saved['port']) if expected in [' '.join(line.split()) for line in forwards] else self.adb.run('forward','tcp:0','tcp:8787',device=True)
            self.http=PhoneHTTP(int(forward),connection['token'])
            atomic_json(self.runtime/'direct-phone.json',{'device':self.adb.device,'port':int(forward),'token':connection['token'],'installation_id':connection['installation_id']})
        self.info=self.http.request('/v1/info')
        if self.info.get('protocol')!=1 or not self.info.get('model','').startswith('SM-G970'):raise RuntimeError('Forbindelsen er ikke den forventede S10e-kamera-app')
        state=self.http.request('/v1/status')
        for _ in range(20):
            if state.get('camera_ready') or 'permission' in state.get('state','').lower():break
            time.sleep(.25);state=self.http.request('/v1/status')
        if require_camera and not state.get('camera_ready'):
            raise RuntimeError('Tillad kamera på S10e og hold kamera-appen åben. Telefonen melder: '+state.get('state','Ikke klar'))
        return {'camera':'S10e direkte Camera2','device':self.adb.device if self.adb else 'test','transport':transport_kind(self.adb.device) if self.adb else None,'capabilities':self.info,'metadata':state.get('metadata',{})}
    def configure_capture(self,params):
        if self.info is None:self.preflight()
        settings={'iso':self.profile.get('direct_iso',800),'exposure_ns':round(params['exposure_seconds']*1e9)}
        aperture=self.profile.get('direct_aperture')
        if aperture is None and self.info.get('apertures'):aperture=min(self.info['apertures'])
        if aperture is not None:settings['aperture']=aperture
        if not self.info.get('raw_supported'):raise RuntimeError('S10e-kameraet tilbyder ikke RAW gennem Camera2')
        if not self.info.get('manual_sensor'):raise RuntimeError('Manuel eksponering er ikke tilgængelig gennem Camera2')
        if not self.info['iso_min']<=settings['iso']<=self.info['iso_max']:raise ValueError('ISO ligger uden for Camera2-intervallet')
        if not self.info['exposure_min_ns']<=settings['exposure_ns']<=self.info['exposure_max_ns']:
            raise ValueError(f'Camera2 tillader {self.info["exposure_min_ns"]/1e9:g}–{self.info["exposure_max_ns"]/1e9:g} sek. Ret lukkertiden i appen')
        reply=self.http.request('/v1/settings',settings);self.expected_settings=settings
        deadline=time.monotonic()+10
        while time.monotonic()<deadline:
            state=self.http.request('/v1/status');metadata=state.get('metadata',{})
            actual_iso=metadata.get('iso')
            if state.get('applied_revision')==reply['revision'] and type(actual_iso) in (int,float) and math.isclose(actual_iso,settings['iso'],rel_tol=.01) and metadata.get('lens_state') in (0,None):return
            time.sleep(.25)
        raise RuntimeError('Kameraet har endnu ikke bekræftet de ønskede indstillinger. Ingen udløser sendt')
    def trigger(self,request_id=None,purpose='science'):
        self.job_id=request_id or str(uuid.uuid4())
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,96}',self.job_id):raise ValueError('Ugyldigt optage-id')
        self.last_capture=None
        if purpose not in ('science','focus'):raise ValueError('Ugyldigt optageformål')
        result=self.http.request('/v1/capture',{'request_id':self.job_id,'purpose':purpose})
        if result.get('id')!=self.job_id:raise RuntimeError('Telefonen bekræftede et andet optage-id')
    def wait_complete(self,exposure,cancelled):
        deadline=time.monotonic()+max(40,exposure*2+30)
        while time.monotonic()<deadline:
            result=self.http.request('/v1/captures/'+self.job_id)
            if result.get('id')!=self.job_id:raise RuntimeError('Forkert optageresultat')
            if result.get('status')=='complete':
                metadata=result.get('metadata',{})
                if self.expected_settings:
                    if not math.isclose(metadata.get('iso',0),self.expected_settings['iso'],rel_tol=.01) or not math.isclose(metadata.get('exposure_ns',0),self.expected_settings['exposure_ns'],rel_tol=.01):raise RuntimeError('Telefonens faktiske ISO/lukkertid afviger fra den ønskede indstilling; RAW-filerne er bevaret på telefonen')
                self.last_capture=result;return
            if result.get('status') in ('error','interrupted'):raise RuntimeError(result.get('error','Optagelsen fejlede'))
            # Stop never resends a shutter or abandons a photo already exposing.
            time.sleep(.25)
        raise RuntimeError('Ingen sikker bekræftelse på optagelsen. Udløseren gentages ikke. Optage-id: '+self.job_id)
    def download_capture(self,destination):
        result=self.last_capture
        if not result or result.get('status')!='complete':raise RuntimeError('Ingen afsluttet optagelse at hente')
        files=result.get('files',[])
        if len(files)!=2 or {f.get('name') for f in files}!={'image.jpg','image.dng'}:raise RuntimeError('JPEG/RAW-manifestet er ufuldstændigt')
        records=[];paths={}
        for entry in sorted(files,key=lambda row:row['name']!='image.jpg'):
            suffix=Path(entry['name']).suffix;path=Path(destination)/(self.job_id+suffix)
            record=self.http.download('/v1/captures/'+self.job_id+'/files/'+entry['name'],path,entry)
            records.append(record);paths[suffix]=path
        return {'jpeg':paths['.jpg'],'raw':paths['.dng'],'files':records,'metadata':result.get('metadata',{}),'capture_id':self.job_id}

class DirectFocus:
    def __init__(self,phone,folder,cancelled=None):self.phone=phone;self.cancelled=cancelled
    def check(self,restore=False):
        if not restore and self.cancelled is not None and self.cancelled.is_set():raise InterruptedError('Fokustest stoppet')
    def read(self,restore=False):
        self.check(restore)
        if self.phone.info is None:self.phone.preflight()
        if not self.phone.info.get('manual_focus'):raise RuntimeError('Camera2 tilbyder ikke manuel fokus på dette kamera')
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            self.check(restore);state=self.phone.http.request('/v1/status');value=state.get('metadata',{}).get('focus_diopters')
            if type(value) in (int,float) and math.isfinite(value) and state.get('applied_revision')==state.get('revision',state.get('applied_revision')) and state.get('metadata',{}).get('lens_state') in (0,None):return float(value)
            time.sleep(.25)
        raise RuntimeError('Kameraet leverer endnu ingen stabil, faktisk fokusværdi')
    def close(self,restore=False):pass
    def set(self,value,restore=False):
        self.check(restore)
        if self.phone.info is None:self.phone.preflight()
        if not 0<=value<=self.phone.info.get('focus_max_diopters',0):raise ValueError('Fokus ligger uden for Camera2-intervallet')
        request=self.phone.http.request('/v1/settings',{'focus_diopters':value});revision=request['revision']
        deadline=time.monotonic()+12;stable=0;actual=None
        while time.monotonic()<deadline:
            self.check(restore);state=self.phone.http.request('/v1/status');metadata=state.get('metadata',{});actual=metadata.get('focus_diopters')
            if state.get('applied_revision')==revision and type(actual) in (int,float) and math.isclose(actual,value,rel_tol=.01,abs_tol=.01) and metadata.get('lens_state') in (0,None):
                stable+=1
                if stable>=2:return float(actual)
            else:stable=0
            time.sleep(.3)
        raise RuntimeError('Kameraet bekræftede ikke den nye fokusværdi. Ingen optagelse startet')
