"""Explicit phone roles: camera support stays limited to the validated S10e adapter."""
import queue,threading

def phone_name(model):
    for prefix,name in (('SM-G970','Galaxy S10e'),('SM-A266','Galaxy A26')):
        if model.startswith(prefix):return name+' ('+model+')'
    return model or 'Mobil ikke kontrolleret'

def camera_supported(model):return model.startswith('SM-G970')

def pointing_label(model):
    return 'Ja (afprøvet)' if model=='SM-A266B' else 'Kan afprøves'

def capture_label(model):
    return 'Ja' if camera_supported(model) else 'Kommer senere'

def show_phone_picker(root,controller,on_camera,on_pointing=None):
    import tkinter as tk
    from tkinter import ttk
    from pointing import PointingLink
    dialog=tk.Toplevel(root);dialog.title('Vælg mobil — From Here to Stars');dialog.geometry('930x440');dialog.minsize(850,420);dialog.configure(bg='#152238')
    panel=ttk.Frame(dialog,padding=18);panel.pack(fill='both',expand=True)
    ttk.Label(panel,text='Vælg mobil og opgave',font=('Segoe UI Semibold',18)).pack(anchor='w')
    ttk.Label(panel,text='Kameramobil og pejlemobil kan være forskellige. Kun godkendte USB- og Wi-Fi-forbindelser vises.',wraplength=850).pack(anchor='w',pady=(8,12))
    tree=ttk.Treeview(panel,columns=('model','transport','device','pointing','capture'),show='headings',selectmode='browse',height=5)
    for column,title,width in [('model','Mobil',205),('transport','Forbindelse',85),('device','Enhed',240),('pointing','Pejling',135),('capture','Fotooptagelse',135)]:
        tree.heading(column,text=title);tree.column(column,width=width,stretch=True)
    tree.pack(fill='x');status=tk.StringVar(value='Finder mobiler…');ttk.Label(panel,textvariable=status,wraplength=850).pack(anchor='w',pady=12)
    ttk.Label(panel,text='A26: pejling virker og er afprøvet. Fotooptagelse i appen er foreløbig afprøvet på S10e.',wraplength=850,foreground='#9fb1c7').pack(anchor='w')
    bottom=ttk.Frame(panel);bottom.pack(side='bottom',fill='x');events=queue.Queue();rows={};scanning=[False];closed=threading.Event();last_busy=[None];after=[None]
    def selection(event=None):
        item=rows.get(tree.focus());busy=controller.snapshot()['busy'] or scanning[0]
        camera_button.configure(state='normal' if item and camera_supported(item['model']) and not busy else 'disabled')
        sensor_button.configure(state='normal' if item and on_pointing and not busy else 'disabled')
        if item:status.set(phone_name(item['model'])+' · Pejling: '+pointing_label(item['model'])+' · Fotooptagelse: '+capture_label(item['model']))
    def scan():
        if scanning[0]:return
        scanning[0]=True;status.set('Finder godkendte mobiler…');selection()
        def work():
            try:events.put(('devices',PointingLink.devices(controller.profile.get('adb_path'))))
            except Exception as exc:events.put(('error',str(exc)))
        threading.Thread(target=work,daemon=True).start()
    def choose_camera():
        item=rows.get(tree.focus())
        if not item or not camera_supported(item['model']):return
        try:
            if controller.snapshot()['busy']:raise RuntimeError('Afslut den aktive kameraopgave først')
            on_camera(item);dialog.destroy()
        except Exception as exc:status.set(str(exc))
    def choose_sensor():
        item=rows.get(tree.focus())
        if not item or not on_pointing:return
        try:
            if controller.snapshot()['busy']:raise RuntimeError('Afslut den aktive kameraopgave først')
            on_pointing(item['device']);dialog.destroy()
        except Exception as exc:status.set(str(exc))
    refresh_button=ttk.Button(bottom,text='Opdater liste',command=scan);refresh_button.pack(side='left')
    camera_button=ttk.Button(bottom,text='Brug som kameramobil',command=choose_camera,state='disabled');camera_button.pack(side='left',padx=8)
    sensor_button=ttk.Button(bottom,text='Brug til pejling',command=choose_sensor,state='disabled');sensor_button.pack(side='left')
    ttk.Button(bottom,text='Luk',command=dialog.destroy).pack(side='right')
    tree.bind('<<TreeviewSelect>>',selection)
    def update():
        if closed.is_set():return
        try:
            while True:
                kind,value=events.get_nowait();scanning[0]=False
                if kind=='error':status.set(value)
                else:
                    tree.delete(*tree.get_children());rows.clear()
                    for index,item in enumerate(value):
                        key=str(index);rows[key]=item
                        tree.insert('', 'end',iid=key,values=(phone_name(item['model']),item['transport'],item['device'],pointing_label(item['model']),capture_label(item['model'])))
                    saved=next((key for key,item in rows.items() if item['device']==controller.profile.get('direct_device')),None)
                    chosen=saved or (next(iter(rows)) if len(rows)==1 else None)
                    if chosen is not None:tree.selection_set(chosen);tree.focus(chosen)
                    status.set('Vælg en mobil og dens opgave' if rows else 'Ingen godkendte mobiler fundet. Tilslut og godkend USB eller Wi-Fi først.')
                    selection()
        except queue.Empty:pass
        refresh_button.configure(state='disabled' if scanning[0] else 'normal')
        busy=controller.snapshot()['busy']
        if busy!=last_busy[0]:selection();last_busy[0]=busy
        if busy:
            camera_button.configure(state='disabled');sensor_button.configure(state='disabled')
        after[0]=dialog.after(150,update)
    def destroyed(event):
        if event.widget is dialog:
            closed.set()
            if after[0] is not None:dialog.after_cancel(after[0]);after[0]=None
    dialog.bind('<Destroy>',destroyed)
    scan();update();return dialog
