"""Native control panel plus a loopback-only API for Codex/CLI operation."""
import argparse
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import sys
import threading

PROJECT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0,str(PROJECT/'AstroCam-Stack'/'lib'))
from engine import Controller, atomic_json


def make_server(controller, token, port=8765):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def respond(self, value, code=200):
            data = json.dumps(value,ensure_ascii=False).encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type','application/json; charset=utf-8')
            self.send_header('Content-Length',str(len(data)))
            self.send_header('Cache-Control','no-store')
            self.end_headers()
            self.wfile.write(data)

        def authorized(self):
            # No browser origins or URL tokens: a web page cannot drive the phone.
            if self.headers.get('Origin') or self.headers.get('Sec-Fetch-Site') == 'cross-site':
                self.respond({'error':'Browser-origin requests are not accepted'},403)
                return False
            supplied = self.headers.get('Authorization','')
            if not hmac.compare_digest(supplied,'Bearer '+token):
                self.respond({'error':'Authentication required'},401)
                return False
            return True

        def do_GET(self):
            if not self.authorized():
                return
            if self.path == '/api/status':
                self.respond(controller.snapshot())
            elif self.path == '/api/preview':
                path = controller.snapshot().get('preview_path')
                if not path or not Path(path).is_file():
                    self.respond({'error':'No preview yet'},404)
                    return
                data = Path(path).read_bytes()
                self.send_response(200)
                self.send_header('Content-Type','image/jpeg')
                self.send_header('Content-Length',str(len(data)))
                self.send_header('Cache-Control','no-store')
                self.end_headers()
                self.wfile.write(data)
            else:
                self.respond({'error':'Not found'},404)

        def do_POST(self):
            if not self.authorized():
                return
            try:
                if self.headers.get('Content-Type','').split(';')[0] != 'application/json':
                    self.respond({'error':'Use application/json'},415)
                    return
                length = int(self.headers.get('Content-Length','0'))
                if not 0 <= length <= 65536:
                    self.respond({'error':'Request too large'},413)
                    return
                body = json.loads(self.rfile.read(length) or b'{}')
                if not isinstance(body,dict):
                    raise ValueError('Expected an object')
                action = self.path.removeprefix('/api/')
                if self.path == '/api/config':
                    self.respond(controller.configure(body))
                elif self.path == '/api/stop':
                    self.respond(controller.stop())
                elif self.path in ['/api/'+a for a in ('connect','capture','import','preview','raw','repair','focus_read','focus_set','focus_test','direct_pair','direct_connect','direct_install','direct_open','direct_usb','direct_select')]:
                    request_id = body.pop('request_id',None)
                    if request_id is not None and (not isinstance(request_id,str) or len(request_id)>128):
                        raise ValueError('Invalid request_id')
                    self.respond(controller.submit(action,body,request_id),202)
                else:
                    self.respond({'error':'Not found'},404)
            except (ValueError,KeyError,TypeError) as exc:
                self.respond({'error':str(exc)},400)
            except RuntimeError as exc:
                self.respond({'error':str(exc)},409)
            except Exception as exc:
                self.respond({'error':str(exc)},500)
    return ThreadingHTTPServer(('127.0.0.1',port),Handler)


def desktop(controller,start_pointing=False):
    import tkinter as tk
    from tkinter import ttk, filedialog
    from image_viewer import ImageViewer, display_source
    root = tk.Tk()
    root.title('From Here to Stars — kontrol')
    root.geometry('1130x780')
    geometry_file=controller.runtime/'window.json'
    if geometry_file.exists():
        try:
            geometry=json.loads(geometry_file.read_text(encoding='utf-8'))
            width=max(950,int(geometry['width']));height=max(650,int(geometry['height']))
            root.geometry(f'{width}x{height}+{int(geometry["left"])}+{int(geometry["top"])}')
        except (OSError,ValueError,KeyError):
            pass
    root.minsize(950,650)
    root.configure(bg='#0d1523')
    style = ttk.Style(root)
    style.theme_use('clam')
    style.configure('.',background='#152238',foreground='#e6eef8',fieldbackground='#23344c',font=('Segoe UI',10))
    style.configure('TButton',padding=9)
    style.map('TButton',background=[('active','#35516f')])
    style.map('TCombobox',fieldbackground=[('readonly','#23344c')],foreground=[('readonly','#e6eef8')],selectbackground=[('readonly','#23344c')],selectforeground=[('readonly','#e6eef8')])
    style.configure('Treeview',background='#23344c',fieldbackground='#23344c',foreground='#e6eef8',rowheight=25)
    style.map('Treeview',background=[('selected','#35516f'),('!selected','#23344c')],
              foreground=[('selected','#ffffff'),('!selected','#e6eef8')])
    style.configure('Title.TLabel',font=('Segoe UI Semibold',23),background='#0d1523')
    style.configure('Sub.TLabel',background='#0d1523',foreground='#95abc6')
    head = ttk.Frame(root,padding=18)
    head.pack(fill='x')
    ttk.Label(head,text='From Here to Stars',style='Title.TLabel').pack(anchor='w')
    connection_caption=tk.StringVar(value='Kameramobil · optagelse og hurtig forhåndsvisning')
    ttk.Label(head,textvariable=connection_caption,style='Sub.TLabel').pack(anchor='w',pady=(3,0))
    main = ttk.Frame(root,padding=(18,0,18,12))
    main.pack(fill='both',expand=True)
    left = ttk.Frame(main,width=310,padding=14)
    left.pack(side='left',fill='y',padx=(0,14))
    right = ttk.Frame(main,padding=12)
    right.pack(side='left',fill='both',expand=True)
    message = tk.StringVar(value='Klar. Åbn Pro-kameraet i Telefonlink.')
    counts = tk.StringVar(value='Optaget 0 · hentet 0 RAW · visning 0')
    count = tk.IntVar(value=controller.profile['count'])
    exposure_caption=tk.StringVar(value='Lukkertid (sek.)')
    exposure = tk.DoubleVar(value=controller.profile['exposure_seconds'])
    pause = tk.DoubleVar(value=controller.profile['pause_seconds'])
    source = tk.StringVar(value=controller.profile['camera_dir'])
    operation_buttons = []
    source_caption=tk.StringVar(value=source.get())
    guidance=tk.StringVar()

    def submit(action,params=None):
        try:
            if action == 'capture':
                controller.configure({'camera_dir':source.get(),'count':count.get(),
                                      'exposure_seconds':exposure.get(),'pause_seconds':pause.get()})
            controller.submit(action,params or {})
        except Exception as exc:
            message.set(str(exc))

    def button(text,action,params=None):
        b = ttk.Button(left,text=text,command=lambda:submit(action,params))
        b.pack(fill='x',pady=4)
        operation_buttons.append(b)
        return b

    button('Kontrollér kamera','connect')
    ttk.Label(left,text='Antal billeder').pack(anchor='w',pady=(16,3))
    ttk.Spinbox(left,from_=1,to=1000,textvariable=count,width=12).pack(fill='x')
    ttk.Label(left,textvariable=exposure_caption).pack(anchor='w',pady=(10,3))
    ttk.Spinbox(left,from_=.1,to=300,increment=1,textvariable=exposure,width=12).pack(fill='x')
    ttk.Label(left,text='Ekstra pause (sek.)').pack(anchor='w',pady=(10,3))
    ttk.Spinbox(left,from_=0,to=30,increment=.5,textvariable=pause,width=12).pack(fill='x')
    ttk.Label(left,textvariable=guidance,
              wraplength=275,foreground='#9fb1c7').pack(anchor='w',pady=12)
    button('▶  Optag + hent + hurtig visning','capture')
    ttk.Button(left,text='■  Stop efter aktuelt billede',command=controller.stop).pack(fill='x',pady=4)

    def choose_preview():
        folder = filedialog.askdirectory(title='Vælg en serie med JPEG-filer')
        if folder:
            submit('preview',{'input':folder})

    def choose_raw():
        if controller.last_capture:
            submit('raw')
            return
        choose_other_raw()

    def choose_other_raw():
        folder = filedialog.askdirectory(title='Vælg en LOKAL serie med DNG-filer – ikke hele telefonens kameramappe')
        if folder:
            submit('raw',{'input':folder})

    for text,command in [('Hurtig visning af eksisterende serie',choose_preview),
                         ('Fuld RAW-stack …',choose_raw)]:
        b=ttk.Button(left,text=text,command=command)
        b.pack(fill='x',pady=4)
        operation_buttons.append(b)
    button('Hent de seneste 10 billeder','import',{'count':10})
    legacy_repair=button('Reparer Windows-filadgang','repair')

    def choose_source():
        path=filedialog.askdirectory(title='S10e: storage / DCIM / Camera')
        if path:
            source.set(path)
            try:
                controller.configure({'camera_dir':path})
            except Exception as exc:
                message.set(str(exc))
    source_button=ttk.Button(left,text='Vælg kameramappe …',command=choose_source)
    source_button.pack(fill='x',pady=(16,4))
    ttk.Label(left,textvariable=source_caption,wraplength=275,foreground='#9fb1c7',font=('Segoe UI',9)).pack(anchor='w')
    ttk.Label(right,textvariable=message,font=('Segoe UI Semibold',13),wraplength=700).pack(anchor='w')
    ttk.Label(right,textvariable=counts,foreground='#7ed8c1').pack(anchor='w',pady=(8,10))
    bar=ttk.Progressbar(right,mode='determinate')
    bar.pack(fill='x',pady=(0,10))
    picture=ImageViewer(right,on_follow=lambda:shown.__setitem__(0,None))
    picture.pack(fill='both',expand=True)
    log=tk.Text(right,height=6,bg='#101a2b',fg='#a9bed7',relief='flat',font=('Consolas',9))
    log.pack(fill='x',pady=(10,0))
    shown = [None,None]

    def open_result():
        session=controller.snapshot().get('session')
        if session:
            os.startfile(session)
    ttk.Button(left,text='Åbn resultatmappe',command=open_result).pack(fill='x',pady=8)

    focus_window=[None]

    def show_focus():
        if focus_window[0] is not None and focus_window[0].winfo_exists():
            focus_window[0].lift();return
        dialog=tk.Toplevel(root);focus_window[0]=dialog
        dialog.title('Fokus — From Here to Stars');dialog.geometry('820x680');dialog.minsize(760,620)
        dialog.configure(bg='#152238')
        panel=ttk.Frame(dialog,padding=18);panel.pack(fill='both',expand=True)
        ttk.Label(panel,text='Fokus på kameramobilen',font=('Segoe UI Semibold',17)).pack(anchor='w')
        focus_connection_mode=controller.profile['connection_mode']
        direct=focus_connection_mode=='direct'
        capabilities_file=controller.runtime/'direct-capabilities.json'
        cap=json.loads(capabilities_file.read_text()) if direct and capabilities_file.is_file() else {}
        maximum=cap.get('focus_max_diopters',10) if direct else 1
        description='Åbn kamera-appen på den valgte mobil. Fokus læses direkte fra kameraet; 0 = uendeligt.' if direct else ('Samsung Pro styres via den valgte USB- eller Wi-Fi-forbindelse. Hold ISO og lukkertid uændret under testen.' if controller.profile['connection_mode']=='samsung_adb' else 'Åbn Kamera → Pro i Telefonlink. Hold telefonen og ISO/lukkertid uændret under testen.')
        ttk.Label(panel,text=description,wraplength=730).pack(anchor='w',pady=(6,12))
        line=ttk.Frame(panel);line.pack(fill='x')
        current_focus=controller.snapshot().get('focus_current')
        target=tk.StringVar(value=str(current_focus if current_focus is not None else (0 if direct else .8)))
        ttk.Label(line,text='Manuel fokus').pack(side='left',padx=(0,8))
        ttk.Spinbox(line,from_=0,to=maximum,increment=.05 if direct else .1,textvariable=target,width=6).pack(side='left')
        focus_buttons=[];local_error=[None]
        def run(action,params=None):
            local_error[0]=None
            try:
                if controller.profile['connection_mode']!=focus_connection_mode:raise RuntimeError('Forbindelsen er ændret. Luk og åbn Fokus igen før næste indstilling')
                if action=='focus_test':
                    controller.configure({'camera_dir':source.get(),'exposure_seconds':exposure.get(),'pause_seconds':pause.get()})
                controller.submit(action,params or {})
            except Exception as exc:
                local_error[0]=str(exc);info.set(str(exc))
        def add_button(parent,label,command):
            b=ttk.Button(parent,text=label,command=command);b.pack(side='left',padx=6);focus_buttons.append(b)
        add_button(line,'Læs fra telefon',lambda:run('focus_read'))
        def set_manual():
            try:run('focus_set',{'focus':float(target.get().replace(',','.'))})
            except Exception as exc:
                local_error[0]=str(exc);info.set(str(exc))
        add_button(line,'Indstil fokus',set_manual)
        ttk.Separator(panel).pack(fill='x',pady=16)
        settings=ttk.Frame(panel);settings.pack(fill='x')
        low=tk.StringVar(value='0' if direct else '0.7');high=tk.StringVar(value='0.2' if direct else '0.9');step_value=tk.StringVar(value='0.1');repeats=tk.IntVar(value=1)
        for label,var,a,b,step in [('Fra',low,0,maximum,.05 if direct else .1),('Til',high,0,maximum,.05 if direct else .1),('Trin',step_value,.01 if direct else .1,1,.01 if direct else .1),('Billeder pr. værdi',repeats,1,3,1)]:
            ttk.Label(settings,text=label).pack(side='left',padx=(0,6))
            ttk.Spinbox(settings,from_=a,to=b,increment=step,textvariable=var,width=5).pack(side='left',padx=(0,14))
        actions=ttk.Frame(panel);actions.pack(fill='x',pady=(10,6))
        def start():
            try:
                a=float(low.get().replace(',','.'));b=float(high.get().replace(',','.'))
                step=float(step_value.get().replace(',','.'))
                if not 0<=a<b<=maximum or not .001<=step<=maximum:raise ValueError('Kontrollér Fra, Til og Trin')
                steps=(b-a)/step
                if abs(steps-round(steps))>1e-6 or not 1<=round(steps)<=10:raise ValueError('Vælg 2–11 fokusværdier med ens trin')
                values=[round(a+n*step,6) for n in range(round(steps)+1)]
                run('focus_test',{'values':values,'frames':repeats.get()})
            except Exception as exc:
                local_error[0]=str(exc);info.set(str(exc))
        add_button(actions,'▶  Test fokus',start)
        ttk.Button(actions,text='■  Stop efter aktuelt billede',command=controller.stop).pack(side='left',padx=6)
        ttk.Label(panel,text=('Testen måler stjerner i RAW og gendanner det oprindelige fokus.\nCamera2-skalaen er forskellig fra Samsung Pro-skalaen.' if direct else 'Testen måler stjerner i RAW-billeder og gendanner fokus fra før testen.\nTelefonen viser én decimal; 0,7 → 0,9 tester 0,7, 0,8 og 0,9.'),wraplength=730,foreground='#9fb1c7').pack(anchor='w',pady=8)
        tree=ttk.Treeview(panel,columns=('focus','hfr','stars','status'),show='headings',height=7)
        for name,label,width in [('focus','Fokus',65),('hfr','HFR (px) ↓',90),('stars','Fælles stjerner',105),('status','Resultat',420)]:
            tree.heading(name,text=label);tree.column(name,width=width,stretch=(name=='status'))
        tree.pack(fill='both',expand=True,pady=8)
        info=tk.StringVar(value='Klar. Start testen eller indstil fokus direkte.')
        ttk.Label(panel,textvariable=info,wraplength=720).pack(anchor='w',pady=6)
        bottom=ttk.Frame(panel);bottom.pack(fill='x')
        def use_best():
            report=controller.snapshot().get('focus_summary') or {}
            if report.get('complete') and report.get('best_focus') is not None:
                target.set(report['best_focus']);run('focus_set',{'focus':report['best_focus']})
        use=ttk.Button(bottom,text='Brug bedste fokus',command=use_best);use.pack(side='left')
        ttk.Button(bottom,text='Åbn testmappe',command=lambda:os.startfile((controller.snapshot().get('focus_summary') or {}).get('session',str(controller.runtime)))).pack(side='left',padx=8)
        ttk.Button(bottom,text='Luk',command=dialog.destroy).pack(side='right')
        last=[None]
        def update_focus():
            if not dialog.winfo_exists():return
            state=controller.snapshot();report=state.get('focus_summary') or {};signature=json.dumps(report,sort_keys=True)
            if signature!=last[0]:
                for item in tree.get_children():tree.delete(item)
                for row in report.get('rows',[]):
                    width='—' if row.get('hfr_px') is None else f'{row["hfr_px"]:.2f}'
                    tree.insert('', 'end',values=(f'{row["focus"]:g}',width,row.get('matched_stars',0),row['status']))
                last[0]=signature
            if local_error[0]:info.set(local_error[0])
            elif state.get('action','').startswith('focus_'):
                current=state.get('focus_current');prefix='' if current is None else f'Telefon: {current:g} · '
                info.set(prefix+state['message'])
            for b in focus_buttons:b.configure(state='disabled' if state['busy'] else 'normal')
            use.configure(state='normal' if not state['busy'] and report.get('complete') and report.get('best_focus') is not None else 'disabled')
            dialog.after(500,update_focus)
        update_focus()

    connection_window=[None]
    def show_direct_connection():
        if connection_window[0] is not None and connection_window[0].winfo_exists():
            connection_window[0].lift();return
        from connection_dialog import show_connection
        connection_window[0]=show_connection(root,controller,on_pointing=show_target_finder)
    pointing_window=[None]
    def show_target_finder(device=None):
        if pointing_window[0] is not None and pointing_window[0].winfo_exists():
            if device:pointing_window[0].select_sensor_device(device,connect=True)
            else:pointing_window[0].connect_sensors()
            pointing_window[0].lift();return
        from pointing_dialog import show_pointing
        pointing_window[0]=show_pointing(root,controller,preferred_device=device,auto_connect=True)
    ttk.Button(head,text='Find mål …',command=show_target_finder).place(relx=1,x=-250,y=18,anchor='ne')
    ttk.Button(head,text='Forbindelse …',command=show_direct_connection).place(relx=1,x=-120,y=18,anchor='ne')
    ttk.Button(head,text='Fokus …',command=show_focus).place(relx=1,x=-18,y=18,anchor='ne')

    def refresh():
        s=controller.snapshot()
        mode=s['profile']['connection_mode'];direct=mode in ('direct','samsung_adb')
        exposure_caption.set('Lukkertid (sek.)' if mode=='direct' else 'Lukkertid på telefonen (sek.)')
        from direct_phone import transport_name
        connection=s.get('connection') or {}
        actual=transport_name(connection.get('device'))
        selected={'auto':'Automatisk (USB først)','usb':'USB','wifi':'Wi-Fi'}[s['profile'].get('connection_transport','auto')]
        camera_name='Samsung Pro' if mode=='samsung_adb' else 'Camera2'
        from phone_picker import phone_name
        model=connection.get('model') or (connection.get('capabilities') or {}).get('model')
        camera_label=phone_name(model) if model else 'Kameramobil: ikke kontrolleret'
        connection_caption.set((f'{camera_label} · {camera_name} · '+(f'{actual} · '+('aktiv' if s['busy'] else 'senest kontrolleret') if connection.get('device') else f'valg: {selected}')) if direct else 'Kameramobil · Telefonlink · optagelse og hurtig forhåndsvisning')
        guidance.set('Indstil ISO og lukkertid i Samsung Pro.\nFokus og optagelse styres fra appen.' if mode=='samsung_adb' else ('ISO og blænde vælges i Forbindelse …\nLukkertid og fokus styres fra appen.' if mode=='direct' else 'Indstil ISO og lukkertid i Pro.\nFokus styres med Fokus … øverst.'))
        source_caption.set((f'Valg: {selected} · senest: {actual}') if direct else source.get())
        source_button.configure(state='disabled' if direct or s['busy'] else 'normal')
        message.set(s['message'])
        if s.get('action')=='focus_test':
            counts.set(f'Fokustest · {s.get("focus_index",0)}/{s.get("focus_steps",0)} værdier · RAW {s["downloaded_raw"]}')
            bar.configure(maximum=max(1,s.get('focus_steps',1)),value=s.get('focus_index',0))
        elif s['stage']=='stacking' or s.get('raw_output'):
            if not s['busy'] and s['stage']=='complete':
                counts.set(f'RAW-stack færdig · {s.get("stacked_raw",s["requested"])} billeder')
            else:
                counts.set(f'Fuld RAW · {s["requested"]} lokale billeder · originalsættet bevares')
            bar.configure(maximum=1,value=s.get('raw_progress',0))
        else:
            counts.set(f'Optaget {s["captured"]}/{s["requested"]} · RAW {s["downloaded_raw"]} · JPEG {s["downloaded_jpeg"]} · visning {s["preview_count"]}')
            bar.configure(maximum=max(1,s['requested']),value=max(s['captured'],s['preview_count']))
        for b in operation_buttons:
            b.configure(state='disabled' if s['busy'] else 'normal')
        if direct:legacy_repair.configure(state='disabled')
        text='\n'.join(e['message'] for e in s['events'][-6:])
        if text != shown[1]:
            log.delete('1.0','end');log.insert('end',text);shown[1]=text
        path=display_source(s.get('preview_path') or '__missing__')
        try:
            stamp=(str(path),path.stat().st_mtime_ns)
            if picture.following and stamp != shown[0]:
                picture.load(path,preserve=shown[0] is not None and shown[0][0]==str(path))
                shown[0]=stamp
        except (OSError,ValueError):
            pass
        root.after(500,refresh)

    def close():
        if controller.snapshot()['busy']:
            controller.stop()
            message.set('Vent mens den aktive optagelse afsluttes, og luk derefter igen.')
        else:
            root.destroy()
    root.protocol('WM_DELETE_WINDOW',close)
    refresh()
    if start_pointing:root.after(200,show_target_finder)
    root.mainloop()


def main():
    parser=argparse.ArgumentParser()
    startup=parser.add_mutually_exclusive_group()
    startup.add_argument('--headless',action='store_true')
    startup.add_argument('--pointing',action='store_true',help='Åbn pejlevinduet og forbind den valgte mobil ved start')
    parser.add_argument('--port',type=int,default=8765)
    parser.add_argument('--runtime',type=Path,default=PROJECT/'runtime')
    args=parser.parse_args()
    temporary=(args.runtime/'tmp').resolve()
    temporary.mkdir(parents=True,exist_ok=True)
    for name in ('TEMP','TMP','TMPDIR'):
        os.environ[name]=str(temporary)
    os.environ['PYTHONDONTWRITEBYTECODE']='1'
    import tempfile
    tempfile.tempdir=str(temporary)
    controller=Controller(args.runtime)
    token=secrets.token_urlsafe(32)
    try:
        server=make_server(controller,token,args.port)
    except OSError as exc:
        raise SystemExit(f'Kontrolporten er optaget. Et panel kører måske allerede: {exc}')
    atomic_json(controller.runtime/'connection.json',{'url':f'http://127.0.0.1:{server.server_port}',
        'token':token,'pid':os.getpid()})
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        if args.headless:
            print(f'From Here to Stars controller: 127.0.0.1:{server.server_port}',flush=True)
            threading.Event().wait()
        else:
            desktop(controller,start_pointing=args.pointing)
    except KeyboardInterrupt:
        controller.stop()
    finally:
        server.shutdown()


if __name__=='__main__':
    main()
