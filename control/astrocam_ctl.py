"""One-command local interface for an operator or coding assistant."""
import argparse
import json
from pathlib import Path
import sys
import time
from http.client import HTTPConnection
from urllib.parse import urlsplit
import uuid


def main():
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding='utf-8')
    if sys.stderr is not None:
        sys.stderr.reconfigure(encoding='utf-8')
    parser=argparse.ArgumentParser(description='From Here to Stars control client')
    parser.add_argument('action',choices=['status','connect','capture','stop','config','import','preview','raw','repair','focus_read','focus_set','focus_test','direct_pair','direct_connect','direct_install','direct_open','direct_usb','direct_select'])
    parser.add_argument('--runtime',type=Path,default=Path(__file__).resolve().parents[1]/'runtime')
    parser.add_argument('--host',type=str)
    parser.add_argument('--device',type=str)
    parser.add_argument('--connect-port',type=int)
    parser.add_argument('--pairing-port',type=int)
    parser.add_argument('--pairing-code-stdin',action='store_true',help='Læs engangskoden fra stdin, aldrig fra kommandolinjeargumenter')
    parser.add_argument('--focus',type=float)
    parser.add_argument('--values',type=float,nargs='+')
    parser.add_argument('--frames',type=int)
    parser.add_argument('--count',type=int)
    parser.add_argument('--exposure',type=float)
    parser.add_argument('--pause',type=float)
    parser.add_argument('--input',type=str)
    parser.add_argument('--camera-dir',type=str)
    parser.add_argument('--request-id',type=str)
    parser.add_argument('--wait',action='store_true')
    parser.add_argument('--brief',action='store_true',help='Vis kun status, tællere og resultatstier')
    args=parser.parse_args()
    try:
        connection=json.loads((args.runtime/'connection.json').read_text(encoding='utf-8'))
    except OSError:
        parser.error('Start From-Here-to-Stars.cmd først')
    def call(action,body=None):
        endpoint=urlsplit(connection['url'])
        if endpoint.scheme != 'http' or endpoint.hostname != '127.0.0.1':
            raise RuntimeError('Kontrolklienten accepterer kun lokal forbindelse')
        http=HTTPConnection('127.0.0.1',endpoint.port,timeout=10)
        try:
            data=None if body is None else json.dumps(body).encode()
            http.request('GET' if data is None else 'POST','/api/'+action,body=data,
                headers={'Authorization':'Bearer '+connection['token'],'Content-Type':'application/json'})
            response=http.getresponse()
            result=json.load(response)
            if response.status >= 400:
                raise RuntimeError(result.get('error',str(result)))
            return result
        finally:
            http.close()
    try:
        if args.action=='status':
            result=call('status')
        else:
            body={}
            for option,key in [('device','device'),('host','host'),('connect_port','connect_port'),('pairing_port','pairing_port'),('focus','focus'),('values','values'),('frames','frames'),('count','count'),('exposure','exposure_seconds'),('pause','pause_seconds'),
                               ('input','input'),('camera_dir','camera_dir')]:
                value=getattr(args,option)
                if value is not None:
                    if key in ('input','camera_dir'):
                        value=str(Path(value).resolve())
                    body[key]=value
            if args.action=='direct_pair':
                if args.pairing_code_stdin:body['pairing_code']=sys.stdin.readline().strip()
                else:
                    import getpass
                    body['pairing_code']=getpass.getpass('S10e-parringskode: ')
            if args.action not in ('stop','config'):
                body['request_id']=args.request_id or str(uuid.uuid4())
            result=call(args.action,body)
            if args.wait and args.action not in ('stop','config'):
                requested_job=result['job_id']
                while True:
                    result=call('status')
                    if result['job_id'] != requested_job:
                        raise RuntimeError('En anden opgave overtog status; kontrollér dens job-id')
                    if not result['busy']:
                        break
                    time.sleep(.5)
        if args.brief:
            keys=('job_id','busy','stage','action','message','requested','sent','captured','stacked_raw',
                  'downloaded_jpeg','downloaded_raw','preview_count','elapsed_seconds',
                  'focus_current','focus_restored','focus_summary','session','last_capture_session','preview_path','raw_output','errors')
            result={key:result[key] for key in keys if key in result}
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return 1 if result.get('stage') in ('error','complete_with_errors') else 0
    except (OSError,RuntimeError) as exc:
        print(str(exc),file=sys.stderr)
        return 1


if __name__=='__main__':
    sys.exit(main())
