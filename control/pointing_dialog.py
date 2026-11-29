"""Manual coarse star pointing, independent of the camera capture queue."""
import json,queue,threading,time
from pathlib import Path
from datetime import datetime,timezone
from pointing import PointingLink,TARGETS,location_values,target_altaz,guidance,sensor_readout
from direct_phone import atomic_json


def show_pointing(root,controller,preferred_device=None,auto_connect=False):
    import tkinter as tk
    from tkinter import ttk
    dialog=tk.Toplevel(root);dialog.title('Find mål — From Here to Stars');dialog.geometry('920x760');dialog.minsize(850,710)
    dialog.configure(bg='#152238')
    panel=ttk.Frame(dialog,padding=18);panel.pack(fill='both',expand=True)
    ttk.Label(panel,text='Find et stjernemål',font=('Segoe UI Semibold',18)).pack(anchor='w')
    ttk.Label(panel,text='Grov sensorpejling for telefonens bagkamera. Hold pejleappen åben på telefonen.\nStjernemåling og kalibrering mod teleskopet skal bruges til præcis indstilling.',wraplength=850,foreground='#9fb1c7').pack(anchor='w',pady=(6,12))
    path=controller.runtime/'pointing.json'
    try:saved=json.loads(path.read_text(encoding='utf-8'))
    except (OSError,ValueError):saved={}
    if preferred_device:saved['device']=preferred_device
    location=saved.get('location') or {}
    place=tk.StringVar(value=saved.get('place','Observatørsted'))
    latitude=tk.StringVar(value=str(location.get('latitude','')))
    longitude=tk.StringVar(value=str(location.get('longitude','')))
    height=tk.StringVar(value=str(location.get('altitude_m',0)))
    target_name=tk.StringVar(value=saved.get('target','Polaris / Nordstjernen'))
    catalog_selection=[None]
    if saved.get('catalog_id'):
        from star_catalog import StarCatalog
        try:catalog_selection[0]=StarCatalog().get(saved['catalog_id'])
        except (RuntimeError,OSError):pass
    if catalog_selection[0]:
        item=catalog_selection[0];target_name.set(item['label']);saved['ra_deg']=item['ra_deg'];saved['dec_deg']=item['dec_deg']
    elif target_name.get() not in (*TARGETS,'Egne koordinater'):target_name.set('Polaris / Nordstjernen')
    initial=TARGETS.get(target_name.get(),(saved.get('ra_deg',0),saved.get('dec_deg',0)))
    ra=tk.StringVar(value=str(initial[0]));dec=tk.StringVar(value=str(initial[1]))
    device=tk.StringVar();devices={};connected_info=[None];latest=[None];working=[False]
    events=queue.Queue();actions=queue.Queue();stop=threading.Event();buttons=[];pending_connect=[auto_connect]
    info=tk.StringVar(value='Vælg mobilen, der skal vise retning. Den kan være forskellig fra kameramobilen.')
    row=ttk.Frame(panel);row.pack(fill='x')
    ttk.Label(row,text='Mobil til pejling').pack(side='left',padx=(0,8))
    chooser=ttk.Combobox(row,textvariable=device,state='readonly',width=43);chooser.pack(side='left',padx=(0,8))
    def button(parent,label,action):
        b=ttk.Button(parent,text=label,command=action);b.pack(side='left',padx=(0,6));buttons.append(b);return b
    button(row,'Find enheder',lambda:request('devices'))
    row2=ttk.Frame(panel);row2.pack(fill='x',pady=(8,12))
    button(row2,'Installer sensordel',lambda:request('install'))
    button(row2,'Forbind sensorer',lambda:request('connect'))
    link_caption=tk.StringVar(value='Sensorer: ikke forbundet · USB eller Wi-Fi')
    ttk.Label(row2,textvariable=link_caption,foreground='#9fb1c7').pack(side='left',padx=6)
    ttk.Separator(panel).pack(fill='x',pady=6)
    ttk.Label(panel,textvariable=place,font=('Segoe UI Semibold',11)).pack(anchor='w',pady=(4,8))
    site=ttk.Frame(panel);site.pack(fill='x')
    for text,var,width in [('Breddegrad',latitude,11),('Længdegrad',longitude,11),('Højde (m)',height,7)]:
        ttk.Label(site,text=text).pack(side='left',padx=(0,5));ttk.Entry(site,textvariable=var,width=width).pack(side='left',padx=(0,14))
    targets=ttk.Frame(panel);targets.pack(fill='x',pady=10)
    ttk.Label(targets,text='Mål').pack(side='left',padx=(0,8))
    target_choice=ttk.Combobox(targets,textvariable=target_name,values=tuple(TARGETS)+((target_name.get(),) if catalog_selection[0] else ())+('Egne koordinater',),state='readonly',width=24);target_choice.pack(side='left',padx=(0,12))
    ttk.Label(targets,text='RA °').pack(side='left',padx=(0,4));ra_entry=ttk.Entry(targets,textvariable=ra,width=11);ra_entry.pack(side='left',padx=(0,10))
    ttk.Label(targets,text='Dec °').pack(side='left',padx=(0,4));dec_entry=ttk.Entry(targets,textvariable=dec,width=11);dec_entry.pack(side='left')
    def choose_target(event=None):
        named=target_name.get() in TARGETS
        if catalog_selection[0] and target_name.get()!=catalog_selection[0]['label']:catalog_selection[0]=None
        if named:ra.set(str(TARGETS[target_name.get()][0]));dec.set(str(TARGETS[target_name.get()][1]))
        for entry in (ra_entry,dec_entry):entry.configure(state='readonly' if named or catalog_selection[0] else 'normal')
    target_choice.bind('<<ComboboxSelected>>',choose_target);choose_target()
    catalog_window=[None]
    def open_catalog():
        if catalog_window[0] is not None and catalog_window[0].winfo_exists():catalog_window[0].lift();return
        def selected(item):
            catalog_selection[0]=item;target_name.set(item['label']);ra.set(str(item['ra_deg']));dec.set(str(item['dec_deg']))
            target_choice.configure(values=tuple(TARGETS)+(item['label'], 'Egne koordinater'));choose_target()
            info.set('Mål valgt fra det lokale katalog. Tryk Brug sted og mål.')
        try:
            from catalog_dialog import show_catalog
            catalog_window[0]=show_catalog(dialog,selected)
        except Exception as exc:info.set('Kataloget kunne ikke åbnes: '+str(exc))
    ttk.Button(targets,text='Katalog …',command=open_catalog).pack(side='left',padx=(10,0))
    apply=ttk.Frame(panel);apply.pack(fill='x',pady=(0,12))
    button(apply,'Brug sted og mål',lambda:request('settings'))
    ttk.Label(apply,text='Nord = 0° · øst = 90° · negativ højde = under horisonten',foreground='#9fb1c7').pack(side='left',padx=8)
    target_text=tk.StringVar(value='Målpositionen beregnes, når sensorerne er forbundet.')
    sensor_text=tk.StringVar(value='Ingen aktuelle sensordata')
    horizontal=tk.StringVar(value='—');vertical=tk.StringVar(value='—');distance=tk.StringVar(value='')
    ttk.Label(panel,textvariable=target_text,wraplength=850,font=('Segoe UI Semibold',12)).pack(anchor='w',pady=5)
    ttk.Label(panel,textvariable=sensor_text,wraplength=850).pack(anchor='w',pady=5)
    ttk.Label(panel,textvariable=horizontal,font=('Segoe UI Semibold',26),foreground='#7ed8c1').pack(anchor='center',pady=(20,4))
    ttk.Label(panel,textvariable=vertical,font=('Segoe UI Semibold',26),foreground='#7ed8c1').pack(anchor='center',pady=4)
    ttk.Label(panel,textvariable=distance,foreground='#9fb1c7').pack(anchor='center',pady=8)
    ttk.Label(panel,textvariable=info,wraplength=850).pack(anchor='w',pady=10)
    bottom=ttk.Frame(panel);bottom.pack(side='bottom',fill='x')
    ttk.Label(bottom,text='Sensormålinger er ikke en stjernekalibreret sigtelinje.',foreground='#9fb1c7').pack(side='left')
    ttk.Button(bottom,text='Luk',command=lambda:close()).pack(side='right')

    def config_values():
        loc=location_values(float(latitude.get().replace(',','.')),float(longitude.get().replace(',','.')),float(height.get().replace(',','.')))
        r,d=float(ra.get().replace(',','.')),float(dec.get().replace(',','.'))
        if not 0<=r<360 or not -90<=d<=90:raise ValueError('Kontrollér RA og deklination')
        return {'place':place.get(),'location':loc,'target':target_name.get(),'ra_deg':r,'dec_deg':d,'device':devices.get(device.get(),saved.get('device','')),'catalog_id':catalog_selection[0]['id'] if catalog_selection[0] else None}
    def request(action):
        try:
            if working[0]:raise RuntimeError('Vent til den aktuelle forbindelseshandling er færdig')
            if action=='devices':
                actions.put((action,None));working[0]=True;return
            config=config_values()
            if action in ('connect','install'):
                if controller.snapshot()['busy']:raise RuntimeError('Afslut den aktive kameraopgave før sensortilstanden åbnes')
                if not config['device']:raise ValueError('Vælg en godkendt telefon')
            atomic_json(path,config);actions.put((action,config));working[0]=True
            info.set('Arbejder…')
            if action in ('connect','install'):link_caption.set('Forbinder sensorer…')
        except (ValueError,RuntimeError) as exc:info.set(str(exc))

    def work():
        link=None;config=None;connected_device=None
        try:
            while not stop.is_set():
                try:action,payload=actions.get(timeout=.35)
                except queue.Empty:action=None
                if action:
                    try:
                        if action=='devices':events.put(('devices',PointingLink.devices(controller.profile.get('adb_path'))))
                        elif action in ('connect','install'):
                            if link:link.close()
                            link=PointingLink(controller.runtime,payload['device'],controller.profile.get('adb_path'))
                            if action=='install':link.install()
                            model=link.connect(payload['location']);config=payload;connected_device=payload['device'];events.put(('connected',model))
                        elif action=='settings':
                            if link and payload['device']!=connected_device:raise RuntimeError('Forbind den valgte pejlemobil før indstillingerne ændres')
                            config=payload
                            if link:link.set_location(payload['location'])
                            events.put(('message','Sted og mål er gemt'))
                    except Exception as exc:
                        if link:link.close();link=None
                        events.put(('error',str(exc)))
                    finally:events.put(('idle',None))
                if link and config:
                    try:
                        received=time.monotonic();sample=link.sample()
                        try:target=target_altaz(config['ra_deg'],config['dec_deg'],config['location']);target_error=None
                        except Exception as exc:target=None;target_error=str(exc)
                        events.put(('frame',{'sample':sample,'target':target,'target_error':target_error,'received':received,'name':config['target'],'model':link.info['model'],'device':config['device']}))
                    except Exception as exc:
                        events.put(('error','Sensorforbindelse afbrudt: '+str(exc)));link.close();link=None
        finally:
            if link:link.close()
    update_after=[None]
    def update():
        if not dialog.winfo_exists():return
        try:
            while True:
                kind,value=events.get_nowait()
                if kind=='devices':
                    devices.clear()
                    from phone_picker import phone_name
                    for item in value:devices[f'{phone_name(item["model"])} · {item["transport"]} · {item["device"]}']=item['device']
                    chooser.configure(values=tuple(devices))
                    previous=next((label for label,key in devices.items() if key==saved.get('device')),None)
                    if previous:device.set(previous)
                    elif len(devices)==1 and not saved.get('device'):device.set(next(iter(devices)))
                    elif device.get() not in devices:device.set('')
                    info.set('Vælg en telefon og tryk Forbind sensorer' if devices else 'Ingen godkendte telefoner fundet')
                elif kind=='connected':
                    connected_info[0]=value;info.set('Forbundet til '+value['model']+' · venter på aktuelle målinger');link_caption.set('Sensorer: forbundet til '+value['model'])
                elif kind=='frame':
                    latest[0]=value
                    sample=value['sample']
                    atomic_json(controller.runtime/'pointing-status.json',{'connected':True,'device':value['device'],'model':value['model'],'received_monotonic':value['received'],'sample':sample,'target_error':value['target_error']})
                elif kind=='message':info.set(value)
                elif kind=='error':
                    latest[0]=None;horizontal.set('—');vertical.set('—');distance.set('');sensor_text.set('Ingen aktuelle sensordata');info.set(value);link_caption.set('Sensorer: ikke forbundet')
                    atomic_json(controller.runtime/'pointing-status.json',{'connected':False,'message':value})
                elif kind=='idle':working[0]=False
        except queue.Empty:pass
        if latest[0]:
            frame=latest[0];sample=frame['sample'];target=frame['target']
            extra=max(0,(time.monotonic()-frame['received'])*1000)
            sensor_text.set(sensor_readout(sample,frame['model'],extra))
            direction=guidance(sample,target,extra) if target else {'usable':False,'message':'Målberegning: '+str(frame['target_error'])}
            if target:target_text.set(f'{frame["name"]}: retning {target["azimuth_deg"]:.1f}° · højde {target["altitude_deg"]:.1f}° · UTC {target["utc"][11:19]}')
            else:target_text.set('Sensorer modtages; målretningen kunne ikke beregnes.')
            if direction['usable']:
                horizontal.set(direction['horizontal']);vertical.set(direction['vertical']);distance.set(f'Vinkelafstand til målet: {direction["separation_deg"]:.1f}°');info.set(direction['message'])
            else:
                horizontal.set('—');vertical.set('—');distance.set('');info.set(direction['message'])
        if pending_connect[0] and not working[0] and device.get() in devices:
            pending_connect[0]=False;request('connect')
        for b in buttons:b.configure(state='disabled' if working[0] else 'normal')
        update_after[0]=dialog.after(100,update)
    def select_sensor_device(serial,connect=False):
        if connect:pending_connect[0]=True
        saved['device']=serial
        for label,key in devices.items():
            if key==serial:device.set(label);return
        if not working[0]:request('devices')
    chooser.bind('<<ComboboxSelected>>',lambda event:select_sensor_device(devices[device.get()],connect=True) if device.get() in devices else None)
    dialog.select_sensor_device=select_sensor_device
    dialog.connect_sensors=lambda:request('connect') if not working[0] else None
    def close():stop.set();dialog.destroy()
    dialog.protocol('WM_DELETE_WINDOW',close)
    def destroyed(event):
        if event.widget is dialog:
            stop.set()
            atomic_json(controller.runtime/'pointing-status.json',{'connected':False,'message':'Pejlevinduet er lukket'})
            if update_after[0] is not None:dialog.after_cancel(update_after[0]);update_after[0]=None
    dialog.bind('<Destroy>',destroyed)
    threading.Thread(target=work,daemon=True).start()
    actions.put(('devices',None));working[0]=True;update()
    return dialog
