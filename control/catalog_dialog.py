"""Offline catalogue browser, also usable while the phone is disconnected."""
import tkinter as tk
from tkinter import ttk
from star_catalog import StarCatalog

def show_catalog(root,on_choose):
    catalog=StarCatalog()
    dialog=tk.Toplevel(root);dialog.title('Lokalt stjernekatalog — From Here to Stars');dialog.geometry('980x620');dialog.minsize(880,600);dialog.configure(bg='#152238')
    panel=ttk.Frame(dialog,padding=16);panel.pack(fill='both',expand=True)
    ttk.Label(panel,text='Stjernekatalog · uden internet',font=('Segoe UI Semibold',17)).pack(anchor='w')
    ttk.Label(panel,text=f'{int(catalog.info["star_count"]):,} stjerner · HYG 4.1 · J2000 · M31 er også med',foreground='#9fb1c7').pack(anchor='w',pady=(4,12))
    query=tk.StringVar();constellation=tk.StringVar(value='Alle');magnitude=tk.StringVar()
    row=ttk.Frame(panel);row.pack(fill='x')
    ttk.Label(row,text='Søg').pack(side='left',padx=(0,6));entry=ttk.Entry(row,textvariable=query,width=30);entry.pack(side='left',fill='x',expand=True,padx=(0,12))
    ttk.Label(row,text='Stjernebillede').pack(side='left',padx=(0,6))
    ttk.Combobox(row,textvariable=constellation,values=('Alle',)+catalog.constellations,state='readonly',width=7).pack(side='left',padx=(0,12))
    ttk.Label(row,text='Maks. mag.').pack(side='left',padx=(0,6));ttk.Entry(row,textvariable=magnitude,width=6).pack(side='left')
    ttk.Label(panel,text='Eksempler: Nordstjernen, Vega, HIP 11767, HD 48915, M31 · lavere mag. = lysere stjerne',foreground='#9fb1c7').pack(anchor='w',pady=(6,10))
    frame=ttk.Frame(panel);frame.pack(fill='both',expand=True)
    tree=ttk.Treeview(frame,columns=('label','con','mag','ra','dec'),show='headings',selectmode='browse',height=9)
    for column,title,width in [('label','Navn / katalognummer',390),('con','Billede',65),('mag','Mag.',65),('ra','RA °',115),('dec','Dec °',115)]:
        tree.heading(column,text=title);tree.column(column,width=width,stretch=column=='label',anchor='w' if column=='label' else 'e')
    scrollbar=ttk.Scrollbar(frame,orient='vertical',command=tree.yview);tree.configure(yscrollcommand=scrollbar.set);tree.pack(side='left',fill='both',expand=True);scrollbar.pack(side='right',fill='y')
    status=tk.StringVar();ttk.Label(panel,textvariable=status,wraplength=900).pack(anchor='w',pady=8)
    ttk.Label(panel,text='Positionerne er lokale katalogdata. Aktuel himmelretning beregnes fra dit sted og pc-uret.\nEgenbevægelse er gemt til senere præcisionsarbejde; denne pejling bruger J2000-positioner.',foreground='#9fb1c7').pack(anchor='w',pady=(0,8))
    bottom=ttk.Frame(panel);bottom.pack(fill='x')
    ttk.Label(bottom,text='HYG: David Nash / Astronexus · CC BY-SA 4.0',foreground='#9fb1c7').pack(side='left')
    rows={};pending=[None]
    def choose(event=None):
        selection=tree.selection()
        if selection and selection[0] in rows:on_choose(rows[selection[0]]);dialog.destroy()
    choose_button=ttk.Button(bottom,text='Brug valgt mål',command=choose);choose_button.pack(side='right')
    ttk.Button(bottom,text='Luk',command=dialog.destroy).pack(side='right',padx=8)
    def search():
        pending[0]=None
        if not dialog.winfo_exists():return
        try:
            results=catalog.search(query.get(),'' if constellation.get()=='Alle' else constellation.get(),None if not magnitude.get().strip() else float(magnitude.get().replace(',','.')))
            tree.delete(*tree.get_children());rows.clear()
            for item in results:
                rows[item['id']]=item
                tree.insert('', 'end',iid=item['id'],values=(item['label'],item['constellation'],'' if item['magnitude'] is None else f'{item["magnitude"]:.2f}',f'{item["ra_deg"]:.5f}',f'{item["dec_deg"]:.5f}'))
            if results:tree.selection_set(results[0]['id'])
            status.set(f'Viser {len(results)} resultater, højst 100. Afgræns med navn, nummer, stjernebillede eller mag.')
            choose_button.configure(state='normal' if results else 'disabled')
        except (ValueError,RuntimeError) as exc:
            tree.delete(*tree.get_children());rows.clear();choose_button.configure(state='disabled');status.set(str(exc))
    def changed(*args):
        if pending[0] is not None:dialog.after_cancel(pending[0])
        pending[0]=dialog.after(250,search)
    for variable in (query,constellation,magnitude):variable.trace_add('write',changed)
    tree.bind('<Double-1>',choose);tree.bind('<Return>',choose)
    def destroyed(event):
        if event.widget is dialog and pending[0] is not None:dialog.after_cancel(pending[0]);pending[0]=None
    dialog.bind('<Destroy>',destroyed);search();entry.focus_set()
    return dialog
