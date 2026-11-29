"""Native USB/Wi-Fi selection, phone-app installation and live preview window."""
import json,queue,threading,time
from pathlib import Path


def show_connection(root,controller,on_pointing=None):
    import tkinter as tk
    from tkinter import ttk,filedialog
    dialog=tk.Toplevel(root);dialog.title('USB / Wi-Fi — From Here to Stars');dialog.geometry('900x850');dialog.minsize(850,790);dialog.configure(bg='#152238')
    panel=ttk.Frame(dialog,padding=18);panel.pack(fill='both',expand=True)
    title_row=ttk.Frame(panel);title_row.pack(fill='x')
    ttk.Label(title_row,text='Mobilforbindelse',font=('Segoe UI Semibold',18)).pack(side='left')
    picker_window=[None]
    def pick_phone():
        if picker_window[0] is not None and picker_window[0].winfo_exists():picker_window[0].lift();return
        from phone_picker import show_phone_picker
        def camera_selected(item):
            transport_choice.set(item['transport'])
            if mode.get()=='Telefonlink (tidligere)':mode.set('Samsung Pro')
            run('direct_select',{'device':item['device']})
            if error[0]:raise RuntimeError(error[0])
        picker_window[0]=show_phone_picker(dialog,controller,camera_selected,on_pointing)
    ttk.Button(title_row,text='Vælg mobil …',command=pick_phone).pack(side='right')
    transport_help=tk.StringVar()
    ttk.Label(panel,textvariable=transport_help,wraplength=830).pack(anchor='w',pady=(8,10))
    profile=controller.profile;device=profile.get('direct_device','');parts=device.rsplit(':',1)
    host=tk.StringVar(value=parts[0] if len(parts)==2 else '')
    port=tk.StringVar(value=parts[1] if len(parts)==2 else '')
    pairing_port=tk.StringVar();code=tk.StringVar();iso=tk.StringVar(value=str(profile.get('direct_iso',800)));aperture=tk.StringVar(value='' if profile.get('direct_aperture') is None else str(profile['direct_aperture']))
    mode_labels={'samsung_adb':'Samsung Pro','direct':'Camera2','phone_link':'Telefonlink (tidligere)'}
    transport_labels={'auto':'Automatisk (USB først)','usb':'USB','wifi':'Wi-Fi'}
    transport_choice=tk.StringVar(value=transport_labels[profile.get('connection_transport','auto')])
    mode=tk.StringVar(value=mode_labels[profile.get('connection_mode','samsung_adb')])
    info=tk.StringVar(value='USB valgt. Brug Find og brug USB eller Kontrollér forbindelse.' if profile.get('connection_transport')=='usb' else 'Vælg USB eller Wi-Fi. USB kræver ingen Wi-Fi-parring.');error=[None];buttons=[];messages=queue.Queue();last_job=[None];last_presented=[None];last_discovered=[None];closed=threading.Event();wake=threading.Event()
    def save():
        text=aperture.get().strip().replace(',','.')
        controller.configure({'connection_mode':next(key for key,label in mode_labels.items() if label==mode.get()),'direct_iso':int(iso.get()),'direct_aperture':float(text) if text else None,'connection_transport':next(key for key,label in transport_labels.items() if label==transport_choice.get())})
    def run(action,params=None):
        try:
            error[0]=None;save();job=controller.submit(action,params or {});last_job[0]=job['job_id']
        except Exception as exc:error[0]=str(exc);info.set(str(exc))
    def button(parent,label,command):
        b=ttk.Button(parent,text=label,command=command);b.pack(side='left',padx=(0,8),pady=4);buttons.append(b);return b
    transport=ttk.Frame(panel);transport.pack(fill='x')
    ttk.Label(transport,text='Kamera').pack(side='left',padx=(0,10))
    ttk.Combobox(transport,textvariable=mode,values=tuple(mode_labels.values()),state='readonly',width=19).pack(side='left')
    ttk.Label(transport,text='Transport').pack(side='left',padx=(12,6))
    ttk.Combobox(transport,textvariable=transport_choice,values=tuple(transport_labels.values()),state='readonly',width=23).pack(side='left')
    button(transport,'Gem valg',lambda:run_save())
    def run_save():
        try:save();error[0]=None;info.set('Forbindelsesvalg gemt')
        except Exception as exc:error[0]=str(exc);info.set(str(exc))
    usb_line=ttk.Frame(panel);usb_line.pack(fill='x',pady=(6,0))
    def use_usb():
        transport_choice.set('USB')
        if mode.get()=='Telefonlink (tidligere)':mode.set('Samsung Pro')
        run('direct_usb')
    usb_button=button(usb_line,'Find og brug USB',use_usb)
    verified=tk.StringVar(value='Forbindelsen er ikke kontrolleret')
    ttk.Label(usb_line,textvariable=verified,wraplength=570).pack(side='left',padx=6)
    ttk.Separator(panel).pack(fill='x',pady=8)
    ttk.Label(panel,text='1. Wi-Fi-parring (kun ved Wi-Fi)',font=('Segoe UI Semibold',12)).pack(anchor='w')
    next_step=tk.StringVar(value='På mobilen: åbn Par enhed med parringskode')
    ttk.Label(panel,textvariable=next_step,foreground='#7ed8c1',font=('Segoe UI Semibold',11),wraplength=820).pack(anchor='w',pady=(6,4))
    fields=ttk.Frame(panel);fields.pack(fill='x',pady=6);wifi_entries=[]
    for index,(label,var,hidden) in enumerate([('IP-adresse',host,False),('Forbindelsesport (hovedsiden)',port,False),('Parringsport (parringsdialogen)',pairing_port,False),('Parringskode (6 cifre)',code,True)]):
        row=index//2;column=(index%2)*2
        ttk.Label(fields,text=label).grid(row=row,column=column,sticky='w',padx=(0,8),pady=4)
        entry=ttk.Entry(fields,textvariable=var,width=16 if column==0 else 10,show='•' if hidden else '');entry.grid(row=row,column=column+1,sticky='w',padx=(0,14),pady=4);wifi_entries.append(entry)
    ttk.Label(panel,text='Parringsport og forbindelsesport er forskellige. Parringen kræves kun første gang eller efter Nulstil/glem på telefonen.',wraplength=810,foreground='#9fb1c7').pack(anchor='w',pady=5)
    actions=ttk.Frame(panel);actions.pack(fill='x')
    def discovery_worker():
        while not closed.is_set():
            try:
                if profile.get('connection_transport')=='usb':
                    wake.wait(2);wake.clear();continue
                from direct_phone import AdbClient,wifi_services
                found=wifi_services(AdbClient(profile.get('adb_path')).run('mdns','services',timeout=8))
                messages.put(('discovered',found))
            except Exception as exc:messages.put(('discovery_error',str(exc)))
            wake.wait(2);wake.clear()
    def discover():
        info.set('Leder efter telefon og parringsdialog…');wake.set()
    discovery_button=button(actions,'Find Wi-Fi',discover)
    def pair():
        try:
            params={'host':host.get().strip(),'connect_port':int(port.get()),'pairing_port':int(pairing_port.get()),'pairing_code':code.get().strip()}

            transport_choice.set('Wi-Fi')
            if mode.get()=='Telefonlink (tidligere)':mode.set('Samsung Pro')
            run('direct_pair',params);code.set('')
        except Exception as exc:error[0]=str(exc);info.set(str(exc))
    pair_button=button(actions,'Par og forbind',pair)
    def reconnect():
        try:
            transport_choice.set('Wi-Fi');run('direct_connect',{'host':host.get().strip(),'connect_port':int(port.get())})
        except Exception as exc:error[0]=str(exc);info.set(str(exc))
    reconnect_button=button(actions,'Forbind igen',reconnect)
    ttk.Separator(panel).pack(fill='x',pady=12)
    ttk.Label(panel,text='2. Kamera (S10e understøttes til optagelse)',font=('Segoe UI Semibold',12)).pack(anchor='w')
    install=ttk.Frame(panel);install.pack(fill='x',pady=5)
    install_button=button(install,'Installer Camera2-app',lambda:run('direct_install'))
    open_button=button(install,'Åbn på telefonen',lambda:run('direct_open'))
    check_button=button(install,'Kontrollér forbindelse',lambda:run('connect'))
    ttk.Label(panel,text='Samsung Pro bevarer lange eksponeringer og kræver ingen ekstra kamera-app. Camera2-appen giver præcise metadata, men kun korte eksponeringer på S10e.',wraplength=810,foreground='#9fb1c7').pack(anchor='w',pady=5)
    settings=ttk.Frame(panel);settings.pack(fill='x',pady=8)
    ttk.Label(settings,text='ISO').pack(side='left',padx=(0,6));ttk.Entry(settings,textvariable=iso,width=7).pack(side='left',padx=(0,15))
    ttk.Label(settings,text='Blænde (tom = største åbning)').pack(side='left',padx=(0,6));ttk.Entry(settings,textvariable=aperture,width=7).pack(side='left',padx=(0,12))
    button(settings,'Gem kameraindstillinger',run_save)
    capabilities=tk.StringVar(value='Camera2-interval for ISO, lukkertid og fokus vises efter forbindelse.')
    ttk.Label(panel,textvariable=capabilities,wraplength=820,foreground='#9fb1c7').pack(anchor='w',pady=6)
    ttk.Label(panel,textvariable=info,wraplength=820).pack(anchor='w',pady=8)
    bottom=ttk.Frame(panel);bottom.pack(side='bottom',fill='x')
    live_button=button(bottom,'Livevisning',lambda:show_live(dialog,controller))
    def choose_adb():
        path=filedialog.askopenfilename(title='Vælg adb.exe',filetypes=[('Android Debug Bridge','adb.exe')])
        if path:
            try:controller.configure({'adb_path':path});info.set('ADB-sti gemt')
            except Exception as exc:info.set(str(exc))
    button(bottom,'Vælg adb.exe …',choose_adb)
    ttk.Button(bottom,text='Luk',command=dialog.destroy).pack(side='right')
    def refresh():
        if not dialog.winfo_exists():return
        while not messages.empty():
            kind,value=messages.get_nowait()
            if kind=='discovered' and transport_choice.get()!='USB':
                matching=[phone for phone in value if phone['host']==host.get().strip()] if host.get().strip() else value
                if len(matching)==1:
                    phone=matching[0];signature=(phone['host'],phone['connect_port'],phone['pairing_port'])
                    if signature!=last_discovered[0]:
                        host.set(phone['host']);port.set(str(phone['connect_port']))
                        if phone['pairing_port']:
                            pairing_port.set(str(phone['pairing_port']));error[0]=None
                            info.set('Parringsdialog fundet. Indtast kun de seks cifre fra mobilen og tryk Par og forbind.')
                        elif not profile.get('direct_device'):
                            info.set('Telefon fundet. På mobilen: tryk Par enhed med parringskode, og lad dialogen være åben.')
                        last_discovered[0]=signature
            elif kind=='error':error[0]=value;info.set(value)
        state=controller.snapshot()
        if error[0]:info.set(error[0])
        elif last_job[0] is not None and last_job[0]==state.get('job_id') and (state['busy'] or last_presented[0]!=last_job[0]):
            info.set(state['message'])
            if not state['busy']:last_presented[0]=last_job[0]
        for b in buttons:b.configure(state='disabled' if state['busy'] else 'normal')
        if not state['busy']:
            usb_only=transport_choice.get()=='USB'
            for entry in wifi_entries:entry.configure(state='disabled' if usb_only else 'normal')
            discovery_button.configure(state='disabled' if usb_only else 'normal')
            pair_ready=not usb_only and host.get().strip() and port.get().isdigit() and pairing_port.get().isdigit() and len(code.get().strip())==6 and code.get().strip().isdigit()
            pair_button.configure(state='normal' if pair_ready else 'disabled')
            reconnect_button.configure(state='normal' if not usb_only and host.get().strip() and port.get().isdigit() else 'disabled')
            paired=bool(profile.get('direct_device')) or transport_choice.get() in ('USB','Automatisk (USB først)')
            for control in (install_button,open_button,check_button,live_button):control.configure(state='normal' if paired else 'disabled')
            if mode.get()!='Camera2':install_button.configure(state='disabled')
            if usb_only:
                next_step.set('USB: tilslut datakablet, lås mobilen op, godkend USB-fejlfinding og tryk Find og brug USB.')
            elif transport_choice.get()=='Automatisk (USB først)':
                next_step.set('Automatisk: godkendt USB vælges først ved næste opgave. Uden USB bruges en entydig Wi-Fi-forbindelse.')
            elif paired:
                next_step.set('Parring klar. Vælg Samsung Pro til lange optagelser, gem valg og åbn kameraet.')
            elif pairing_port.get():
                next_step.set('Parringsdialogen er fundet. Skriv de seks cifre og tryk Par og forbind.')
            else:
                next_step.set('På mobilen: tryk på Trådløs fejlfinding → Par enhed med parringskode')
        from direct_phone import transport_name
        connection=state.get('connection') or {};cap=connection.get('capabilities')
        actual=transport_name(connection.get('device'))
        verified.set(('Aktiv: ' if state['busy'] else 'Senest kontrolleret: ')+actual if connection.get('device') else 'Forbindelsen er ikke kontrolleret')
        transport_help.set('USB kræver datakabel og godkendt USB-fejlfinding. Wi-Fi kræver samme lokale netværk og parring. Valget gemmes separat fra kameraet.')
        if cap:
            if cap.get('protocol')=='samsung_pro':
                settings=cap['current_settings'];capabilities.set(f'Samsung Pro via {actual}: ISO {settings["iso"]} · {settings["exposure_seconds"]:g} s · indstil ISO/lukkertid i Samsung Pro, og match pc-felterne.')
            else:
                capabilities.set(f'Camera2: ISO {cap.get("iso_min")}–{cap.get("iso_max")} · lukkertid {cap.get("exposure_min_ns",0)/1e9:g}–{cap.get("exposure_max_ns",0)/1e9:g} s · fokus 0–{cap.get("focus_max_diopters",0):g} · RAW: {"ja" if cap.get("raw_supported") else "nej"}')
        dialog.after(500,refresh)
    def close():closed.set();wake.set();dialog.destroy()
    dialog.protocol('WM_DELETE_WINDOW',close)
    threading.Thread(target=discovery_worker,daemon=True).start()
    dialog.bind('<Destroy>',lambda event:closed.set() if event.widget is dialog else None)
    refresh();return dialog


def show_live(root,controller):
    import tkinter as tk
    from tkinter import ttk
    from PIL import Image,ImageTk
    import io
    window=tk.Toplevel(root);window.title('Kamera live — From Here to Stars');window.geometry('500x720');window.configure(bg='#090e17')
    label=tk.Label(window,bg='#090e17',fg='#e6eef8',text='Forbinder til kameraet…');label.pack(fill='both',expand=True)
    caption=tk.StringVar(value='Livevisningen bruger kortere lukkertid end RAW-optagelserne.')
    ttk.Label(window,textvariable=caption,wraplength=470).pack(fill='x',padx=10,pady=10)
    stop=threading.Event();frames=queue.Queue(maxsize=2)
    def work():
        try:
            from direct_phone import DirectPhone
            if controller.profile['connection_mode']=='samsung_adb':
                from samsung_adb import SamsungAdb
                phone=SamsungAdb(controller.runtime,dict(controller.profile))
            elif controller.profile['connection_mode']=='direct':phone=DirectPhone(controller.runtime,dict(controller.profile))
            else:raise RuntimeError('Vælg en direkte USB- eller Wi-Fi-forbindelse først')
            info=phone.preflight()
            link='USB' if info.get('transport')=='usb' else 'Wi-Fi'
            while not stop.is_set():
                try:
                    if getattr(phone,'samsung_pro',False):
                        image=phone.screenshot()[0];image.thumbnail((960,1280));buffer=io.BytesIO();image.save(buffer,format='JPEG',quality=80);data=buffer.getvalue()
                    else:data=phone.http.preview()
                    result=('frame',(data,link))
                except Exception as exc:result=('error',str(exc))
                if frames.full():
                    try:frames.get_nowait()
                    except queue.Empty:pass
                frames.put(result);stop.wait(.5)
        except Exception as exc:frames.put(('error',str(exc)))
    def refresh():
        if not window.winfo_exists():stop.set();return
        try:
            while True:
                kind,value=frames.get_nowait()
                if kind=='error':caption.set(value)
                else:
                    data,link=value;image=Image.open(io.BytesIO(data));image.thumbnail((max(240,label.winfo_width()),max(320,label.winfo_height())))
                    photo=ImageTk.PhotoImage(image);label.configure(image=photo,text='');label.image=photo;caption.set('Samsung Pro via '+link if controller.profile['connection_mode']=='samsung_adb' else 'Camera2 via '+link+' · kortere lukkertid end RAW-optagelserne')
        except queue.Empty:pass
        window.after(200,refresh)
    def close():stop.set();window.destroy()
    window.protocol('WM_DELETE_WINDOW',close);threading.Thread(target=work,daemon=True).start();refresh()
