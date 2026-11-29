"""Offline target coordinates and a camera-independent orientation connection."""
from datetime import datetime, timezone
import json, math, os, re, time
from pathlib import Path
from direct_phone import AdbClient, PhoneHTTP, PACKAGE, PROJECT, atomic_json, transport_name

# Approximate ICRS/J2000 positions; proper motion is negligible for coarse pointing.
# SIMBAD/CDS; M31 also appears in the Astropy SkyCoord documentation example.
TARGETS = {
    'Polaris / Nordstjernen': (37.95456, 89.26411),
    'Vega': (279.234735, 38.783689),
    'Sirius': (101.287155, -16.716116),
    'Andromeda / M31': (10.68458, 41.26917),
}


def location_values(latitude, longitude, altitude_m=0):
    result = [float(v) for v in (latitude, longitude, altitude_m)]
    if not all(math.isfinite(v) for v in result) or not -90 <= result[0] <= 90 or not -180 <= result[1] <= 180 or not -500 <= result[2] <= 10000:
        raise ValueError('Kontrollér breddegrad, længdegrad og højde')
    return dict(zip(('latitude', 'longitude', 'altitude_m'), result))


def target_altaz(ra_deg, dec_deg, location, when=None):
    ra, dec = float(ra_deg), float(dec_deg)
    if not math.isfinite(ra) or not math.isfinite(dec) or not 0 <= ra < 360 or not -90 <= dec <= 90:
        raise ValueError('RA skal være 0–360° og deklination -90–90°')
    position = location_values(**location)
    moment = when or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        raise ValueError('Tidspunktet skal have tidszone')
    # Do not use the Windows user cache or download Earth-rotation data in the field.
    cache = PROJECT/'runtime/cache'
    config = PROJECT/'runtime/config'
    for parent in (cache, config):
        (parent/'astropy').mkdir(parents=True, exist_ok=True)
    os.environ['ASTROPY_CACHE_DIR'] = str(cache/'astropy')
    os.environ['ASTROPY_CONFIG_DIR'] = str(config/'astropy')
    from astropy import units as u
    from astropy.coordinates import SkyCoord, EarthLocation, AltAz
    from astropy.time import Time
    from astropy.utils import iers
    iers.conf.auto_download = False
    iers.conf.auto_max_age = None
    observer = EarthLocation.from_geodetic(position['longitude']*u.deg,
        position['latitude']*u.deg, position['altitude_m']*u.m)
    target = SkyCoord(ra=ra*u.deg, dec=dec*u.deg, frame='icrs')
    apparent = target.transform_to(AltAz(obstime=Time(moment), location=observer, pressure=0*u.hPa))
    return {'azimuth_deg':float(apparent.az.deg), 'altitude_deg':float(apparent.alt.deg),
            'utc':moment.astimezone(timezone.utc).isoformat(), 'above_horizon':bool(apparent.alt.deg>0)}


def signed_angle(angle):
    return (angle+180)%360-180


def guidance(sample, target, extra_age_ms=0):
    """Fail closed for stale/unreliable headings; no motor commands are produced."""
    if not sample.get('foreground') or not sample.get('fresh') or not 0 <= sample.get('age_ms', -1)+extra_age_ms <= 1500:
        return {'usable':False, 'message':'Venter på aktuelle sensordata. Hold pejleappen åben på telefonen.'}
    if sample.get('accuracy',0) < 1:
        return {'usable':False, 'message':'Kompasset er ikke kalibreret. Retningspile er sat på pause.'}
    az = sample.get('back_azimuth_true_deg')
    alt = sample.get('back_altitude_deg')
    if not isinstance(az,(int,float)) or not isinstance(alt,(int,float)) or not all(map(math.isfinite,(az,alt))):
        return {'usable':False, 'message':'Mangler korrigeret retning eller observatørsted.'}
    if not target['above_horizon']:
        return {'usable':False, 'message':'Målet er under den beregnede horisont.'}
    delta_alt = target['altitude_deg']-alt
    delta_az = signed_angle(target['azimuth_deg']-az)
    separation = math.degrees(math.acos(max(-1,min(1,
        math.sin(math.radians(alt))*math.sin(math.radians(target['altitude_deg']))+
        math.cos(math.radians(alt))*math.cos(math.radians(target['altitude_deg']))*math.cos(math.radians(delta_az))))))
    near_vertical = abs(alt)>88 or abs(target['altitude_deg'])>88
    horizontal = 'Drejning usikker tæt på lodret' if near_vertical else ('Vandret omtrent på mål' if abs(delta_az)<1 else ('→ Højre ' if delta_az>0 else '← Venstre ')+f'{abs(delta_az):.1f}°')
    vertical = 'Højde omtrent på mål' if abs(delta_alt)<1 else ('↑ Op ' if delta_alt>0 else '↓ Ned ')+f'{abs(delta_alt):.1f}°'
    return {'usable':True,'horizontal':horizontal,'vertical':vertical,'delta_az_deg':delta_az,
            'delta_alt_deg':delta_alt,'separation_deg':separation,'message':'Grov sensorpejling · bagkameraets akse · ikke stjernekalibreret'}


def sensor_readout(sample,model,extra_age_ms=0):
    """Raw phone readings stay visible independently of target/compass validity."""
    age=sample.get('age_ms',-1)
    if not isinstance(age,(int,float)) or not math.isfinite(age):age=-1
    else:age+=extra_age_ms
    if not sample.get('foreground'):return model+': hold pejleappen åben på mobilen (i baggrunden).'
    if not sample.get('fresh') or not 0<=age<=1500:return model+': venter på aktuelle sensordata.'
    def value(key):
        v=sample.get(key)
        return f'{v:.1f}°' if isinstance(v,(float,int)) and math.isfinite(v) else '—'
    true=sample.get('back_azimuth_true_deg')
    bearing=value('back_azimuth_true_deg')+' mod sand nord' if isinstance(true,(float,int)) and math.isfinite(true) else value('back_azimuth_magnetic_deg')+' mod magnetisk nord'
    return (f'{model} bagkamera: {bearing} · højde {value("back_altitude_deg")}\n'
            f'Pitch {value("pitch_deg")} · roll {value("roll_deg")} · alder {age:.0f} ms · kompasstatus {sample.get("accuracy",0)}/3')


class PointingLink:
    """Explicit device selection, independent of the S10e camera guard."""
    def __init__(self, runtime, device, adb_path=None):
        self.runtime=Path(runtime); self.adb=AdbClient(adb_path,device); self.http=None; self.port=None; self.info=None
    @staticmethod
    def devices(adb_path=None):
        adb=AdbClient(adb_path); result=[]
        for row in adb.devices():
            if row['state']!='device':continue
            adb.device=row['device']
            model=adb.run('shell','getprop','ro.product.model',device=True)
            result.append({'device':adb.device,'model':model,'transport':transport_name(adb.device)})
        return result
    def _check_device(self):
        if not self.adb.device or self.adb.device not in [r['device'] for r in self.adb.devices() if r['state']=='device']:
            raise RuntimeError('Den valgte sensor-telefon er ikke tilsluttet og godkendt')
    def install(self):
        self._check_device(); apk=PROJECT/'android/build/FromHereToStars.apk'
        checksum=Path(str(apk)+'.sha256')
        if not apk.is_file() or not checksum.is_file():raise RuntimeError('Byg android/Build.ps1 før installation af sensordelen')
        import hashlib
        with apk.open('rb') as stream:actual=hashlib.file_digest(stream,'sha256').hexdigest()
        if actual!=checksum.read_text().split()[0]:raise RuntimeError('APK-kontrolsummen stemmer ikke')
        response=self.adb.run('install','-r',str(apk),device=True,timeout=90)
        if 'Success' not in response:raise RuntimeError('Installation mislykkedes: '+response)
    def connect(self, location):
        self._check_device()
        response=self.adb.run('shell','am','start','-n',PACKAGE+'/.PointingActivity',device=True)
        if 'Error' in response:raise RuntimeError('Sensordelen mangler. Brug Installer sensordel først')
        connection=None
        for _ in range(20):
            try:
                connection=json.loads(self.adb.run('shell','run-as',PACKAGE,'cat','files/pointing-connection.json',device=True));break
            except (RuntimeError,ValueError):time.sleep(.25)
        if not connection or connection.get('protocol')!=1 or connection.get('port')!=8788 or not re.fullmatch('[A-Za-z0-9_-]{40,64}',connection.get('token','')):
            raise RuntimeError('Sensorforbindelsen kunne ikke åbnes')
        self.port=int(self.adb.run('forward','tcp:0','tcp:8788',device=True))
        self.http=PhoneHTTP(self.port,connection['token'],timeout=4)
        self.info=self._request('/v1/info')
        if self.info.get('service')!='pointing' or self.info.get('installation_id')!=connection.get('installation_id'):
            raise RuntimeError('Uventet sensorforbindelse')
        if not self.info.get('rotation_vector'):raise RuntimeError('Telefonen tilbyder ingen rotationssensor')
        self.set_location(location)
        atomic_json(self.runtime/'pointing-phone.json',{'device':self.adb.device,'port':self.port,
            'token':connection['token'],'installation_id':self.info['installation_id'],'model':self.info['model']})
        return self.info
    def set_location(self, location):
        self._request('/v1/location',location_values(**location))
    def _request(self,path,body=None):
        try:return self.http.request(path,body)
        except OSError as exc:raise RuntimeError('Sensorforbindelsen svarer ikke. Kontrollér USB/Wi-Fi, lås mobilen op og hold pejleappen åben.') from exc
    def sample(self):return self._request('/v1/pointing')
    def close(self):
        if self.port is not None:
            try:self.adb.run('forward','--remove','tcp:'+str(self.port),device=True,timeout=4)
            except (RuntimeError,OSError):pass
            self.port=None
